from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
from typing import BinaryIO
import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from config.settings import BASE_DIR, settings
from db.models import SourceType, Video, VideoStatus
from db.session import get_session

LOCAL_PREFIX = "local:"
VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".mkv", ".webm"}
MAX_UPLOAD_BYTES = 4 * 1024**3
CHUNK = 1024 * 1024


class UploadRejected(ValueError):
    pass


@dataclass(frozen=True)
class Stored:
    video_id: int
    duplicate: bool


def incoming_dir() -> Path:
    media = Path(settings.media_dir)
    folder = (media if media.is_absolute() else BASE_DIR / media) / "incoming"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def store_upload(stream: BinaryIO, file_name: str, skus: list[str], *, has_narration: bool = True,
                 pre_edited: bool = False, mute_audio: bool = False) -> Stored:
    name = Path(file_name or "").name[:300]
    suffix = Path(name).suffix.lower()
    if suffix not in VIDEO_SUFFIXES:
        raise UploadRejected(f"Format {suffix or 'without extension'} is not supported. Use MP4, MOV, M4V, MKV, or WEBM.")
    if not 1 <= len(skus) <= 5:
        raise UploadRejected("Choose 1 to 5 products.")

    part = incoming_dir() / f".upload-{uuid.uuid4().hex}.part"
    digest = hashlib.md5(usedforsecurity=False)
    size = 0
    try:
        with open(part, "wb") as out:
            while chunk := stream.read(CHUNK):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise UploadRejected("The video is larger than 4 GB.")
                digest.update(chunk)
                out.write(chunk)
        if size == 0:
            raise UploadRejected("The file is empty.")
        checksum = digest.hexdigest()
        dest: Path | None = None
        try:
            with get_session() as session:
                existing = session.scalar(select(Video.id).where(Video.checksum == checksum))
                if existing is not None:
                    return Stored(existing, duplicate=True)
                video = Video(
                    drive_file_id=f"{LOCAL_PREFIX}{checksum}", checksum=checksum, source_type=SourceType.final,
                    sku=skus[0], extra_skus=skus[1:], file_name=name, has_narration=has_narration,
                    pre_edited=pre_edited, mute_audio=mute_audio,
                    status=VideoStatus.discovered,
                )
                session.add(video)
                session.flush()
                video_id = video.id
                dest = incoming_dir() / f"{video_id}{Path(name).suffix}"
                part.replace(dest)
        except IntegrityError:
            if dest is not None:
                dest.unlink(missing_ok=True)
            with get_session() as session:
                return Stored(session.scalar(select(Video.id).where(Video.checksum == checksum)), duplicate=True)
        except Exception:
            if dest is not None:
                dest.unlink(missing_ok=True)
            raise
        return Stored(video_id, duplicate=False)
    finally:
        part.unlink(missing_ok=True)
