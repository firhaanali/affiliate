from __future__ import annotations

import datetime as dt
import shutil
import sys

from sqlalchemy import func, select, text

from config.settings import settings
from db.models import Platform, Product
from db.session import get_session
from affiliate.approval.telegram import approver_ids
from affiliate.security.tokens import load_account

EXPIRY_WARN_DAYS = 7


def _db() -> str:
    with get_session() as session:
        session.execute(text("select 1"))
        count = session.scalar(select(func.count()).select_from(Product))
    return f"{count} products"


def _redis() -> str:
    import redis

    redis.Redis.from_url(settings.redis_url).ping()
    return "ping ok"


def _drive() -> str:
    from affiliate.ingest.drive import list_videos

    if not settings.drive_final_folder_id:
        return "off, upload videos from the dashboard"
    return f"{len(list_videos())} files in final"


def _account(platform: Platform) -> str:
    _, _, expires_at = load_account(platform)
    if expires_at is None:
        return "connected"
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=dt.timezone.utc)
    days = (expires_at - dt.datetime.now(dt.timezone.utc)).days
    if days < EXPIRY_WARN_DAYS:
        raise RuntimeError(f"token expires in {days} days")
    return f"connected, {days} days left"


def _youtube() -> str:
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    for label, value in (
        ("YOUTUBE_CLIENT_ID", settings.youtube_client_id),
        ("YOUTUBE_CLIENT_SECRET", settings.youtube_client_secret),
        ("YOUTUBE_REFRESH_TOKEN", settings.youtube_refresh_token),
    ):
        _require(value, label)
    Credentials(
        None,
        refresh_token=settings.youtube_refresh_token,
        client_id=settings.youtube_client_id,
        client_secret=settings.youtube_client_secret,
        token_uri="https://oauth2.googleapis.com/token",
    ).refresh(Request())
    return f"refresh token valid, privacy={settings.youtube_privacy}"


def _require(value: object, label: str) -> str:
    if not value:
        raise RuntimeError(f"{label} is empty")
    return "set"


def _telegram() -> str:
    ids = approver_ids()
    if not settings.telegram_bot_token and not ids:
        if settings.dashboard_password:
            return "off, review and packs in the dashboard only"
        raise RuntimeError("set TELEGRAM_BOT_TOKEN and approvers, or DASHBOARD_PASSWORD")
    _require(settings.telegram_bot_token, "TELEGRAM_BOT_TOKEN")
    if not ids:
        raise RuntimeError("no approver chat ids")
    return f"{len(ids)} chat id(s)"


def _dashboard() -> str:
    if not settings.dashboard_password:
        return "off (DASHBOARD_PASSWORD is empty)"
    return f"on at http://localhost:{settings.web_port}"


def _binary(name: str) -> str:
    if not shutil.which(name):
        raise RuntimeError(f"{name} not found on PATH")
    return "found"


def _peak_times() -> str:
    import pathlib

    body = pathlib.Path("config/peak_times.yaml").read_text()
    if "placeholder" in body.lower():
        raise RuntimeError("config/peak_times.yaml still holds placeholders")
    return "customised"


def _drive_packs() -> str:
    from affiliate.publish.drive_export import _service

    _service()
    return "refresh token valid"


CHECKS = [
    ("database", _db),
    ("redis", _redis),
    ("ffmpeg", lambda: _binary("ffmpeg")),
    ("llm key", lambda: _require(
        settings.anthropic_api_key if settings.llm_provider == "anthropic" else settings.openrouter_api_key,
        f"{settings.llm_provider} api key")),
    ("telegram", _telegram),
    ("dashboard", _dashboard),
    ("drive", _drive),
]
DRIVE_PACK_CHECKS = [("drive packs", _drive_packs)]
AUTO_PUBLISH_CHECKS = [
    ("youtube account", _youtube),
    ("instagram account", lambda: _account(Platform.instagram)),
    ("peak times", _peak_times),
]


def active_checks() -> list:
    checks = list(CHECKS)
    if settings.drive_refresh_token:
        checks += DRIVE_PACK_CHECKS
    if settings.auto_publish:
        checks += AUTO_PUBLISH_CHECKS
    return checks


def main() -> int:
    failed = 0
    for name, check in active_checks():
        try:
            print(f"OK    {name}: {check()}")
        except Exception as exc:
            failed += 1
            print(f"FAIL  {name}: {type(exc).__name__}: {exc}"[:200])
    print(f"DRY_RUN={settings.dry_run}" + ("" if settings.dry_run else "  (live publishing is ON)"))
    print(f"AUTO_PUBLISH={settings.auto_publish}" + ("" if settings.auto_publish else "  (manual packs, account checks skipped)"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
