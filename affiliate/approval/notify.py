from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy import select

from db.models import EditPlan, JobEvent, Render, Video, VideoStatus
from db.session import get_session
from db.states import log_event
from affiliate.approval.telegram import approver_ids, send_message, send_video
from affiliate.products.catalog import video_products
from affiliate.publish.affiliate import affiliate_footer, with_footer
from affiliate.specs import load_brand, load_platforms

MAX_FILE_BYTES = 49 * 1024 * 1024


def make_keyboard(video_id: int, plan_version: int) -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [
                {
                    "text": "✅ Setujui",
                    "callback_data": f"a:{video_id}:{plan_version}",
                },
                {
                    "text": "❌ Tolak",
                    "callback_data": f"r:{video_id}:{plan_version}",
                },
            ]
        ]
    }


def format_caption(
    platform: str,
    duration_s: float | None,
    product_name: str | None,
    sku: str | None,
    platform_plan: dict[str, Any],
    is_last: bool = False,
    footer: str = "",
) -> str:
    lines = [f"Platform: {platform}"]
    if duration_s is not None:
        lines.append(f"Durasi: {duration_s:.1f}s")
    if sku:
        lines.append(f"SKU: {sku}")
    if product_name:
        lines.append(f"Produk: {product_name}")

    title = platform_plan.get("title")
    caption = platform_plan.get("caption")
    desc = platform_plan.get("description")
    tags = platform_plan.get("hashtags")

    if title:
        lines.append(f"Judul: {title}")
    if caption:
        lines.append(f"Caption: {caption}")
    elif desc:
        lines.append(f"Deskripsi: {desc}")

    tail: list[str] = [footer] if footer else []
    if tags:
        if isinstance(tags, (list, tuple)):
            tags_str = " ".join(str(t) for t in tags)
        else:
            tags_str = str(tags)
        tail.append(f"Tags: {tags_str}")

    if is_last:
        tail.append("Keputusan berlaku untuk semua platform.")

    head = "\n".join(lines)
    if not tail:
        return head if len(head) <= 1000 else head[:997] + "..."
    return with_footer(head, "\n\n".join(tail), 1000)


def send_pending_approvals() -> int:
    approvers = approver_ids()
    if not approvers:
        return 0

    errors: list[Exception] = []
    notified_count = 0

    with get_session() as session:
        videos = session.scalars(
            select(Video)
            .where(Video.status == VideoStatus.awaiting_approval)
            .order_by(Video.id.asc())
        ).all()

        for video in videos:
            latest_plan = session.scalars(
                select(EditPlan)
                .where(EditPlan.video_id == video.id)
                .order_by(EditPlan.version.desc())
            ).first()
            if not latest_plan:
                continue

            request_tag = f"plan v{latest_plan.version}"
            if session.scalar(
                select(JobEvent.id).where(
                    JobEvent.video_id == video.id,
                    JobEvent.step == "approval",
                    JobEvent.status == "requested",
                    JobEvent.message == request_tag,
                )
            ):
                continue

            renders = session.scalars(
                select(Render)
                .where(
                    Render.video_id == video.id,
                    Render.plan_version == latest_plan.version,
                )
                .order_by(Render.id.asc())
            ).all()
            if not renders:
                continue

            specs = load_platforms()
            products = video_products(session, video)
            product_name = ", ".join(p.name for p in products) or None
            footer = affiliate_footer(products, load_brand().disclosure)
            plan_json = latest_plan.plan_json or {}
            keyboard = make_keyboard(video.id, latest_plan.version)

            try:
                for approver_id in sorted(approvers):
                    for idx, render in enumerate(renders):
                        is_last = idx == len(renders) - 1
                        platform_name = (
                            render.platform.value
                            if hasattr(render.platform, "value")
                            else str(render.platform)
                        )
                        platform_plan = (
                            plan_json.get("platforms", {}).get(platform_name)
                            or {}
                        )
                        caption = format_caption(
                            platform=platform_name,
                            duration_s=render.duration_s,
                            product_name=product_name,
                            sku=video.sku,
                            platform_plan=platform_plan,
                            is_last=is_last,
                            footer=footer,
                        )

                        p = Path(render.file_path)
                        is_oversized = False
                        try:
                            if p.is_file() and p.stat().st_size > MAX_FILE_BYTES:
                                is_oversized = True
                        except OSError:
                            pass

                        reply_markup = keyboard if is_last else None
                        if is_oversized:
                            msg_text = (
                                f"File terlalu besar untuk Telegram (>49 MB): "
                                f"{render.file_path}\n\n{caption}"
                            )
                            if len(msg_text) > 4000:
                                msg_text = msg_text[:3997] + "..."
                            send_message(
                                chat_id=approver_id,
                                text=msg_text,
                                reply_markup=reply_markup,
                            )
                        else:
                            send_video(
                                chat_id=approver_id,
                                path=render.file_path,
                                caption=caption,
                                reply_markup=reply_markup,
                                width=specs[render.platform].width,
                                height=specs[render.platform].height,
                                duration_s=render.duration_s,
                            )

                log_event(session, video.id, "approval", "requested", request_tag)
                session.commit()
                notified_count += 1
            except Exception as exc:
                session.rollback()
                errors.append(exc)

    if errors:
        if len(errors) == 1:
            raise errors[0]
        raise RuntimeError(
            f"{len(errors)} error(s) occurred while sending approvals: {errors}"
        )

    return notified_count

