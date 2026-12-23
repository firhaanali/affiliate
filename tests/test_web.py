from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from app import app
from config.settings import settings
from db.models import SourceType, Video, VideoStatus
from db.session import get_session
from affiliate.web import auth
from tests.conftest import PASSWORD


def _text(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def test_dashboard_is_off_without_password(web_env, monkeypatch):
    monkeypatch.setattr(settings, "dashboard_password", "")
    c = TestClient(app, follow_redirects=False)
    assert c.get("/").status_code == 404
    assert c.get("/login").status_code == 404
    assert c.post("/login", data={"password": ""}).status_code == 404


def test_pages_redirect_to_login_without_session(web_env):
    c = TestClient(app, follow_redirects=False)
    response = c.get("/")
    assert response.status_code == 303 and response.headers["location"] == "/login"


def test_login_sets_session_and_wrong_password_is_rejected(web_env):
    c = TestClient(app, follow_redirects=False)
    assert c.post("/login", data={"password": "wrong"}).status_code == 401
    response = c.post("/login", data={"password": PASSWORD})
    assert response.status_code == 303
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie
    assert c.get("/").status_code == 200


def test_forged_expired_or_old_password_session_is_rejected(web_env, monkeypatch):
    assert not auth.session_ok("9999999999.deadbeef")
    assert not auth.session_ok("1.whatever")
    assert not auth.session_ok("")
    session = auth.new_session()
    monkeypatch.setattr(settings, "dashboard_password", "rotated-password")
    assert not auth.session_ok(session)


def test_logout_clears_session(web):
    response = web.post("/logout")
    assert response.headers["location"] == "/login?m=logged_out"
    assert 'affiliate_session=""' in response.headers["set-cookie"]


def test_home_counts_videos_per_group(web):
    with get_session() as s:
        for i, status in enumerate([VideoStatus.awaiting_approval, VideoStatus.planned,
                                    VideoStatus.rendered, VideoStatus.failed], start=1):
            s.add(Video(id=i, drive_file_id=f"d{i}", checksum=f"c{i}", source_type=SourceType.final,
                        sku="SKU-1", file_name=f"SKU-1-{i}.mp4", status=status))
    html = web.get("/").text
    assert "2 Sedang diproses" in _text(html)
    assert "1 Perlu review" in _text(html)
    assert "SKU-1-4.mp4" in html


def test_home_empty_state_points_to_upload(web):
    assert 'href="/upload"' in web.get("/").text


def test_static_files_are_served(web_env):
    assert TestClient(app).get("/static/app.css").status_code == 200


@pytest.mark.parametrize("path", ["/videos", "/videos/1", "/upload", "/products", "/products/export.csv",
                                  "/renders/1/video", "/renders/1/cover", "/videos/1/review",
                                  "/videos/1/packs", "/videos/1/packs/tiktok/video", "/videos/1/cover"])
def test_every_page_and_file_needs_login(web_env, path):
    response = TestClient(app, follow_redirects=False).get(path)
    assert response.status_code == 303 and response.headers["location"] == "/login"


@pytest.mark.parametrize("path", ["/upload", "/products/new", "/videos/1/retry", "/videos/1/review",
                                  "/videos/1/packs/tiktok/uploaded", "/products/X/delete",
                                  "/products/sync"])
def test_every_action_needs_login(web_env, path):
    response = TestClient(app, follow_redirects=False).post(path)
    assert response.status_code == 303 and response.headers["location"] == "/login"


def test_user_text_is_escaped(web):
    web.post("/products/new", data={"sku": "X-1", "name": "<script>alert(1)</script>", "price": ""})
    html = web.get("/products").text
    assert "<script>alert(1)</script>" not in html and "&lt;script&gt;" in html


def test_security_headers_and_no_public_api_docs(web_env):
    client = TestClient(app)
    response = client.get("/login")
    assert response.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert client.get("/docs").status_code == 404 and client.get("/openapi.json").status_code == 404


def test_rotating_the_session_secret_logs_everyone_out(web, monkeypatch):
    assert web.get("/").status_code == 200
    monkeypatch.setattr(settings, "session_secret", "rotated")
    assert web.get("/").headers["location"] == "/login"


def test_history_and_renders_use_readable_labels():
    from affiliate.web.common import event_message, event_status, event_step

    assert event_step("youtube_pack") == "Paket YouTube Shorts" and event_step("custom") == "custom"
    assert event_status("succeeded") == "berhasil" and event_status("awaiting_approval") == "perlu review"
    assert event_message("instagram v2 by web") == "Instagram Reels v2 oleh web"
    assert event_message("by telegram:42") == "oleh telegram:42"
    assert event_message("render took 40s") == "render took 40s" and event_message(None) == ""
