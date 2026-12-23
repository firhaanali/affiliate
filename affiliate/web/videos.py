from __future__ import annotations

from fastapi import APIRouter, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import select

from config.logging_config import get_logger
from db.models import JobEvent, Product, Transcript, Video, VideoStatus
from db.session import get_session
from affiliate.engine import dispatch_next, retry_failed, retry_target
from affiliate.ingest.local import MAX_UPLOAD_BYTES, UploadRejected, store_upload
from affiliate.ingest.scan import MAX_PRODUCTS
from affiliate.products import sales
from affiliate.products.catalog import missing_skus, video_skus
from affiliate.products.recommend import daily_picks
from affiliate.publish.packs import waiting_for_upload
from affiliate.status import get_video_detail
from affiliate.web.common import back, page
from affiliate.web.review import cover_files

log = get_logger(__name__)
router = APIRouter()

GROUPS = {
    "review": ("Needs review", ("awaiting_approval",)),
    "ready": ("Ready to upload", ("approved", "completed")),
    "working": ("Processing", ("discovered", "analyzed", "planned", "rendered", "qc_failed", "rejected")),
    "failed": ("Failed", ("failed",)),
    "done": ("Done", ("completed", "closed")),
}
WORKING = set(GROUPS["working"][1])
PICKABLE = (VideoStatus.discovered, VideoStatus.analyzed, VideoStatus.failed)


def _products(session) -> list[Product]:
    products = session.scalars(select(Product)).all()
    return sorted(products, key=lambda p: (p.stock == 0, p.name.lower(), p.sku))


def _upload_page(request: Request, error: str | None = None, status_code: int = 200):
    with get_session() as s:
        products = _products(s)
        suggested = [x["product"].sku for x in daily_picks(s)]
    by_sku = {p.sku: p for p in products}
    return page(request, "upload.html", status_code=status_code, products=products, error=error,
                suggested=[by_sku[sku] for sku in suggested if sku in by_sku],
                chosen=request.query_params.get("sku", ""), max_extra=MAX_PRODUCTS - 1,
                max_bytes=MAX_UPLOAD_BYTES)


@router.get("/upload")
def upload_form(request: Request):
    return _upload_page(request)


@router.get("/upload/batch")
def upload_batch_form(request: Request):
    with get_session() as s:
        products = _products(s)
    return page(request, "upload_batch.html", products=products, max_bytes=MAX_UPLOAD_BYTES)


def _wants_json(request: Request) -> bool:
    return "application/json" in request.headers.get("accept", "")


@router.post("/upload")
def upload(request: Request, file: UploadFile, main_sku: str = Form(""),
           extra_skus: list[str] = Form(default_factory=list), narration: str = Form(""),
           pre_edited: str = Form(""), mute_audio: str = Form("")):
    as_json = _wants_json(request)

    def rejected(message: str):
        if as_json:
            return JSONResponse({"error": message}, status_code=422)
        return _upload_page(request, message, 422)

    def done(video_id: int, result: str):
        if as_json:
            return JSONResponse({"video_id": video_id, "result": result})
        return back(f"/videos/{video_id}", result)

    skus = list(dict.fromkeys([main_sku, *extra_skus]))
    with get_session() as s:
        known = {p.sku for p in _products(s)}
    if not main_sku or not set(skus) <= known:
        return rejected("Choose the main product from the list.")
    try:
        stored = store_upload(file.file, file.filename or "", skus, has_narration=bool(narration),
                              pre_edited=bool(pre_edited), mute_audio=bool(mute_audio))
    except UploadRejected as exc:
        return rejected(str(exc))
    if stored.duplicate:
        return done(stored.video_id, "duplicate")
    try:
        dispatch_next(stored.video_id, VideoStatus.discovered)
    except Exception as exc:
        log.error("video %s stored but not queued: %s", stored.video_id, exc)
        return done(stored.video_id, "queued_later")
    return done(stored.video_id, "uploaded")


@router.get("/videos")
def list_videos(request: Request, group: str = ""):
    label, statuses = GROUPS.get(group, ("All videos", None))
    with get_session() as s:
        query = select(Video).order_by(Video.updated_at.desc(), Video.id.desc()).limit(200)
        waiting = waiting_for_upload(s)
        if group == "ready":
            query = query.where(Video.id.in_(waiting))
        elif statuses:
            query = query.where(Video.status.in_([VideoStatus(x) for x in statuses]))
            if group == "done":
                query = query.where(Video.id.not_in(waiting))
        videos = s.scalars(query).all()
        errors = {}
        for v in videos:
            if v.status == VideoStatus.failed:
                errors[v.id] = s.scalar(
                    select(JobEvent.message).where(JobEvent.video_id == v.id, JobEvent.status == "failed")
                    .order_by(JobEvent.id.desc()).limit(1)
                )
        covers = cover_files(s, [v.id for v in videos])
        rows = [{"id": v.id, "file_name": v.file_name, "skus": video_skus(v), "has_cover": v.id in covers,
                 "status": "ready" if v.id in waiting else v.status.value,
                 "updated_at": v.updated_at, "error": errors.get(v.id)} for v in videos]
    busy = any(r["status"] in WORKING for r in rows)
    return page(request, "videos.html", rows=rows, label=label, group=group, groups=GROUPS, busy=busy)


@router.get("/videos/{video_id}")
def video_detail(request: Request, video_id: int):
    detail = get_video_detail(video_id)
    if detail is None:
        raise HTTPException(status_code=404)
    with get_session() as s:
        if video_id in waiting_for_upload(s):
            detail["status"] = "ready"
        video = s.get(Video, video_id)
        names = {p.sku: p.name for p in _products(s)}
        products = [(sku, names.get(sku)) for sku in video_skus(video)]
        can_retry = retry_target(s, video_id) is not None
        has_cover = bool(cover_files(s, [video_id]))
        transcript = s.get(Transcript, video_id)
        visual = (transcript.visual_json if transcript else None) or {}
        modes = [label for on, label in (
            (video.has_narration, "Narrated: subtitles and pause trimming"),
            (not video.has_narration, "No narration: subtitles skipped"),
            (video.pre_edited, "Already edited: text, music, and colors kept"),
            (video.mute_audio, "Sound removed: add a sound in the app"),
        ) if on]
        impact = sales.video_impact(s, video) if sales.enabled() else None
        needs_product = _needs_product(s, video)
        choices = _products(s) if needs_product else []
    return page(request, "video.html", video=detail, products=products, can_retry=can_retry, has_cover=has_cover,
                busy=detail["status"] in WORKING and not needs_product, modes=modes, visual=visual, impact=impact,
                needs_product=needs_product, choices=choices)


def _needs_product(session, video: Video) -> bool:
    return video.status in PICKABLE and (not video.sku or bool(missing_skus(session, video)))


@router.post("/videos/{video_id}/product")
def set_product(video_id: int, main_sku: str = Form("")) -> RedirectResponse:
    with get_session() as s:
        video = s.get(Video, video_id)
        if video is None:
            raise HTTPException(status_code=404)
        if not _needs_product(s, video):
            return back(f"/videos/{video_id}", "product_locked")
        if s.get(Product, main_sku.strip()) is None:
            return back(f"/videos/{video_id}", "product_unknown")
        video.sku = main_sku.strip()
        video.extra_skus = [x for x in video.extra_skus or [] if x != video.sku and s.get(Product, x) is not None]
        failed = video.status == VideoStatus.failed
    if failed:
        try:
            retry_failed(video_id, by="web")
        except Exception as exc:
            log.error("video %s retry not queued: %s", video_id, exc)
            return back(f"/videos/{video_id}", "queued_later")
    return back(f"/videos/{video_id}", "product_set")


@router.post("/videos/{video_id}/retry")
def retry(video_id: int) -> RedirectResponse:
    try:
        ok = retry_failed(video_id, by="web")
    except Exception as exc:
        log.error("video %s retry not queued: %s", video_id, exc)
        return back(f"/videos/{video_id}", "queued_later")
    return back(f"/videos/{video_id}", "retrying" if ok else "cannot_retry")
