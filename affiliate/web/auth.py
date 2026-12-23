from __future__ import annotations

import hashlib
import hmac
import time

from fastapi import HTTPException, Request

from config.settings import settings

COOKIE = "affiliate_session"
MAX_AGE_S = 7 * 24 * 3600


def _sign(expires: int) -> str:
    key = f"{settings.session_secret}:{settings.dashboard_password}".encode()
    return hmac.new(key, f"session:{expires}".encode(), hashlib.sha256).hexdigest()


def enabled() -> None:
    if not settings.dashboard_password:
        raise HTTPException(status_code=404)


def password_ok(password: str) -> bool:
    return bool(settings.dashboard_password) and hmac.compare_digest(
        password.encode(), settings.dashboard_password.encode()
    )


def new_session() -> str:
    expires = int(time.time()) + MAX_AGE_S
    return f"{expires}.{_sign(expires)}"


def session_ok(value: str) -> bool:
    expires, _, sig = value.partition(".")
    if not expires.isdigit() or int(expires) < time.time():
        return False
    return hmac.compare_digest(sig, _sign(int(expires)))


def require_login(request: Request) -> None:
    enabled()
    if not session_ok(request.cookies.get(COOKIE, "")):
        raise HTTPException(status_code=303, headers={"Location": "/login"})
