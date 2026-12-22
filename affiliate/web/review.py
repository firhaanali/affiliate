from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy import func, select

from config.logging_config import get_logger
from db.models import EditPlan, Render, Video, VideoStatus
from db.session import get_session
from affiliate.approval.decide import decide
from affiliate.publish.packs import export_soon
from affiliate.render.cover import cover_path
from affiliate.web.common import back, page

log = get_logger(__name__)
router = APIRouter()

PLATFORM_LABELS = {"tiktok": "TikTok", "shopee": "Shopee Video", "youtube": "YouTube Shorts",
                   "instagram": "Instagram Reels"}
PLATFORM_ORDER = ["tiktok", "shopee", "youtube", "instagram"]


def latest_plan(session, video_id: int) -> EditPlan | None:
    return session.scalar(select(EditPlan).where(EditPlan.video_id == video_id)
                          .order_by(EditPlan.version.desc()).limit(1))


def plan_renders(session, video_id: int, version: int) -> list[Render]:
    renders = session.scalars(select(Render).where(Render.video_id == video_id,
                                                   Render.plan_version == version)).all()
    return sorted(renders, key=lambda r: PLATFORM_ORDER.index(r.platform.value))


def cover_files(session, video_ids) -> dict[int, Path]:
    ids = list(video_ids)
    if not ids:
        return {}
    latest = dict(session.execute(
        select(EditPlan.video_id, func.max(EditPlan.version))
        .where(EditPlan.video_id.in_(ids)).group_by(EditPlan.video_id)
    ).all())
    renders = session.scalars(select(Render).where(Render.video_id.in_(list(latest)))).all()
    covers: dict[int, Path] = {}
    for render in sorted(renders, key=lambda r: PLATFORM_ORDER.index(r.platform.value)):
        if render.plan_version != latest[render.video_id] or render.video_id in covers:
            continue
        cover = cover_path(Path(render.file_path))
        if cover.is_file():
            covers[render.video_id] = cover
    return covers


@router.get("/videos/{video_id}/cover")
def video_cover(video_id: int):
    with get_session() as s:
        cover = cover_files(s, [video_id]).get(video_id)
    if cover is None:
        raise HTTPException(status_code=404)
    return FileResponse(cover, media_type="image/jpeg")


@router.get("/videos/{video_id}/review")
def review(request: Request, video_id: int):
    with get_session() as s:
        video = s.get(Video, video_id)
        if video is None:
            raise HTTPException(status_code=404)
        plan = latest_plan(s, video_id)
        if video.status != VideoStatus.awaiting_approval or plan is None:
            return back(f"/videos/{video_id}", "not_awaiting")
        sections = (plan.plan_json or {}).get("platforms") or {}
        hooks = [o.get("text") for o in (plan.plan_json or {}).get("overlays") or [] if o.get("type") == "hook"]
        items = [{"render_id": r.id, "platform": r.platform.value, "label": PLATFORM_LABELS[r.platform.value],
                  "duration_s": r.duration_s, "plan": sections.get(r.platform.value) or {},
                  "has_cover": cover_path(Path(r.file_path)).is_file()}
                 for r in plan_renders(s, video_id, plan.version)]
        data = {"id": video.id, "file_name": video.file_name, "version": plan.version}
    return page(request, "review.html", video=data, items=items, hooks=hooks)


@router.post("/videos/{video_id}/review")
def submit_review(video_id: int, plan_version: int = Form(...), action: str = Form(...), note: str = Form("")):
    if action not in ("approve", "reject"):
        raise HTTPException(status_code=422)
    outcome = decide(video_id, plan_version, approved=action == "approve", decided_by="web",
                     note=(note.strip()[:1000] or None) if action == "reject" else None)
    if outcome == "ok" and action == "approve":
        export_soon()
    messages = {"ok": "approved" if action == "approve" else "rejected",
                "stale": "stale", "already_decided": "already_decided"}
    target = f"/videos/{video_id}/packs" if outcome == "ok" and action == "approve" else f"/videos/{video_id}"
    return back(target, messages[outcome])


def _render_file(render_id: int) -> Path:
    with get_session() as s:
        render = s.get(Render, render_id)
        if render is None:
            raise HTTPException(status_code=404)
        path = Path(render.file_path)
    if not path.is_file():
        raise HTTPException(status_code=404)
    return path


@router.get("/renders/{render_id}/video")
def render_video(render_id: int):
    return FileResponse(_render_file(render_id), media_type="video/mp4")


@router.get("/renders/{render_id}/cover")
def render_cover(render_id: int):
    cover = cover_path(_render_file(render_id))
    if not cover.is_file():
        raise HTTPException(status_code=404)
    return FileResponse(cover, media_type="image/jpeg")
