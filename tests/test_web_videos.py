from __future__ import annotations

import re

import pytest
from sqlalchemy import select

from db.models import JobEvent, Product, SourceType, Video, VideoStatus
from db.session import get_session
from affiliate import engine
from affiliate.ingest import archive, local
from affiliate.web import videos


def _text(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


@pytest.fixture()
def queued(web, monkeypatch):
    calls = []
    monkeypatch.setattr(videos, "dispatch_next", lambda vid, status: calls.append((vid, status)))
    monkeypatch.setattr(engine, "dispatch_next", lambda vid, status: calls.append((vid, status)))
    with get_session() as s:
        s.add(Product(sku="NIKI-1", name="Niki Dress", price=177000))
        s.add(Product(sku="SOCK-1", name="Kaos Kaki", price=None))
    return calls


def _upload(web, content=b"fake-video", name="review.MOV", **form):
    data = {"main_sku": "NIKI-1", "narration": "1", **form}
    return web.post("/upload", data=data, files={"file": (name, content, "video/quicktime")})


def test_upload_stores_video_and_starts_pipeline(web, web_env, queued):
    response = _upload(web, extra_skus=["SOCK-1", "NIKI-1"])
    assert response.headers["location"] == "/videos/1?m=uploaded"
    with get_session() as s:
        video = s.get(Video, 1)
        assert (video.sku, video.extra_skus, video.file_name) == ("NIKI-1", ["SOCK-1"], "review.MOV")
        assert video.drive_file_id.startswith("local:") and video.has_narration
    assert (web_env / "media" / "incoming" / "1.MOV").read_bytes() == b"fake-video"
    assert not list((web_env / "media" / "incoming").glob(".upload-*"))
    assert queued == [(1, VideoStatus.discovered)]


def test_upload_keeps_edited_and_muted_choices(web, queued):
    _upload(web, pre_edited="1", mute_audio="1")
    with get_session() as s:
        video = s.get(Video, 1)
        assert video.pre_edited and video.mute_audio
    page = web.get("/videos/1").text
    assert "Already edited" in page and "Sound removed" in page


def test_batch_upload_gets_json_answers(web, queued):
    def send(name, content, sku="NIKI-1"):
        return web.post("/upload", data={"main_sku": sku, "pre_edited": "1"}, headers={"Accept": "application/json"},
                        files={"file": (name, content, "video/mp4")})

    first = send("a.mp4", b"one")
    assert first.status_code == 200 and first.json() == {"video_id": 1, "result": "uploaded"}
    assert send("copy.mp4", b"one").json() == {"video_id": 1, "result": "duplicate"}
    bad = send("b.mp4", b"two", sku="NOPE")
    assert bad.status_code == 422 and bad.json() == {"error": "Choose the main product from the list."}
    assert send("c.txt", b"three").json()["error"].startswith("Format .txt")
    with get_session() as s:
        assert s.get(Video, 1).pre_edited and not s.get(Video, 1).has_narration


def test_batch_page_lists_products_in_the_row_template(web, queued):
    html = web.get("/upload/batch").text
    assert "data-row-template" in html and 'data-value="NIKI-1"' in html
    assert 'name="pre_edited" value="1" checked' in html
    assert 'href="/upload/batch"' in web.get("/upload").text


def test_same_video_twice_points_to_the_first_one(web, web_env, queued):
    _upload(web)
    response = _upload(web, name="copy.mp4")
    assert response.headers["location"] == "/videos/1?m=duplicate"
    assert len(queued) == 1
    assert not list((web_env / "media" / "incoming").glob(".upload-*"))


@pytest.mark.parametrize("form,name,content,error", [
    ({"main_sku": ""}, "a.mp4", b"x", "Choose the main product"),
    ({"main_sku": "NOPE"}, "a.mp4", b"x", "Choose the main product"),
    ({}, "a.txt", b"x", "is not supported"),
    ({}, "a.mp4", b"", "The file is empty"),
])
def test_bad_uploads_are_rejected(web, web_env, queued, form, name, content, error):
    response = _upload(web, content=content, name=name, **form)
    assert response.status_code == 422 and error in response.text
    with get_session() as s:
        assert s.query(Video).count() == 0
    assert queued == []


def test_too_many_products_rejected(web, queued):
    with get_session() as s:
        for i in range(5):
            s.add(Product(sku=f"P-{i}", name=f"P {i}"))
    response = _upload(web, extra_skus=[f"P-{i}" for i in range(5)])
    assert response.status_code == 422 and "1 to 5 products" in response.text


def test_upload_without_worker_is_kept_for_later(web, monkeypatch, queued):
    def down(*a):
        raise ConnectionError("redis down")
    monkeypatch.setattr(videos, "dispatch_next", down)
    assert _upload(web).headers["location"] == "/videos/1?m=queued_later"


def test_upload_page_asks_for_products_first(web):
    assert 'href="/products/new"' in web.get("/upload").text


def _video(status, **kw):
    with get_session() as s:
        s.add(Video(id=7, drive_file_id="local:abc", checksum="abc", source_type=SourceType.final, sku="NIKI-1",
                    file_name="r.mp4", status=status, **kw))


def test_queue_filters_by_group_and_shows_errors(web, queued):
    _video(VideoStatus.failed)
    with get_session() as s:
        s.add(JobEvent(video_id=7, step="plan", status="failed", message="LLM timeout"))
    html = web.get("/videos?group=failed").text
    assert "#7 r.mp4" in _text(html) and "LLM timeout" in html
    assert "#7 r.mp4" not in _text(web.get("/videos?group=review").text)


def test_retry_failed_video_resumes_from_failed_step(web, queued):
    _video(VideoStatus.failed)
    with get_session() as s:
        s.add(JobEvent(video_id=7, step="render", status="failed", message="ffmpeg"))
    assert ">Retry</button>" in web.get("/videos/7").text
    assert web.post("/videos/7/retry").headers["location"] == "/videos/7?m=retrying"
    with get_session() as s:
        assert s.get(Video, 7).status == VideoStatus.planned
    assert queued == [(7, VideoStatus.planned)]
    assert web.post("/videos/7/retry").headers["location"] == "/videos/7?m=cannot_retry"


def test_publish_failures_are_not_retried_here(web, queued):
    _video(VideoStatus.failed)
    with get_session() as s:
        s.add(JobEvent(video_id=7, step="publish", status="failed"))
    assert ">Retry</button>" not in web.get("/videos/7").text
    assert web.post("/videos/7/retry").headers["location"] == "/videos/7?m=cannot_retry"


def test_detail_flags_missing_products_and_404(web, queued):
    _video(VideoStatus.discovered, extra_skus=["GONE-1"])
    html = web.get("/videos/7").text
    assert "Niki Dress" in html and "GONE-1" in html and "Not in the product list yet" in html
    assert web.get("/videos/999").status_code == 404


def test_drive_archive_skips_local_uploads(web, monkeypatch):
    _video(VideoStatus.completed)
    monkeypatch.setattr(archive.settings, "drive_done_folder_id", "done")
    moved = []
    monkeypatch.setattr(archive.drive, "move_file", lambda *a: moved.append(a))
    assert archive.archive_finished() == 0 and moved == []
    with get_session() as s:
        assert s.scalar(select(JobEvent.id).where(JobEvent.step == "drive")) is None


def test_store_upload_cleans_part_file_when_size_limit_hit(web_env, monkeypatch):
    monkeypatch.setattr(local, "MAX_UPLOAD_BYTES", 3)
    import io
    with pytest.raises(local.UploadRejected):
        local.store_upload(io.BytesIO(b"12345"), "a.mp4", ["NIKI-1"])
    assert not list((web_env / "media" / "incoming").glob("*"))


def test_failed_replan_retries_the_replan_so_the_note_is_kept(web, queued):
    _video(VideoStatus.failed)
    with get_session() as s:
        s.add(JobEvent(video_id=7, step="replan", status="failed", message="LLM timeout"))
    web.post("/videos/7/retry")
    with get_session() as s:
        assert s.get(Video, 7).status == VideoStatus.rejected
    assert queued == [(7, VideoStatus.rejected)]
