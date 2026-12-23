from __future__ import annotations

import hmac
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request
from fastapi.staticfiles import StaticFiles

from config.settings import settings
from db.models import PostStatus
from affiliate.approval.telegram import router as telegram_router
from affiliate.status import get_posts, get_summary, get_video_detail, get_videos
from affiliate.web import routes as web
from affiliate.web.common import HERE

SECURITY_HEADERS = {
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
    "Content-Security-Policy": "default-src 'self'; img-src 'self' https:; media-src 'self' blob:; "
                               "style-src 'self'; script-src 'self'; frame-ancestors 'none'; form-action 'self'",
}

app = FastAPI(title="Affiliate", docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    return response


app.include_router(telegram_router)
app.include_router(web.public)
app.include_router(web.router)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")


def verify_status_token(authorization: str = Header(default="")) -> None:
    expected = settings.status_token
    if not expected:
        raise HTTPException(status_code=403, detail="Forbidden")
    scheme, sep, token = authorization.partition(" ")
    if not sep or scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(status_code=403, detail="Forbidden")
    if not hmac.compare_digest(
        token.strip().encode("utf-8"), expected.encode("utf-8")
    ):
        raise HTTPException(status_code=403, detail="Forbidden")


status_router = APIRouter(prefix="/status", dependencies=[Depends(verify_status_token)])


@status_router.get("/summary")
def summary() -> dict[str, Any]:
    return get_summary()


@status_router.get("/videos")
def list_videos(limit: int = 50) -> list[dict[str, Any]]:
    return get_videos(limit=limit)


@status_router.get("/videos/{id}")
def video_detail(id: int) -> dict[str, Any]:
    detail = get_video_detail(id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Video not found")
    return detail


@status_router.get("/posts")
def list_posts(status: PostStatus, limit: int = 50) -> list[dict[str, Any]]:
    return get_posts(status=status, limit=limit)


app.include_router(status_router)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "dry_run": settings.dry_run}
