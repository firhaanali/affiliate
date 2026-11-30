from __future__ import annotations

from pathlib import Path

from config.settings import settings
from db.models import Transcript, Video, VideoStatus
from db.session import get_session
from affiliate.analysis.transcribe import transcribe
from affiliate.engine import register_step


@register_step(
    "analyze", requires=VideoStatus.discovered, produces=VideoStatus.analyzed
)
def analyze(video_id: int) -> VideoStatus | None:
    with get_session() as session:
        video = session.get(Video, video_id)
        if video is None:
            raise FileNotFoundError(f"Video {video_id} not found in database")
        file_name = video.file_name

    suffix = Path(file_name).suffix
    file_path = Path(settings.media_dir) / "incoming" / f"{video_id}{suffix}"
    if not file_path.is_file():
        raise FileNotFoundError(
            f"Source file for video {video_id} not found at {file_path}"
        )

    result = transcribe(file_path)

    with get_session() as session:
        existing = session.get(Transcript, video_id)
        words_payload = {
            "duration_s": result.duration_s,
            "words": result.words,
        }
        if existing is not None:
            existing.language = result.language
            existing.srt = result.srt
            existing.words_json = words_payload
        else:
            transcript = Transcript(
                video_id=video_id,
                language=result.language,
                srt=result.srt,
                words_json=words_payload,
            )
            session.add(transcript)

    return None
