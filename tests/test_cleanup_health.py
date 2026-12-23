from __future__ import annotations

import datetime as dt
from collections import namedtuple

import pytest

from config.settings import settings
from db.models import JobEvent, Platform, Render, SourceType, Video, VideoStatus
from db.session import get_session
from affiliate import cleanup, health
from affiliate.publish.packs import pack_folder

NOW = dt.datetime(2026, 12, 23, 1, 0, tzinfo=dt.timezone.utc)


def _video(vid, status, days_ago):
    return Video(id=vid, drive_file_id=f"local:{vid}", checksum=str(vid), source_type=SourceType.final, sku="REFI",
                 file_name=f"{vid}.mp4", status=status, updated_at=NOW - dt.timedelta(days=days_ago))


def _files(root, vid):
    (root / "incoming").mkdir(parents=True, exist_ok=True)
    source = root / "incoming" / f"{vid}.mp4"
    source.write_bytes(b"x" * 2_000_000)
    render_dir = root / "renders" / str(vid) / "v1"
    render_dir.mkdir(parents=True)
    render = render_dir / "tiktok.mp4"
    render.write_bytes(b"x" * 1000)
    cover = render_dir / "tiktok_cover.jpg"
    cover.write_bytes(b"jpg")
    return source, render, cover


@pytest.fixture()
def media(web_env):
    root = web_env / "media"
    return root


def test_old_finished_videos_lose_only_their_video_files(media, monkeypatch):
    monkeypatch.setattr(settings, "media_retention_days", 30)
    old = _files(media, 1)
    recent = _files(media, 2)
    waiting = _files(media, 3)
    with get_session() as s:
        s.add_all([_video(1, VideoStatus.completed, 40), _video(2, VideoStatus.completed, 5),
                   _video(3, VideoStatus.approved, 90)])
        s.flush()
        for vid, files in ((1, old), (2, recent), (3, waiting)):
            s.add(Render(video_id=vid, platform=Platform.tiktok, plan_version=1, file_path=str(files[1])))
    pack = pack_folder(Platform.tiktok, _video(1, VideoStatus.completed, 40))
    pack.mkdir(parents=True)
    (pack / "v1.mp4").write_bytes(b"x")
    (pack / "v1.txt").write_text("caption")

    assert cleanup.clean_old_media(NOW) == 1
    assert cleanup.clean_old_media(NOW) == 0
    assert not old[0].exists() and not old[1].exists() and old[2].exists()
    assert not (pack / "v1.mp4").exists() and (pack / "v1.txt").exists()
    assert all(p.exists() for p in recent + waiting)
    with get_session() as s:
        event = s.query(JobEvent).filter_by(video_id=1, step="cleanup").one()
        assert event.message == "2 MB freed"


def test_retention_zero_keeps_everything(media, monkeypatch):
    monkeypatch.setattr(settings, "media_retention_days", 0)
    files = _files(media, 1)
    with get_session() as s:
        s.add(_video(1, VideoStatus.completed, 400))
    assert cleanup.clean_old_media(NOW) == 0 and files[0].exists()


def test_packs_page_says_files_were_removed(web, media, monkeypatch):
    with get_session() as s:
        s.add(_video(1, VideoStatus.completed, 40))
        s.flush()
        s.add(Render(video_id=1, platform=Platform.tiktok, plan_version=1, file_path=str(media / "gone.mp4")))
        s.add(JobEvent(video_id=1, step="cleanup", status="done", message="2 MB freed"))
    assert "The video files were removed" in web.get("/videos/1/packs").text


class FakeRedis:
    def __init__(self, value=None, down=False):
        self.value, self.down = value, down

    def get(self, key):
        if self.down:
            raise health.redis.ConnectionError("down")
        return self.value

    def set(self, key, value):
        self.value = value


Usage = namedtuple("Usage", "total used free")


@pytest.fixture()
def probes(monkeypatch):
    state = {"redis": FakeRedis(), "served": True, "usage": Usage(100, 50, 50)}
    monkeypatch.setattr(health, "_redis", lambda: state["redis"])
    monkeypatch.setattr(health, "_video_queue_served", lambda: state["served"])
    monkeypatch.setattr(health.shutil, "disk_usage", lambda path: state["usage"])
    return state


def test_healthy_system_has_no_problems(probes):
    health.record_heartbeat()
    now = float(probes["redis"].value) + 60
    assert health.find_problems(started_at=0, now=now) == {}


def test_each_failure_is_reported(probes):
    probes["redis"].value = b"1000"
    probes["served"] = False
    probes["usage"] = Usage(100, 90, 10)
    problems = health.find_problems(started_at=0, now=1000 + 25 * 60)
    assert set(problems) == {"schedule", "worker", "disk"}
    assert "25 minutes" in problems["schedule"] and "90% full" in problems["disk"]


def test_missing_heartbeat_waits_for_the_grace_period(probes):
    assert "schedule" not in health.find_problems(started_at=1000, now=1000 + 60)
    assert "schedule" in health.find_problems(started_at=1000, now=1000 + 21 * 60)


def test_redis_down_is_one_problem(probes):
    probes["redis"] = FakeRedis(down=True)
    assert set(health.find_problems(started_at=0, now=10)) == {"redis"}


def test_watchdog_alerts_once_a_day_and_when_resolved():
    sent = []
    dog = health.Watchdog(send=lambda subject, body: sent.append((subject, body)) or True)
    dog.step({"disk": "Disk 90% full"}, now=0)
    dog.step({"disk": "Disk 90% full"}, now=600)
    assert [s for s, _ in sent] == ["Affiliate needs attention"] and "Disk 90% full" in sent[0][1]
    dog.step({"disk": "Disk 90% full", "worker": "No worker"}, now=1200)
    assert len(sent) == 2 and "No worker" in sent[1][1]
    dog.step({"disk": "Disk 90% full", "worker": "No worker"}, now=1200 + 24 * 3600)
    assert len(sent) == 3
    dog.step({}, now=1200 + 25 * 3600)
    assert sent[-1][0] == "Affiliate is back to normal"
    dog.step({}, now=1200 + 26 * 3600)
    assert len(sent) == 4


def test_failed_email_is_retried_next_round():
    results = iter([False, True])
    sent = []
    dog = health.Watchdog(send=lambda subject, body: sent.append(subject) or next(results))
    dog.step({"disk": "x"}, now=0)
    dog.step({"disk": "x"}, now=300)
    assert sent == ["Affiliate needs attention"] * 2


def test_cleanup_and_heartbeat_are_scheduled():
    from affiliate.celery_app import beat_schedule

    assert {"clean-media", "heartbeat"} <= set(beat_schedule(False))
