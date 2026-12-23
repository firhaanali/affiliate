from __future__ import annotations

import pytest

from db.models import Approval, EditPlan, Platform, Render, SourceType, Video, VideoStatus
from db.session import get_session
from affiliate.approval import decide as decide_mod


@pytest.fixture()
def pending(web, web_env, monkeypatch):
    dispatched = []
    monkeypatch.setattr(decide_mod, "dispatch_next", lambda vid, st: dispatched.append((vid, st)))
    files = {}
    with get_session() as s:
        s.add(Video(id=3, drive_file_id="local:x", checksum="x", source_type=SourceType.final, sku="NIKI-1",
                    file_name="niki.mp4", status=VideoStatus.awaiting_approval))
        s.flush()
        s.add(EditPlan(video_id=3, version=2, llm_provider="t", llm_model="t", plan_json={
            "platforms": {"tiktok": {"caption": "Adem dipakai seharian\nCocok buat kerja", "hashtags": ["#ootd"], "sound_hint": "santai"},
                          "youtube": {"title": "Review Niki", "description": "Deskripsi", "hashtags": ["#shorts"]}},
            "overlays": [{"type": "hook", "text": "Dress 177 ribu?", "start": 0, "end": 2}]}))
        for i, platform in enumerate([Platform.youtube, Platform.tiktok], start=1):
            path = web_env / f"{platform.value}.mp4"
            path.write_bytes(b"mp4-" + platform.value.encode())
            files[platform.value] = path
            s.add(Render(id=i, video_id=3, platform=platform, plan_version=2, file_path=str(path), duration_s=21.5))
    (web_env / "tiktok_cover.jpg").write_bytes(b"jpg")
    return dispatched


def test_review_page_shows_each_platform_in_order(web, pending):
    html = web.get("/videos/3/review").text
    assert html.index("TikTok") < html.index("YouTube Shorts")
    assert "Adem dipakai seharian" in html and "Review Niki" in html and "Dress 177 ribu?" in html
    assert 'src="/renders/2/video"' in html and 'poster="/renders/2/cover"' in html
    assert 'poster="/renders/1/cover"' not in html


def test_caption_hook_stands_out_and_edited_videos_have_no_screen_hook(web, pending):
    html = web.get("/videos/3/review").text
    assert '<strong class="caption-hook">Adem dipakai seharian</strong>' in html and "Cocok buat kerja" in html
    with get_session() as s:
        s.get(Video, 3).pre_edited = True
    assert "Hook di layar" not in web.get("/videos/3/review").text


def test_render_files_are_served(web, pending):
    assert web.get("/renders/2/video").content == b"mp4-tiktok"
    assert web.get("/renders/2/video", headers={"Range": "bytes=0-2"}).content == b"mp4"
    assert web.get("/renders/2/cover").content == b"jpg"
    assert web.get("/renders/1/cover").status_code == 404
    assert web.get("/renders/99/video").status_code == 404


def test_video_cover_uses_the_latest_plan_and_shows_on_home(web, pending, web_env):
    assert web.get("/videos/3/cover").content == b"jpg"
    assert 'src="/videos/3/cover"' in web.get("/").text
    with get_session() as s:
        s.add(EditPlan(video_id=3, version=3, llm_provider="t", llm_model="t", plan_json={}))
    assert web.get("/videos/3/cover").status_code == 404
    assert web.get("/videos/99/cover").status_code == 404


def test_approve_goes_to_packs(web, pending):
    response = web.post("/videos/3/review", data={"plan_version": 2, "action": "approve"})
    assert response.headers["location"] == "/videos/3/packs?m=approved"
    with get_session() as s:
        assert s.get(Video, 3).status == VideoStatus.approved
        assert {a.decided_by for a in s.query(Approval)} == {"web"}
    assert pending == [(3, VideoStatus.approved)]


def test_reject_with_note(web, pending):
    response = web.post("/videos/3/review", data={"plan_version": 2, "action": "reject", "note": " Hook lemah "})
    assert response.headers["location"] == "/videos/3?m=rejected"
    with get_session() as s:
        assert s.get(Video, 3).status == VideoStatus.rejected
        assert {a.note for a in s.query(Approval)} == {"Hook lemah"}


def test_stale_version_and_second_decision(web, pending):
    assert web.post("/videos/3/review", data={"plan_version": 1, "action": "approve"}).headers["location"] == "/videos/3?m=stale"
    web.post("/videos/3/review", data={"plan_version": 2, "action": "approve"})
    assert web.post("/videos/3/review", data={"plan_version": 2, "action": "reject"}).headers["location"] == "/videos/3?m=already_decided"
    assert web.get("/videos/3/review").headers["location"] == "/videos/3?m=not_awaiting"


def test_unknown_action_rejected(web, pending):
    assert web.post("/videos/3/review", data={"plan_version": 2, "action": "delete"}).status_code == 422
