from __future__ import annotations

import datetime as dt
from pathlib import Path

from sqlalchemy import select

from config.logging_config import get_logger
from config.settings import BASE_DIR, settings
from db.models import JobEvent, Render, Video, VideoStatus
from db.session import get_session
from db.states import log_event
from affiliate.publish.packs import PACKS, pack_folder

log = get_logger(__name__)

STEP = "cleanup"
DONE = (VideoStatus.completed, VideoStatus.closed)


def _media_root() -> Path:
    media = Path(settings.media_dir)
    return media if media.is_absolute() else BASE_DIR / media


def _aware(value: dt.datetime) -> dt.datetime:
    return value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)


def cleaned(session, video_id: int) -> bool:
    return session.scalar(select(JobEvent.id).where(JobEvent.video_id == video_id, JobEvent.step == STEP)) is not None


def video_files(session, video: Video) -> list[Path]:
    files = list((_media_root() / "incoming").glob(f"{video.id}.*"))
    files += [Path(r.file_path) for r in session.scalars(select(Render).where(Render.video_id == video.id))]
    for platform in PACKS:
        folder = pack_folder(platform, video)
        if folder.is_dir():
            files += folder.glob("*.mp4")
    return [f for f in files if f.is_file()]


def clean_old_media(now: dt.datetime | None = None) -> int:
    days = settings.media_retention_days
    if days <= 0:
        return 0
    cutoff = (now or dt.datetime.now(dt.timezone.utc)) - dt.timedelta(days=days)
    count = 0
    with get_session() as session:
        videos = session.scalars(select(Video).where(Video.status.in_(DONE)).order_by(Video.id)).all()
        for video in videos:
            if _aware(video.updated_at) > cutoff or cleaned(session, video.id):
                continue
            freed = 0
            for path in video_files(session, video):
                freed += path.stat().st_size
                path.unlink()
            log_event(session, video.id, STEP, "done", f"{freed / 1_000_000:.0f} MB freed")
            session.commit()
            count += 1
            log.info("video %s: removed media files, %d bytes freed", video.id, freed)
    return count
