from __future__ import annotations

import time

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse

from affiliate.status import get_summary, get_videos
from affiliate.web import auth, products
from affiliate.web.common import back, page

GROUPS = [
    ("review", "Perlu review", ("awaiting_approval",)),
    ("ready", "Siap unggah", ("approved",)),
    ("working", "Sedang diproses", ("discovered", "analyzed", "planned", "rendered", "qc_failed", "rejected")),
    ("failed", "Gagal", ("failed",)),
    ("done", "Selesai", ("completed", "closed")),
]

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
    groups = [
        {"key": key, "label": label, "count": sum(counts.get(s, 0) for s in statuses)}
        for key, label, statuses in GROUPS
    ]
    return page(request, "home.html", groups=groups, recent=get_videos(limit=8))


router.include_router(products.router)
