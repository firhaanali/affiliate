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
from affiliate.planner.schema import format_count, format_price

HERE = Path(__file__).parent
templates = Jinja2Templates(directory=HERE / "templates")

STATUS_LABELS = {
    "discovered": "Baru masuk",
    "analyzed": "Transkrip selesai",
    "planned": "Rencana edit selesai",
    "rendered": "Render selesai",
    "qc_failed": "Gagal QC, dirender ulang",
    "awaiting_approval": "Perlu review",
    "approved": "Disetujui, paket disiapkan",
    "ready": "Siap unggah",
    "rejected": "Ditolak, dibuat ulang",
    "completed": "Selesai",
    "closed": "Ditutup",
    "failed": "Gagal",
}
PLATFORM_LABELS = {"tiktok": "TikTok", "shopee": "Shopee Video", "youtube": "YouTube Shorts",
                   "instagram": "Instagram Reels"}
QC_LABELS = {"pending": "Menunggu", "passed": "Lolos", "failed": "Gagal"}
STEP_LABELS = {
    "analyze": "Transkrip", "plan": "Rencana edit", "replan": "Rencana edit ulang", "render": "Render",
    "qc": "Cek kualitas", "rerender": "Render ulang", "approval": "Keputusan review", "retry": "Proses ulang",
    "pack": "Paket unggah", "uploaded": "Ditandai diunggah", "publish": "Publikasi",
    **{f"{key}_pack": f"Paket {label}" for key, label in PLATFORM_LABELS.items()},
}
EVENT_STATUS_LABELS = {"succeeded": "berhasil", "done": "selesai", "failed": "gagal"}
_BY = re.compile(r"^(?:(\w+) v(\d+) )?by (.+)$")

MESSAGES = {
    "logged_out": "Anda sudah keluar",
    "product_saved": "Produk disimpan",
    "product_deleted": "Produk dihapus",
    "product_in_use": "Produk ini dipakai video, jadi tidak bisa dihapus",
    "products_imported": "CSV diimpor",
    "catalog_synced": "Produk D'Busana disinkronkan",
    "catalog_failed": "Sinkron gagal: katalog D'Busana tidak bisa dihubungi. Coba lagi sebentar lagi.",
    "catalog_off": "Isi CATALOG_API_URL di .env untuk mengambil produk D'Busana",
    "synced_readonly": "Produk ini diambil dari D'Busana; ubah datanya di toko, lalu sinkronkan",
    "uploaded": "Video diunggah dan mulai diproses",
    "duplicate": "Video yang sama sudah pernah diunggah. Ini video yang sudah ada.",
    "queued_later": "Video tersimpan, tapi worker belum berjalan. Jalankan scripts/run.sh start; video diproses otomatis.",
    "retrying": "Video diproses ulang dari langkah yang gagal",
    "cannot_retry": "Video ini tidak bisa diproses ulang dari sini",
    "not_awaiting": "Video ini sedang tidak menunggu review",
    "approved": "Disetujui. Paket unggah sedang disiapkan.",
    "rejected": "Ditolak. Rencana edit baru sedang dibuat.",
    "stale": "Versi ini sudah kedaluwarsa; ada rencana edit yang lebih baru",
    "already_decided": "Video ini sudah diputuskan sebelumnya",
    "not_ready": "Paket unggah tersedia setelah video disetujui",
    "marked_uploaded": "Ditandai sudah diunggah",
    "already_uploaded": "Platform ini sudah ditandai sebelumnya",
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
    return f"{prefix}oleh {who}"


def number(value) -> str:
    return "-" if value is None else format_count(value)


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
