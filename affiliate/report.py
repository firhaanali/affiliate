from __future__ import annotations

import datetime as dt

from sqlalchemy import func, select

from zoneinfo import ZoneInfo

from config.settings import settings
from db.models import Approval, ApprovalStatus, JobEvent, Post, PostStatus, Render, Video, VideoStatus
from db.session import get_session
from affiliate import mailer
from affiliate.alerts import notify
from affiliate.products import sales
from affiliate.products.recommend import daily_picks
from affiliate.publish.packs import waiting_for_upload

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


def _link(path: str) -> str:
    base = settings.dashboard_url.strip().rstrip("/")
    return f" {base}{path}" if base else ""


def impact_lines(session, now: dt.datetime) -> list[str]:
    if not sales.enabled():
        return []
    items = sales.finished_impacts(session, now.astimezone(ZoneInfo(settings.timezone)).date())
    if not items:
        return []
    lines = ["", "Sales after upload, 7 days before vs 7 days after"]
    for item in items:
        video = item["video"]
        products = ", ".join(f"{p['name']} {p['before']} → {p['after']}" for p in item["products"])
        lines.append(f"#{video.id} {video.file_name}: {products} ({item['change']:+d}){_link(f'/videos/{video.id}')}")
    return lines


def send_weekly_report(now: dt.datetime | None = None) -> dict[str, int]:
    now = now or dt.datetime.now(dt.timezone.utc)
    counts = weekly_counts(now)
    with get_session() as session:
        extra = impact_lines(session, now)
    notify("Affiliate weekly report", "\n".join([
        "Last 7 days",
        f"Videos in: {counts['processed']}",
        f"Approved: {counts['approved']}",
        f"Rejected: {counts['rejected']}",
        f"Posted: {counts['published']}",
        *extra,
    ]))
    return counts


def _video_line(video: Video, path: str) -> str:
    product = video.sku or "product not recognised, choose it on the video page"
    return f"- #{video.id} {video.file_name} ({product}){_link(path)}"


def daily_digest(session, now: dt.datetime) -> tuple[str, str] | None:
    review = session.scalars(select(Video).where(Video.status == VideoStatus.awaiting_approval).order_by(Video.id)).all()
    ready_ids = sorted(waiting_for_upload(session))
    ready = [session.get(Video, vid) for vid in ready_ids]
    failed = session.scalars(select(Video).where(Video.status == VideoStatus.failed).order_by(Video.id)).all()
    picks = daily_picks(session, now)
    if not (review or ready or failed or picks):
        return None
    lines, subject = [], []
    for label, videos, path in (("Needs review", review, "/videos/{}/review"),
                                ("Ready to upload", ready, "/videos/{}/packs"),
                                ("Failed", failed, "/videos/{}")):
        if videos:
            subject.append(f"{len(videos)} {label.lower()}")
            lines += [f"{label} ({len(videos)})", *(_video_line(v, path.format(v.id)) for v in videos), ""]
    if picks:
        lines += ["Videos to make today",
                  *(f"{i}. {p['product'].name} ({p['product'].sku}): {', '.join(p['reasons'])}{_link('/upload?sku=' + p['product'].sku)}"
                    for i, p in enumerate(picks, start=1))]
    title = "Affiliate today: " + (", ".join(subject) if subject else "videos to make")
    return title, "\n".join(lines).strip()


def send_daily_digest(now: dt.datetime | None = None) -> bool:
    with get_session() as session:
        digest = daily_digest(session, now or dt.datetime.now(dt.timezone.utc))
    if digest is None:
        return False
    mailer.send_email(*digest)
    return True
