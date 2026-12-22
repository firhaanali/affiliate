from __future__ import annotations

from pathlib import Path
import re

from sqlalchemy import select

from config.logging_config import get_logger
from config.settings import settings
from db.models import Product, SourceType, Video, VideoStatus
from db.session import get_session
from affiliate.engine import dispatch_next
from affiliate.ingest import drive

log = get_logger(__name__)

SKU_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


MAX_PRODUCTS = 5


def parse_skus(file_name: str) -> list[str] | None:
    parts = Path(file_name).stem.strip().upper().split("+")
    skus = list(dict.fromkeys(p.strip() for p in parts))
    if len(skus) > MAX_PRODUCTS or not all(SKU_PATTERN.match(s) for s in skus):
        return None
    return skus


def normalize_sku(raw: str) -> str | None:
    sku = (raw or "").strip().upper()
    return sku if SKU_PATTERN.match(sku) else None


def parse_sku(file_name: str) -> str | None:
    stem = Path(file_name).stem.strip().upper()
    if not SKU_PATTERN.match(stem):
        return None
    return stem


def scan_folder(folder_id: str | None = None) -> int:
    if folder_id:
        return _scan(folder_id, has_narration=True)
    count = _scan(settings.drive_final_folder_id, has_narration=True)
    if settings.drive_music_folder_id:
        count += _scan(settings.drive_music_folder_id, has_narration=False)
    return count


def _scan(target_folder: str, *, has_narration: bool) -> int:
    if not target_folder:
        log.warning("drive_final_folder_id is not configured")
        return 0

    drive_files = drive.list_videos(target_folder)
    if not drive_files:
        return 0

    with get_session() as session:
        existing_drive_ids = set(session.scalars(select(Video.drive_file_id)).all())
        existing_checksums = set(session.scalars(select(Video.checksum)).all())

    seen_drive_ids = set(existing_drive_ids)
    seen_checksums = set(existing_checksums)

    incoming_dir = Path(settings.media_dir) / "incoming"
    incoming_dir.mkdir(parents=True, exist_ok=True)

    new_count = 0
    failed_count = 0

    for f in drive_files:
        if not f.md5:
            log.warning("Skipping %r: Drive returned no md5 checksum", f.name)
            continue
        if f.id in seen_drive_ids or f.md5 in seen_checksums:
            log.debug("Skipping already ingested file %s (md5=%s)", f.name, f.md5)
            continue

        skus = parse_skus(f.name) or []
        sku = skus[0] if skus else None
        suffix = Path(f.name).suffix

        with get_session() as session:
            if skus:
                for s in skus:
                    if session.get(Product, s) is None:
                        log.warning("Product SKU %r for file %r not found in products table", s, f.name)
            else:
                log.warning("File %r has unparseable SKU", f.name)

            video = Video(
                drive_file_id=f.id,
                checksum=f.md5,
                source_type=SourceType.final,
                sku=sku,
                extra_skus=skus[1:],
                file_name=f.name,
                has_narration=has_narration,
                status=VideoStatus.discovered,
            )
            session.add(video)
            session.flush()
            video_id = video.id

            dest_path = incoming_dir / f"{video_id}{suffix}"

            try:
                drive.download(f.id, dest_path)
                session.commit()
            except Exception as exc:
                session.rollback()
                failed_count += 1
                log.error("Failed to download video %s (%s): %s", video_id, f.name, exc)
                if dest_path.exists():
                    try:
                        dest_path.unlink()
                    except OSError:
                        pass
                continue

        seen_drive_ids.add(f.id)
        seen_checksums.add(f.md5)
        new_count += 1
        dispatch_next(video_id, VideoStatus.discovered)

    if failed_count > 0:
        raise RuntimeError(
            f"Drive ingest encountered {failed_count} failure(s) during scan"
        )

    return new_count
