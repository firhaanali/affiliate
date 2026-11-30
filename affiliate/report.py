from __future__ import annotations

import datetime as dt

from sqlalchemy import func, select

from db.models import Approval, ApprovalStatus, JobEvent, Post, PostStatus, Render, Video
from db.session import get_session
from affiliate.alerts import notify_approvers

PERIOD = dt.timedelta(days=7)


def weekly_counts(now: dt.datetime) -> dict[str, int]:
    since = now - PERIOD
    with get_session() as session:
        def decided(status: ApprovalStatus) -> int:
            return session.scalar(
                select(func.count(func.distinct(Render.video_id)))
                .select_from(Approval).join(Render, Render.id == Approval.render_id)
                .where(Approval.status == status, Approval.decided_at >= since)
            ) or 0

        return {
            "processed": session.scalar(select(func.count(Video.id)).where(Video.created_at >= since)) or 0,
            "approved": decided(ApprovalStatus.approved),
            "rejected": decided(ApprovalStatus.rejected),
            "published": (session.scalar(
                select(func.count(Post.id)).where(Post.status == PostStatus.published, Post.published_at >= since)
            ) or 0) + (session.scalar(
                select(func.count(JobEvent.id)).where(JobEvent.step == "uploaded", JobEvent.created_at >= since)
            ) or 0),
        }


def send_weekly_report(now: dt.datetime | None = None) -> dict[str, int]:
    counts = weekly_counts(now or dt.datetime.now(dt.timezone.utc))
    notify_approvers(
        "Laporan 7 hari terakhir\n"
        f"Video masuk: {counts['processed']}\n"
        f"Disetujui: {counts['approved']}\n"
        f"Ditolak: {counts['rejected']}\n"
        f"Terposting: {counts['published']}"
    )
    return counts
