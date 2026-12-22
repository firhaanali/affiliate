from __future__ import annotations

from pathlib import Path
import shutil

from sqlalchemy import select

from config.logging_config import get_logger
from config.settings import BASE_DIR, settings
from db.models import EditPlan, JobEvent, Platform, Product, Render, Video, VideoStatus
from db.session import get_session
from db.states import advance, log_event
from affiliate.approval.notify import MAX_FILE_BYTES
from affiliate.approval.telegram import approver_ids, send_message, send_photo, send_video
from affiliate.planner.schema import format_price
from affiliate.products.catalog import video_products
from affiliate.publish import drive_export
from affiliate.render.cover import cover_path
from affiliate.publish.affiliate import affiliate_footer
from affiliate.specs import load_brand

log = get_logger(__name__)

STEP = "shopee_pack"
UPLOADED = "uploaded"
HINT = "Video tanpa musik: pilih lagu yang sedang tren di aplikasi"
TEXT_LIMIT = 4000
PACKS = {
    Platform.shopee: (STEP, "shopee_ready", "Shopee Video"),
    Platform.tiktok: ("tiktok_pack", "tiktok_ready", "TikTok"),
    Platform.youtube: ("youtube_pack", "youtube_ready", "YouTube Shorts"),
    Platform.instagram: ("instagram_pack", "instagram_ready", "Instagram Reels"),
}
CART = {Platform.shopee, Platform.tiktok}


def manual_platforms() -> set[Platform]:
    if settings.auto_publish:
        return {Platform.shopee, Platform.tiktok}
    return set(PACKS)


def _export_dir(folder: str) -> Path:
    media = Path(settings.media_dir)
    return (media if media.is_absolute() else BASE_DIR / media) / folder


def _caption_text(platform: Platform, plan: dict, products: list[Product]) -> str:
    section = (plan.get("platforms") or {}).get(platform.value) or {}
    body = section.get("caption") or section.get("description") or ""
    tags = " ".join(section.get("hashtags") or [])
    footer = affiliate_footer([] if platform in CART else products, load_brand().disclosure)
    parts = []
    if section.get("title"):
        parts.append(f"JUDUL:\n{section['title']}")
    parts.append("CAPTION (salin semua):\n" + "\n\n".join(x for x in (body.strip(), footer, tags) if x))
    if section.get("sound_hint"):
        parts.append(f"SARAN GAYA LAGU (pilih di aplikasi):\n{section['sound_hint']}")
    if products:
        label = "PRODUK DI KERANJANG KUNING" if platform in CART else "PRODUK YANG DITAUTKAN"
        lines = []
        for i, product in enumerate(products, start=1):
            name = product.name if product.price is None else f"{product.name} - {format_price(product.price)}"
            lines.append(f"{i}. {name} (SKU {product.sku})")
            if product.product_url:
                lines.append(f"   {product.product_url}")
        parts.append(f"{label}:\n" + "\n".join(lines))
    return "\n\n".join(parts)


def mark_uploaded(video_id: int, plan_version: int, platform: str, by: str) -> bool:
    message = f"{platform} v{plan_version} by {by}"[:200]
    with get_session() as session:
        if session.scalar(select(JobEvent.id).where(
            JobEvent.video_id == video_id, JobEvent.step == UPLOADED,
            JobEvent.message.like(f"{platform} v{plan_version} %"),
        )):
            return False
        log_event(session, video_id, UPLOADED, "done", message)
        session.commit()
    return True


def _finish_if_all_packed(session, video: Video) -> None:
    if settings.auto_publish or video.status != VideoStatus.approved:
        return
    session.flush()
    renders = session.scalars(select(Render).where(Render.video_id == video.id)).all()
    if not renders:
        return
    version = max(r.plan_version for r in renders)
    tag = f"v{version}"
    for render in renders:
        if render.plan_version != version:
            continue
        step = PACKS[render.platform][0]
        if not session.scalar(select(JobEvent.id).where(
            JobEvent.video_id == video.id, JobEvent.step == step, JobEvent.message == tag
        )):
            return
    advance(session, video.id, VideoStatus.completed, step="pack")
    session.commit()


def export_packs() -> int:
    created = 0
    with get_session() as session:
        videos = session.scalars(
            select(Video).where(Video.status.in_([VideoStatus.approved, VideoStatus.completed])).order_by(Video.id)
        ).all()
        for video in videos:
            manual = manual_platforms()
            for platform, (step, folder_name, label) in PACKS.items():
                if platform not in manual:
                    continue
                render = session.scalars(
                    select(Render)
                    .where(Render.video_id == video.id, Render.platform == platform)
                    .order_by(Render.plan_version.desc(), Render.id.desc())
                ).first()
                if render is None:
                    continue
                tag = f"v{render.plan_version}"
                if session.scalar(
                    select(JobEvent.id).where(
                        JobEvent.video_id == video.id, JobEvent.step == step, JobEvent.message == tag
                    )
                ):
                    continue

                plan = session.scalar(
                    select(EditPlan.plan_json).where(
                        EditPlan.video_id == video.id, EditPlan.version == render.plan_version
                    )
                ) or {}
                caption = _caption_text(platform, plan, video_products(session, video))

                folder = _export_dir(folder_name) / (video.sku or f"video-{video.id}")
                folder.mkdir(parents=True, exist_ok=True)
                target = folder / f"{tag}.mp4"
                text_file = folder / f"{tag}.txt"
                shutil.copyfile(render.file_path, target)
                text_file.write_text(caption, encoding="utf-8")
                files = [target, text_file]
                source_cover = cover_path(Path(render.file_path))
                cover = folder / f"{tag}_cover.jpg"
                if source_cover.is_file():
                    shutil.copyfile(source_cover, cover)
                    files.append(cover)
                drive_link = (
                    drive_export.upload_pack(platform.value, folder.name, files)
                    if drive_export.enabled() else None
                )

                where = f"Drive: {drive_link}" if drive_link else f"File: {target}"
                header = f"Paket {label} siap unggah manual. {HINT}.\n{where}"
                keyboard = {"inline_keyboard": [[{
                    "text": "✅ Sudah diunggah",
                    "callback_data": f"u:{video.id}:{render.plan_version}:{platform.value}",
                }]]}
                for chat_id in sorted(approver_ids()):
                    if cover in files:
                        send_photo(chat_id, cover, f"Cover {label}")
                    if target.stat().st_size > MAX_FILE_BYTES:
                        send_message(chat_id, f"Video lebih dari 49 MB, unduh dari link di bawah.\n{header}")
                    else:
                        send_video(chat_id, str(target), header[:1000])
                    send_message(chat_id, caption[:TEXT_LIMIT], reply_markup=keyboard)

                log_event(session, video.id, step, "done", tag)
                session.commit()
                created += 1
                log.info("%s pack exported for video %s (%s)", platform.value, video.id, tag)
            _finish_if_all_packed(session, video)
    return created
