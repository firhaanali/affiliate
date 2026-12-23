from __future__ import annotations

import re

import pytest

from db.models import EditPlan, Platform, Product, Render, SourceType, Video, VideoStatus
from db.session import get_session
from affiliate.publish import packs as packs_mod


def _text(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


@pytest.fixture()
def ready(web, web_env, monkeypatch):
    monkeypatch.setattr(packs_mod, "send_video", lambda *a, **k: None)
    monkeypatch.setattr(packs_mod, "send_message", lambda *a, **k: None)
    monkeypatch.setattr(packs_mod, "send_photo", lambda *a, **k: None)
    monkeypatch.setattr(packs_mod.settings, "auto_publish", False)
    with get_session() as s:
        s.add(Product(sku="NIKI-1", name="Niki Dress", price=177000, product_url="https://s.example/niki"))
        s.add(Video(id=4, drive_file_id="local:y", checksum="y", source_type=SourceType.final, sku="NIKI-1",
                    file_name="niki.mp4", status=VideoStatus.approved))
        s.flush()
        s.add(EditPlan(video_id=4, version=1, llm_provider="t", llm_model="t", plan_json={"platforms": {
            "tiktok": {"caption": "Adem banget", "hashtags": ["#ootd"], "sound_hint": "santai"},
            "youtube": {"title": "Review Niki", "description": "Deskripsi", "hashtags": ["#shorts"]}}}))
        for platform in (Platform.tiktok, Platform.youtube):
            path = web_env / f"{platform.value}.mp4"
            path.write_bytes(b"mp4")
            (web_env / f"{platform.value}_cover.jpg").write_bytes(b"jpg")
            s.add(Render(video_id=4, platform=platform, plan_version=1, file_path=str(path), duration_s=20.0))


def test_pack_page_before_export_waits(web, ready):
    html = web.get("/videos/4/packs").text
    assert "Preparing" in html and "data-refresh" in html and "Download video" not in html


def test_pack_page_after_export(web, ready):
    packs_mod.export_packs()
    html = web.get("/videos/4/packs").text
    assert html.index("TikTok") < html.index("YouTube Shorts")
    assert "Adem banget" in html and "#affiliate" in html and "Review Niki" in html
    tiktok = html[html.index('id="tiktok"'):html.index('id="youtube"')]
    caption = tiktok[tiktok.index("<textarea"):tiktok.index("</textarea>")]
    assert "https://s.example/niki" not in caption
    assert "Products in the yellow cart" in tiktok and 'value="https://s.example/niki"' in tiktok
    youtube = html[html.index('id="youtube"'):]
    assert "https://s.example/niki" in youtube[youtube.index("<textarea"):youtube.index("</textarea>")]
    assert "Download video" in html and "Mark as uploaded" in html


def test_pack_files_download_with_readable_names(web, ready):
    packs_mod.export_packs()
    response = web.get("/videos/4/packs/tiktok/video")
    assert response.content == b"mp4"
    assert 'filename="4-NIKI-1-tiktok-v1.mp4"' in response.headers["content-disposition"]
    assert web.get("/videos/4/packs/tiktok/cover").content == b"jpg"
    assert web.get("/videos/4/packs/tiktok/../../etc").status_code == 404
    assert web.get("/videos/4/packs/tiktok/script").status_code == 404
    assert web.get("/videos/4/packs/shopee/video").status_code == 404
    assert web.get("/videos/4/packs/nope/video").status_code == 422


def test_mark_uploaded_and_finish(web, ready):
    packs_mod.export_packs()
    response = web.post("/videos/4/packs/tiktok/uploaded", data={"version": 1})
    assert response.headers["location"] == "/videos/4/packs?m=marked_uploaded"
    assert web.post("/videos/4/packs/tiktok/uploaded", data={"version": 1}).headers["location"].endswith("already_uploaded")
    html = web.get("/videos/4/packs").text
    assert html.count('s-completed">Uploaded') == 1
    with get_session() as s:
        assert packs_mod.waiting_for_upload(s) == {4}
    web.post("/videos/4/packs/youtube/uploaded", data={"version": 1})
    with get_session() as s:
        assert packs_mod.waiting_for_upload(s) == set()


def test_packs_need_an_approved_video(web, ready):
    with get_session() as s:
        s.get(Video, 4).status = VideoStatus.awaiting_approval
    assert web.get("/videos/4/packs").headers["location"] == "/videos/4?m=not_ready"
    assert web.get("/videos/99/packs").status_code == 404


def test_ready_group_follows_upload_marks(web, ready):
    packs_mod.export_packs()
    with get_session() as s:
        assert s.get(Video, 4).status == VideoStatus.completed
    home = web.get("/").text
    assert "1 Ready to upload" in _text(home)
    assert "0 Done" in _text(home)
    assert "#4 niki.mp4" in _text(web.get("/videos?group=ready").text)
    assert "#4 niki.mp4" not in _text(web.get("/videos?group=done").text)
    for platform in ("tiktok", "youtube"):
        web.post(f"/videos/4/packs/{platform}/uploaded", data={"version": 1})
    home = web.get("/").text
    assert "0 Ready to upload" in _text(home)
    assert "1 Done" in _text(home)
    assert "#4 niki.mp4" in _text(web.get("/videos?group=done").text)
