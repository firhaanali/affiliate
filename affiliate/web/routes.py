from __future__ import annotations

import datetime as dt
from pathlib import Path
import time
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates

from config.settings import settings
from affiliate.status import get_summary, get_videos
from affiliate.web import auth

HERE = Path(__file__).parent
templates = Jinja2Templates(directory=HERE / "templates")

STATUS_LABELS = {
    "discovered": "Baru masuk",
    "analyzed": "Transkrip selesai",
    "planned": "Rencana edit selesai",
    "rendered": "Render selesai",
    "qc_failed": "Gagal QC, dirender ulang",
    "awaiting_approval": "Perlu review",
    "approved": "Siap unggah",
    "rejected": "Ditolak, dibuat ulang",
    "completed": "Selesai",
    "closed": "Ditutup",
    "failed": "Gagal",
}
GROUPS = [
    ("review", "Perlu review", ("awaiting_approval",)),
    ("ready", "Siap unggah", ("approved",)),
    (
        "working",
        "Sedang diproses",
        ("discovered", "analyzed", "planned", "rendered", "qc_failed", "rejected"),
    ),
    ("failed", "Gagal", ("failed",)),
    ("done", "Selesai", ("completed", "closed")),
]
MESSAGES = {
    "logged_out": "Anda sudah keluar.",
}


def local_time(value: str | dt.datetime | None) -> str:
    if not value:
        return ""
    moment = dt.datetime.fromisoformat(value) if isinstance(value, str) else value
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.timezone.utc)
    return moment.astimezone(ZoneInfo(settings.timezone)).strftime("%d/%m %H:%M")


templates.env.globals["STATUS_LABELS"] = STATUS_LABELS
templates.env.filters["local"] = local_time

public = APIRouter(dependencies=[Depends(auth.enabled)])
router = APIRouter(dependencies=[Depends(auth.require_login)])


def page(request: Request, name: str, **context):
    context.setdefault("message", MESSAGES.get(request.query_params.get("m", "")))
    return templates.TemplateResponse(request, name, context)


def back(url: str, message: str) -> RedirectResponse:
    return RedirectResponse(f"{url}?m={message}", status_code=303)


@public.get("/login")
def login_form(request: Request):
    return page(request, "login.html", error=None)


@public.post("/login")
def login(request: Request, password: str = Form("")):
    if not auth.password_ok(password):
        time.sleep(1)
        return templates.TemplateResponse(
            request,
            "login.html",
            {"error": "Password salah.", "message": None},
            status_code=401,
        )
    response = RedirectResponse("/", status_code=303)
    response.set_cookie(
        auth.COOKIE,
        auth.new_session(),
        max_age=auth.MAX_AGE_S,
        httponly=True,
        samesite="strict",
    )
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
