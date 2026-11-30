from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Callable

from sqlalchemy import select

from config.logging_config import get_logger
from db.models import EditPlan, Platform, Post, PostStatus, Render, Video, VideoStatus
from db.session import get_session
from db.states import advance
from affiliate.publish import PermanentPublishError
from affiliate.products.catalog import video_products
from affiliate.publish.affiliate import affiliate_footer, with_footer
from affiliate.publish.instagram import MAX_CAPTION_LEN, publish_reel
from affiliate.publish.schedule import aware
from affiliate.publish.youtube import upload_short
from affiliate.specs import load_brand

log = get_logger(__name__)

IN_FLIGHT = "in_flight"
LEASE = dt.timedelta(minutes=45)
BACKOFF = (dt.timedelta(minutes=1), dt.timedelta(minutes=5), dt.timedelta(minutes=30))
MAX_ATTEMPTS = len(BACKOFF)
BATCH = 10
YOUTUBE_DESC_LEN = 4900


def _hashtag_room(hashtags: list[str], extra: str = "") -> int:
    tags = " ".join(f"#{h.strip().lstrip('#')}" for h in hashtags if h.strip())
    return len(tags) + len(extra) + 2


def _youtube(file_path: Path, plan: dict, footer: str) -> str:
    room = YOUTUBE_DESC_LEN - _hashtag_room(plan["hashtags"], extra=" #Shorts")
    return upload_short(
        file_path=file_path, title=plan["title"],
        description=with_footer(plan["description"], footer, room), hashtags=plan["hashtags"],
    )


def _instagram(file_path: Path, plan: dict, footer: str) -> str:
    room = MAX_CAPTION_LEN - _hashtag_room(plan["hashtags"])
    return publish_reel(
        file_path=file_path, caption=with_footer(plan["caption"], footer, room), hashtags=plan["hashtags"],
    )


PUBLISHERS: dict[Platform, Callable[[Path, dict, str], str]] = {
    Platform.youtube: _youtube,
    Platform.instagram: _instagram,
}


def _finalize_video(session, video_id: int) -> None:
    session.flush()
    statuses = set(session.scalars(select(Post.status).where(Post.video_id == video_id)))
    if PostStatus.scheduled in statuses:
        return
    video = session.get(Video, video_id)
    if video.status != VideoStatus.approved:
        return
    if statuses == {PostStatus.published}:
        advance(session, video_id, VideoStatus.completed, step="publish")
    else:
        advance(session, video_id, VideoStatus.failed, step="publish", message="a post failed")


def publish_due(now: dt.datetime | None = None) -> int:
    now = now or dt.datetime.now(dt.timezone.utc)
    with get_session() as session:
        ids = session.scalars(
            select(Post.id)
            .where(Post.status == PostStatus.scheduled, Post.scheduled_at <= now)
            .order_by(Post.scheduled_at).limit(BATCH)
        ).all()
    return sum(_publish_one(post_id, now) for post_id in ids)


def _publish_one(post_id: int, now: dt.datetime) -> bool:
    with get_session() as session:
        post = session.execute(
            select(Post).where(Post.id == post_id).with_for_update()
        ).scalar_one()
        if post.status != PostStatus.scheduled or post.external_id or aware(post.scheduled_at) > now:
            return False
        if post.last_error == IN_FLIGHT:
            post.status = PostStatus.failed
            post.last_error = "outcome unknown after a crash: check the platform before re-posting"
            log.error("post %s needs manual check: upload outcome unknown", post_id)
            _finalize_video(session, post.video_id)
            return False
        post.attempts += 1
        post.last_error = IN_FLIGHT
        post.scheduled_at = now + LEASE
        attempts, platform, video_id = post.attempts, post.platform, post.video_id
        render_path = Path(session.get(Render, post.render_id).file_path)
        plan_json = session.scalars(
            select(EditPlan.plan_json).where(EditPlan.video_id == video_id)
            .order_by(EditPlan.version.desc())
        ).first()
        video = session.get(Video, video_id)
        footer = affiliate_footer(video_products(session, video), load_brand().disclosure)
    plan = plan_json["platforms"][platform.value]

    error: str | None = None
    permanent = False
    external_id = None
    try:
        external_id = PUBLISHERS[platform](render_path, plan, footer)
    except PermanentPublishError as exc:
        error, permanent = str(exc), True
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"[:2000]

    with get_session() as session:
        post = session.execute(
            select(Post).where(Post.id == post_id).with_for_update()
        ).scalar_one()
        if error is None:
            post.status, post.external_id, post.last_error = PostStatus.published, external_id, None
            post.published_at = dt.datetime.now(dt.timezone.utc)
        elif permanent or attempts >= MAX_ATTEMPTS:
            post.status, post.last_error = PostStatus.failed, error
            log.error("post %s failed: %s", post_id, error)
        else:
            post.last_error = error
            post.scheduled_at = now + BACKOFF[attempts - 1]
        _finalize_video(session, video_id)
    return error is None
