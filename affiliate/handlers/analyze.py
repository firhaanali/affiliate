from __future__ import annotations

from pathlib import Path

from config.settings import settings
from db.models import Transcript, Video, VideoStatus
from db.session import get_session
from affiliate.analysis.transcribe import has_speech, transcribe
from affiliate.analysis.visual import describe_video
from affiliate.products.catalog import video_products
from config.logging_config import get_logger
from affiliate.engine import register_step


log = get_logger(__name__)


@register_step(
    "analyze", requires=VideoStatus.discovered, produces=VideoStatus.analyzed
)
def analyze(video_id: int) -> VideoStatus | None:
    with get_session() as session:
        video = session.get(Video, video_id)
        if video is None:
            raise FileNotFoundError(f"Video {video_id} not found in database")
        file_name = video.file_name
        product_names = ", ".join(p.name for p in video_products(session, video))
        existing = session.get(Transcript, video_id)
        visual = existing.visual_json if existing is not None else None

    suffix = Path(file_name).suffix
    file_path = Path(settings.media_dir) / "incoming" / f"{video_id}{suffix}"
    if not file_path.is_file():
        raise FileNotFoundError(
            f"Source file for video {video_id} not found at {file_path}"
        )

    result = transcribe(file_path)
    spoken = has_speech(result)
    if visual is None:
        visual = describe_video(file_path, result.duration_s, product_names)

    with get_session() as session:
        video = session.get(Video, video_id)
        if video.has_narration and not spoken:
            log.info("video %s has no narration; subtitles and pause cuts are skipped", video_id)
            video.has_narration = False
        existing = session.get(Transcript, video_id)
        words_payload = {
            "duration_s": result.duration_s,
            "words": result.words,
        }
        if existing is not None:
            existing.language = result.language
            existing.srt = result.srt
            existing.words_json = words_payload
            existing.visual_json = visual
        else:
            transcript = Transcript(
                video_id=video_id,
                language=result.language,
                srt=result.srt,
                words_json=words_payload,
                visual_json=visual,
            )
            session.add(transcript)

    return None
