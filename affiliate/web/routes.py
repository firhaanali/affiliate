from __future__ import annotations

import datetime as dt
import time

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select

from config.logging_config import get_logger
from config.settings import settings
from db.models import Video, VideoStatus
from db.session import get_session
from affiliate import health
from affiliate.products import dbusana
from affiliate.products.recommend import daily_picks
from affiliate.publish.packs import waiting_for_upload
from affiliate.status import get_summary, get_videos
from affiliate.web import auth, packs, products, review, videos
from affiliate.web.common import back, page

log = get_logger(__name__)

public = APIRouter(dependencies=[Depends(auth.enabled)])
router = APIRouter(dependencies=[Depends(auth.require_login)])


@public.get("/login")
def login_form(request: Request):
    return page(request, "login.html", error=None)


@public.post("/login")
def login(request: Request, password: str = Form("")):
    if not auth.password_ok(password):
        time.sleep(1)
        return page(request, "login.html", status_code=401, error="Wrong password.")
    response = RedirectResponse("/", status_code=303)
    response.set_cookie(auth.COOKIE, auth.new_session(), max_age=auth.MAX_AGE_S,
                        httponly=True, samesite="strict", secure=request.url.scheme == "https")
    return response


@public.post("/logout")
def logout():
    response = back("/login", "logged_out")
    response.delete_cookie(auth.COOKIE)
    return response


STRIP = 5


def _strip(session, videos: list[Video], covers: dict) -> list[dict]:
    return [{"id": v.id, "file_name": v.file_name, "sku": v.sku, "has_cover": v.id in covers} for v in videos]


@router.get("/")
def home(request: Request):
    counts = get_summary()["videos"]
    with get_session() as s:
        waiting = waiting_for_upload(s)
        waiting_completed = sum(1 for vid in waiting if s.get(Video, vid).status == VideoStatus.completed)
        to_review = s.scalars(select(Video).where(Video.status == VideoStatus.awaiting_approval)
                              .order_by(Video.updated_at.desc()).limit(STRIP)).all()
        to_upload = s.scalars(select(Video).where(Video.id.in_(waiting))
                              .order_by(Video.updated_at.desc()).limit(STRIP)).all()
        covers = review.cover_files(s, [v.id for v in [*to_review, *to_upload]])
        strips = {"review": _strip(s, to_review, covers), "ready": _strip(s, to_upload, covers)}
        picks = [{"sku": x["product"].sku, "name": x["product"].name, "image_url": x["product"].image_url,
                  "price_now": x["product"].price_now, "reasons": x["reasons"]} for x in daily_picks(s)]
    groups = {}
    for key, (label, statuses) in videos.GROUPS.items():
        count = sum(counts.get(x, 0) for x in statuses)
        if key == "ready":
            count = len(waiting)
        elif key == "done":
            count -= waiting_completed
        groups[key] = {"key": key, "label": label, "count": count}
    recent = get_videos(limit=8)
    for row in recent:
        if row["id"] in waiting:
            row["status"] = "ready"
    with get_session() as s:
        recent_covers = review.cover_files(s, [r["id"] for r in recent])
    for row in recent:
        row["has_cover"] = row["id"] in recent_covers
    return page(request, "home.html", groups=groups, strips=strips, recent=recent, picks=picks,
                catalog_on=dbusana.enabled(), drive=_drive_status())


@router.post("/drive/check")
def check_drive() -> RedirectResponse:
    if not settings.drive_final_folder_id:
        return back("/", "drive_off")
    from affiliate.celery_app import scan_drive

    try:
        scan_drive.delay()
    except Exception as exc:
        log.error("drive check not queued: %s", exc)
        return back("/", "drive_not_queued")
    return back("/", "drive_checking")


def _drive_status() -> dict | None:
    if not settings.drive_final_folder_id:
        return None
    try:
        scan = health.read_drive_scan()
    except Exception as exc:
        log.warning("drive scan state unavailable: %s", exc)
        return {"state": "unknown"}
    if not scan:
        return {"state": "waiting"}
    at = dt.datetime.fromtimestamp(scan["at"], dt.timezone.utc)
    if scan.get("error"):
        return {"state": "error", "at": at, "error": scan["error"]}
    return {"state": "ok", "at": at, "new": scan.get("new", 0)}


router.include_router(products.router)
router.include_router(videos.router)
router.include_router(review.router)
router.include_router(packs.router)
