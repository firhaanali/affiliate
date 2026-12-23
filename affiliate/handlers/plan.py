from __future__ import annotations

from sqlalchemy import select

from db.models import (
    Approval,
    Asset,
    AssetType,
    EditPlan,
    Platform,
    Render,
    Transcript,
    Video,
    VideoStatus,
)
from db.session import get_session
from affiliate.engine import PermanentError, register_step
from affiliate.planner.generate import generate_edit_plan
from affiliate.products import sales
from affiliate.products.catalog import missing_skus, video_products

PLATFORMS = [Platform.youtube, Platform.instagram, Platform.shopee, Platform.tiktok]
MAX_PLAN_VERSIONS = 3
DEFAULT_REPLAN_NOTE = (
    "Rencana sebelumnya ditolak tanpa catatan. Buat versi yang jelas berbeda: pilih bagian "
    "trim lain, hook baru, dan gaya teks yang berbeda."
)


def _available_moods(session) -> list[str]:
    tags = {
        t
        for a in session.scalars(select(Asset).where(Asset.type == AssetType.music))
        for t in a.tags or []
    }
    return sorted(tags)


def _plan_context(session, video: Video, transcript: Transcript) -> dict:
    details = [p.full_name for p in video_products(session, video) if p.full_name and p.full_name != p.name]
    return {"visual": transcript.visual_json, "product_details": details, "pre_edited": video.pre_edited,
            "winning_hooks": sales.winning_hooks(session, exclude_video_id=video.id)}


@register_step("plan", requires=VideoStatus.analyzed, produces=VideoStatus.planned)
def plan(video_id: int) -> VideoStatus | None:
    with get_session() as session:
        if (
            session.scalar(select(EditPlan.id).where(EditPlan.video_id == video_id))
            is not None
        ):
            return None
        video = session.get(Video, video_id)
        transcript = session.get(Transcript, video_id)
        if video is None or transcript is None:
            raise PermanentError(f"video {video_id} has no transcript")
        missing = missing_skus(session, video) if video.sku else [None]
        if missing:
            raise PermanentError(f"video {video_id}: SKU {missing} is not in products")
        product_name = ", ".join(p.name for p in video_products(session, video))
        srt, duration_s = transcript.srt, transcript.words_json["duration_s"]
        has_narration = video.has_narration
        moods = _available_moods(session)
        context = _plan_context(session, video, transcript)

    edit_plan, responses = generate_edit_plan(
        transcript=srt,
        duration_s=duration_s,
        product_name=product_name,
        platforms=PLATFORMS,
        moods=moods,
        has_narration=has_narration,
        **context,
    )

    with get_session() as session:
        session.add(
            EditPlan(
                video_id=video_id,
                version=1,
                plan_json=edit_plan.model_dump(mode="json"),
                llm_provider=responses[-1].provider,
                llm_model=responses[-1].model,
                cost_usd=sum(r.cost_usd for r in responses),
            )
        )
    return None


@register_step("replan", requires=VideoStatus.rejected, produces=VideoStatus.planned)
def replan(video_id: int) -> VideoStatus | None:
    with get_session() as session:
        latest = session.scalar(
            select(EditPlan.version)
            .where(EditPlan.video_id == video_id)
            .order_by(EditPlan.version.desc())
        )
        rejected = session.scalar(
            select(Render.plan_version)
            .where(Render.video_id == video_id)
            .order_by(Render.plan_version.desc())
        )
        if latest is None or rejected is None:
            raise PermanentError(f"video {video_id} has no rejected plan to revise")
        if latest > rejected:
            return None
        if latest >= MAX_PLAN_VERSIONS:
            return VideoStatus.closed
        note = session.scalar(
            select(Approval.note)
            .join(Render, Approval.render_id == Render.id)
            .where(
                Render.video_id == video_id,
                Render.plan_version == rejected,
                Approval.note.is_not(None),
            )
            .order_by(Approval.id.desc())
        )
        video = session.get(Video, video_id)
        transcript = session.get(Transcript, video_id)
        if transcript is None or video is None or not video.sku or missing_skus(session, video):
            raise PermanentError(f"video {video_id} is missing transcript or product")
        product_name = ", ".join(p.name for p in video_products(session, video))
        srt, duration_s = transcript.srt, transcript.words_json["duration_s"]
        has_narration = video.has_narration
        moods = _available_moods(session)
        context = _plan_context(session, video, transcript)

    edit_plan, responses = generate_edit_plan(
        transcript=srt,
        duration_s=duration_s,
        product_name=product_name,
        platforms=PLATFORMS,
        reviewer_note=note or DEFAULT_REPLAN_NOTE,
        moods=moods,
        has_narration=has_narration,
        **context,
    )

    with get_session() as session:
        session.add(
            EditPlan(
                video_id=video_id,
                version=latest + 1,
                plan_json=edit_plan.model_dump(mode="json"),
                llm_provider=responses[-1].provider,
                llm_model=responses[-1].model,
                cost_usd=sum(r.cost_usd for r in responses),
            )
        )
    return None
