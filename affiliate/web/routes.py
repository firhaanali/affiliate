from __future__ import annotations

import time

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse

from db.models import Video, VideoStatus
from db.session import get_session
from affiliate.publish.packs import waiting_for_upload
from affiliate.status import get_summary, get_videos
from affiliate.web import auth, packs, products, review, videos
from affiliate.web.common import back, page

public = APIRouter(dependencies=[Depends(auth.enabled)])
router = APIRouter(dependencies=[Depends(auth.require_login)])


@public.get("/login")
def login_form(request: Request):
    return page(request, "login.html", error=None)


@public.post("/login")
def login(request: Request, password: str = Form("")):
    if not auth.password_ok(password):
        time.sleep(1)
        return page(request, "login.html", status_code=401, error="Password salah.")
    response = RedirectResponse("/", status_code=303)
    response.set_cookie(auth.COOKIE, auth.new_session(), max_age=auth.MAX_AGE_S,
                        httponly=True, samesite="strict")
    return response


@public.post("/logout")
def logout():
    response = back("/login", "logged_out")
    response.delete_cookie(auth.COOKIE)
    return response


@router.get("/")
def home(request: Request):
    counts = get_summary()["videos"]
    with get_session() as s:
        waiting = waiting_for_upload(s)
        waiting_completed = sum(1 for vid in waiting if s.get(Video, vid).status == VideoStatus.completed)
    groups = []
    for key, (label, statuses) in videos.GROUPS.items():
        count = sum(counts.get(x, 0) for x in statuses)
        if key == "ready":
            count = len(waiting)
        elif key == "done":
            count -= waiting_completed
        groups.append({"key": key, "label": label, "count": count})
    recent = get_videos(limit=8)
    for row in recent:
        if row["id"] in waiting:
            row["status"] = "ready"
    return page(request, "home.html", groups=groups, recent=recent)


router.include_router(products.router)
router.include_router(videos.router)
router.include_router(review.router)
router.include_router(packs.router)
