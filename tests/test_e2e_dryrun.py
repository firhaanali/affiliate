from __future__ import annotations

import pytest

import sys
from pathlib import Path

from sqlalchemy import func, select

from db.models import Post, Video, VideoStatus
from db.session import get_session

scripts_dir = Path(__file__).resolve().parent.parent / "scripts"
if str(scripts_dir) not in sys.path:
    sys.path.insert(0, str(scripts_dir))

from e2e_dryrun import run_dryrun_pipeline  # noqa: E402
from affiliate.publish.runner import publish_due  # noqa: E402
from affiliate.publish.schedule import schedule_approved  # noqa: E402


@pytest.mark.slow
def test_e2e_dryrun_two_videos_and_idempotency(monkeypatch):
    import db.session
    orig_session_local = db.session.SessionLocal

    try:
        success, summary = run_dryrun_pipeline(
            num_videos=2, verbose=False, restore_session=False
        )

        assert success is True
        assert summary["all_completed"] is True
        assert summary["all_dryrun"] is True

        videos = summary["videos"]
        assert len(videos) == 2

        for v in videos:
            assert v["status"] == VideoStatus.completed.value
            assert len(v["posts"]) == 2
            for p in v["posts"]:
                assert p["status"] == "published"
                assert p["external_id"] == "DRYRUN"

        sim_now = summary["simulated_now"]
        with get_session() as s:
            initial_posts_count = s.scalar(select(func.count(Post.id)))

        re_published = publish_due(sim_now)
        assert re_published == 0

        re_scheduled = schedule_approved(sim_now)
        assert re_scheduled == 0

        with get_session() as s:
            final_posts_count = s.scalar(select(func.count(Post.id)))
            assert final_posts_count == initial_posts_count

            video_statuses = s.scalars(select(Video.status)).all()
            assert all(st == VideoStatus.completed for st in video_statuses)
    finally:
        db.session.SessionLocal = orig_session_local
