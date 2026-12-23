from __future__ import annotations

import datetime as dt
import hashlib
import re
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates

from config.settings import settings
from affiliate.planner.schema import format_price

HERE = Path(__file__).parent
templates = Jinja2Templates(directory=HERE / "templates")

STATUS_LABELS = {
    "discovered": "New",
    "analyzed": "Transcribed",
    "planned": "Edit plan ready",
    "rendered": "Rendered",
    "qc_failed": "Failed QC, rendering again",
    "awaiting_approval": "Needs review",
    "approved": "Approved, preparing packs",
    "ready": "Ready to upload",
    "rejected": "Rejected, redoing",
    "completed": "Done",
    "closed": "Closed",
    "failed": "Failed",
}
PLATFORM_LABELS = {"tiktok": "TikTok", "shopee": "Shopee Video", "youtube": "YouTube Shorts",
                   "instagram": "Instagram Reels"}
QC_LABELS = {"pending": "Pending", "passed": "Passed", "failed": "Failed"}
STEP_LABELS = {
    "analyze": "Transcript", "plan": "Edit plan", "replan": "New edit plan", "render": "Render",
    "qc": "Quality check", "rerender": "Render again", "approval": "Review decision", "retry": "Retry",
    "pack": "Upload pack", "cleanup": "Files cleaned up", "uploaded": "Marked uploaded", "publish": "Publish",
    **{f"{key}_pack": f"{label} pack" for key, label in PLATFORM_LABELS.items()},
}
EVENT_STATUS_LABELS = {"succeeded": "succeeded", "done": "done", "failed": "failed"}
_BY = re.compile(r"^(?:(\w+) v(\d+) )?by (.+)$")

MESSAGES = {
    "logged_out": "You are signed out",
    "product_saved": "Product saved",
    "product_deleted": "Product deleted",
    "product_in_use": "This product is used by a video, so it cannot be deleted",
    "products_imported": "CSV imported",
    "catalog_synced": "D'Busana products synced",
    "catalog_failed": "Sync failed: the D'Busana catalog could not be reached. Try again in a moment.",
    "sales_failed": "Products synced, but sales could not be read. Check SALES_API_USER and SALES_API_PASSWORD in .env.",
    "catalog_off": "Set CATALOG_API_URL in .env to pull D'Busana products",
    "synced_readonly": "This product comes from D'Busana; change it in the store, then sync",
    "uploaded": "Video uploaded and processing started",
    "duplicate": "The same video was uploaded before. This is the existing one.",
    "drive_checking": "Checking Google Drive now. New videos show up in the queue within a minute or two",
    "drive_not_queued": "Google Drive could not be checked because the worker is not running. Run scripts/run.sh start",
    "drive_off": "Google Drive is not set up. Fill in DRIVE_FINAL_FOLDER_ID in .env",
    "queued_later": "Video saved, but the worker is not running. Run scripts/run.sh start and it will be processed.",
    "product_set": "Product saved. The video continues from where it stopped",
    "product_unknown": "Choose a product from the list",
    "product_locked": "This video already has its product",
    "retrying": "Retrying the video from the step that failed",
    "cannot_retry": "This video cannot be retried from here",
    "not_awaiting": "This video is not waiting for review",
    "approved": "Approved. Upload packs are being prepared.",
    "rejected": "Rejected. A new edit plan is being made.",
    "stale": "This version is out of date; a newer edit plan exists",
    "already_decided": "This video was already decided",
    "not_ready": "Upload packs are available once the video is approved",
    "marked_uploaded": "Marked as uploaded",
    "already_uploaded": "This platform was already marked",
}


def local_time(value: str | dt.datetime | None) -> str:
    if not value:
        return ""
    moment = dt.datetime.fromisoformat(value) if isinstance(value, str) else value
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.timezone.utc)
    return moment.astimezone(ZoneInfo(settings.timezone)).strftime("%d/%m %H:%M")


def rupiah(value) -> str:
    return "-" if value is None else format_price(value)


def event_step(step: str) -> str:
    return STEP_LABELS.get(step, step)


def event_status(status: str) -> str:
    return EVENT_STATUS_LABELS.get(status) or STATUS_LABELS.get(status, status).lower()


def event_message(message: str | None) -> str:
    match = _BY.match(message or "")
    if not match:
        return message or ""
    platform, version, who = match.groups()
    prefix = f"{PLATFORM_LABELS.get(platform, platform)} v{version} " if platform else ""
    return f"{prefix}by {who}"


def number(value) -> str:
    return "-" if value is None else f"{int(value):,}"


templates.env.globals["STATUS_LABELS"] = STATUS_LABELS
templates.env.globals["static_version"] = hashlib.sha256(
    b"".join((HERE / "static" / name).read_bytes() for name in ("app.css", "app.js"))
).hexdigest()[:10]
templates.env.filters["local"] = local_time
templates.env.filters["rupiah"] = rupiah
templates.env.filters["number"] = number
templates.env.filters["event_step"] = event_step
templates.env.filters["event_status"] = event_status
templates.env.filters["event_message"] = event_message
templates.env.globals["PLATFORM_LABELS"] = PLATFORM_LABELS
templates.env.globals["QC_LABELS"] = QC_LABELS


def page(request: Request, name: str, status_code: int = 200, **context):
    context.setdefault("message", MESSAGES.get(request.query_params.get("m", "")))
    return templates.TemplateResponse(request, name, context, status_code=status_code)


def back(url: str, message: str) -> RedirectResponse:
    return RedirectResponse(f"{url}?m={message}", status_code=303)
