from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import db.session
from app import app
from config.settings import settings
from db.models import Base, SourceType, Video, VideoStatus
from db.session import get_session
from affiliate.web import auth

PASSWORD = "dummy-dashboard-pass"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    eng = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    monkeypatch.setattr(db.session, "SessionLocal", sessionmaker(bind=eng, autoflush=False, expire_on_commit=False))
    monkeypatch.setattr(settings, "media_dir", str(tmp_path / "media"))
    monkeypatch.setattr(settings, "dashboard_password", PASSWORD)
    monkeypatch.setattr("affiliate.web.routes.time.sleep", lambda s: None)
    return tmp_path


@pytest.fixture()
def client(env):
    c = TestClient(app, follow_redirects=False)
    c.cookies.set(auth.COOKIE, auth.new_session())
    return c


def test_dashboard_is_off_without_password(env, monkeypatch):
    monkeypatch.setattr(settings, "dashboard_password", "")
    c = TestClient(app, follow_redirects=False)
    assert c.get("/").status_code == 404
    assert c.get("/login").status_code == 404
    assert c.post("/login", data={"password": ""}).status_code == 404


def test_pages_redirect_to_login_without_session(env):
    c = TestClient(app, follow_redirects=False)
    response = c.get("/")
    assert response.status_code == 303 and response.headers["location"] == "/login"


def test_login_sets_session_and_wrong_password_is_rejected(env):
    c = TestClient(app, follow_redirects=False)
    assert c.post("/login", data={"password": "wrong"}).status_code == 401
    response = c.post("/login", data={"password": PASSWORD})
    assert response.status_code == 303
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie
    assert c.get("/").status_code == 200


def test_forged_expired_or_old_password_session_is_rejected(env, monkeypatch):
    assert not auth.session_ok("9999999999.deadbeef")
    assert not auth.session_ok("1.whatever")
    assert not auth.session_ok("")
    session = auth.new_session()
    monkeypatch.setattr(settings, "dashboard_password", "rotated-password")
    assert not auth.session_ok(session)


def test_logout_clears_session(client):
    response = client.post("/logout")
    assert response.headers["location"] == "/login?m=logged_out"
    assert 'affiliate_session=""' in response.headers["set-cookie"]


def test_home_counts_videos_per_group(client):
    with get_session() as s:
        for i, status in enumerate([VideoStatus.awaiting_approval, VideoStatus.approved,
                                    VideoStatus.approved, VideoStatus.failed], start=1):
            s.add(Video(id=i, drive_file_id=f"d{i}", checksum=f"c{i}", source_type=SourceType.final,
                        sku="SKU-1", file_name=f"SKU-1-{i}.mp4", status=status))
    html = client.get("/").text
    assert "<strong>2</strong><span>Siap unggah</span>" in html
    assert "<strong>1</strong><span>Perlu review</span>" in html
    assert "SKU-1-4.mp4" in html


def test_home_empty_state_points_to_upload(client):
    assert 'href="/upload"' in client.get("/").text


def test_static_files_are_served(env):
    assert TestClient(app).get("/static/app.css").status_code == 200
