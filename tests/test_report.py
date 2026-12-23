import datetime as dt

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import db.session
from db.models import (
    Approval, ApprovalStatus, Base, JobEvent, Platform, Post, PostStatus, Render, SourceType, Video, VideoStatus,
)
from db.session import get_session
from affiliate import report

NOW = dt.datetime(2026, 11, 30, 1, 0, tzinfo=dt.timezone.utc)
OLD = NOW - dt.timedelta(days=10)
RECENT = NOW - dt.timedelta(days=1)


@pytest.fixture()
def env(monkeypatch):
    eng = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    monkeypatch.setattr(db.session, "SessionLocal", sessionmaker(bind=eng, autoflush=False, expire_on_commit=False))
    sent = []
    monkeypatch.setattr(report, "notify", lambda subject, text: sent.append(text))
    with get_session() as s:
        for vid, created in ((1, RECENT), (2, RECENT), (3, OLD)):
            s.add(Video(id=vid, drive_file_id=f"d{vid}", checksum=f"c{vid}", source_type=SourceType.final,
                        file_name=f"{vid}.mp4", status=VideoStatus.approved, created_at=created))
        s.flush()
        for rid, vid in ((1, 1), (2, 1), (3, 2), (4, 3)):
            s.add(Render(id=rid, video_id=vid, platform=Platform.youtube if rid != 2 else Platform.instagram,
                         plan_version=1, file_path="x.mp4"))
        s.flush()
        s.add_all([
            Approval(render_id=1, status=ApprovalStatus.approved, decided_by="1", decided_at=RECENT),
            Approval(render_id=2, status=ApprovalStatus.approved, decided_by="1", decided_at=RECENT),
            Approval(render_id=3, status=ApprovalStatus.rejected, decided_by="1", decided_at=RECENT),
            Approval(render_id=4, status=ApprovalStatus.approved, decided_by="1", decided_at=OLD),
            Post(video_id=1, render_id=1, platform=Platform.youtube, status=PostStatus.published,
                 published_at=RECENT),
            Post(video_id=3, render_id=4, platform=Platform.youtube, status=PostStatus.published,
                 published_at=OLD),
            JobEvent(video_id=2, step="uploaded", status="done", message="tiktok v1 by 1", created_at=RECENT),
            JobEvent(video_id=3, step="uploaded", status="done", message="tiktok v1 by 1", created_at=OLD),
        ])
    return sent


def test_counts_only_last_seven_days_and_videos_not_renders(env):
    counts = report.send_weekly_report(NOW)
    assert counts == {"processed": 2, "approved": 1, "rejected": 1, "published": 2}
    assert len(env) == 1
    assert "Approved: 1" in env[0] and "Rejected: 1" in env[0] and "Videos in: 2" in env[0]


def test_beat_runs_publish_tasks_only_with_auto_publish():
    from affiliate.celery_app import AUTO_PUBLISH_TASKS, beat_schedule

    manual = beat_schedule(False)
    assert not set(AUTO_PUBLISH_TASKS) & set(manual)
    assert {"export-packs", "weekly-report", "send-approvals"} <= set(manual)
    assert set(AUTO_PUBLISH_TASKS) <= set(beat_schedule(True))
