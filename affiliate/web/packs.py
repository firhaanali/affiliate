from __future__ import annotations

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy import select

from db.models import EditPlan, Platform, Video, VideoStatus
from db.session import get_session
from affiliate.cleanup import cleaned
from affiliate.products.catalog import video_products
from affiliate.publish import packs
from affiliate.web.common import back, page

router = APIRouter(prefix="/videos/{video_id}/packs")
READY = (VideoStatus.approved, VideoStatus.completed)
FILES = {"video": (".mp4", "video/mp4"), "cover": ("_cover.jpg", "image/jpeg")}


def _video(session, video_id: int) -> Video:
    video = session.get(Video, video_id)
    if video is None:
        raise HTTPException(status_code=404)
    return video


@router.get("")
def show_packs(request: Request, video_id: int):
    with get_session() as s:
        video = _video(s, video_id)
        if video.status not in READY:
            return back(f"/videos/{video_id}", "not_ready")
        products = video_products(s, video)
        items = []
        for status in packs.pack_status(s, video):
            plan = s.scalar(select(EditPlan.plan_json).where(
                EditPlan.video_id == video_id, EditPlan.version == status["version"])) or {}
            folder, tag = status["folder"], status["tag"]
            items.append({
                **status,
                "parts": packs.pack_parts(Platform(status["platform"]), plan, products),
                "has_video": (folder / f"{tag}.mp4").is_file(),
                "has_cover": (folder / f"{tag}_cover.jpg").is_file(),
            })
        data = {"id": video.id, "file_name": video.file_name, "cleaned": cleaned(s, video.id)}
    pending = any(not item["exported"] for item in items)
    return page(request, "packs.html", video=data, items=items, pending=pending)


@router.get("/{platform}/{kind}")
def pack_file(video_id: int, platform: Platform, kind: str):
    if kind not in FILES:
        raise HTTPException(status_code=404)
    suffix, media_type = FILES[kind]
    with get_session() as s:
        video = _video(s, video_id)
        status = next((p for p in packs.pack_status(s, video) if p["platform"] == platform.value), None)
    if status is None:
        raise HTTPException(status_code=404)
    path = status["folder"] / f"{status['tag']}{suffix}"
    if not path.is_file():
        raise HTTPException(status_code=404)
    name = f"{status['folder'].name}-{platform.value}-{status['tag']}{suffix}"
    return FileResponse(path, media_type=media_type, filename=name)


@router.post("/{platform}/uploaded")
def uploaded(video_id: int, platform: Platform, version: int = Form(...)):
    with get_session() as s:
        _video(s, video_id)
    new = packs.mark_uploaded(video_id, version, platform.value, "web")
    return back(f"/videos/{video_id}/packs", "marked_uploaded" if new else "already_uploaded")
