from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

import redis

from config.logging_config import get_logger
from config.settings import BASE_DIR, settings
from affiliate import mailer

log = get_logger(__name__)

HEARTBEAT_KEY = "affiliate:heartbeat"
DRIVE_SCAN_KEY = "affiliate:drive_scan"
DRIVE_FAIL_S = 20 * 60
STALE_S = 20 * 60
MIN_FREE_BYTES = 10 * 1024**3
REPEAT_S = 24 * 3600
VIDEO_QUEUE = "heavy"


def _redis() -> redis.Redis:
    return redis.Redis.from_url(settings.redis_url, socket_timeout=5, socket_connect_timeout=5)


def record_heartbeat() -> None:
    _redis().set(HEARTBEAT_KEY, int(time.time()))


def record_drive_scan(new: int = 0, error: str = "", now: float | None = None) -> None:
    now = time.time() if now is None else now
    try:
        previous = read_drive_scan() or {}
        failing_since = (previous.get("failing_since") or now) if error else None
        state = {"at": now, "new": new, "error": error[:300], "failing_since": failing_since}
        _redis().set(DRIVE_SCAN_KEY, json.dumps(state))
    except redis.RedisError as exc:
        log.warning("drive scan state not saved: %s", exc)


def read_drive_scan() -> dict | None:
    raw = _redis().get(DRIVE_SCAN_KEY)
    return json.loads(raw) if raw else None


def _media_root() -> Path:
    media = Path(settings.media_dir)
    return media if media.is_absolute() else BASE_DIR / media


def _video_queue_served() -> bool:
    from affiliate.celery_app import celery_app

    try:
        queues = celery_app.control.inspect(timeout=5).active_queues() or {}
    except Exception as exc:
        log.warning("worker inspect failed: %s", exc)
        return False
    return any(q.get("name") == VIDEO_QUEUE for qs in queues.values() for q in qs)


def find_problems(started_at: float, now: float) -> dict[str, str]:
    problems: dict[str, str] = {}
    try:
        last = _redis().get(HEARTBEAT_KEY)
    except redis.RedisError:
        return {"redis": "Redis is not reachable, so no background job can run."}
    since = max(float(last) if last else 0.0, started_at)
    if now - since > STALE_S:
        problems["schedule"] = (f"No scheduled job has run for {int((now - since) // 60)} minutes. "
                                "The beat scheduler or the light worker is down.")
    if settings.drive_final_folder_id:
        scan = read_drive_scan()
        if scan and scan.get("failing_since") and now - scan["failing_since"] >= DRIVE_FAIL_S:
            problems["drive"] = (f"Google Drive could not be read for {int((now - scan['failing_since']) // 60)} "
                                 f"minutes: {scan['error']}. New videos in Drive wait until this is fixed.")
    if not _video_queue_served():
        problems["worker"] = "No worker is processing videos, so uploads wait in the queue."
    root = _media_root()
    usage = shutil.disk_usage(root if root.exists() else BASE_DIR)
    if usage.free < MIN_FREE_BYTES:
        problems["disk"] = (f"Only {usage.free / 1024**3:.1f} GB of disk space is left, and rendering a video "
                            "needs a few GB. Free up space, lower MEDIA_RETENTION_DAYS, or delete old videos.")
    return problems


class Watchdog:
    def __init__(self, send=None):
        self.send = send or _send
        self.alerted: dict[str, float] = {}

    def step(self, problems: dict[str, str], now: float) -> None:
        due = [k for k in problems if now - self.alerted.get(k, -REPEAT_S) >= REPEAT_S]
        resolved = [k for k in self.alerted if k not in problems]
        if due:
            body = "\n".join(f"- {text}" for text in problems.values())
            if self.send("Affiliate needs attention", body + _footer()):
                self.alerted.update({k: now for k in problems})
        if resolved:
            if self.send("Affiliate is back to normal", "The problems reported earlier are resolved." + _footer()):
                for k in resolved:
                    self.alerted.pop(k, None)


def _footer() -> str:
    url = settings.dashboard_url.strip().rstrip("/")
    return f"\n\n{url}" if url else ""


def _send(subject: str, body: str) -> bool:
    log.warning("%s: %s", subject, body.replace("\n", " "))
    if not mailer.enabled():
        return True
    try:
        mailer.send_email(subject, body)
    except Exception as exc:
        log.error("health email failed: %s", exc)
        return False
    return True
