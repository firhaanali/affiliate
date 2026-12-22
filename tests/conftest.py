from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import db.session
from app import app
from config.settings import settings
from db.models import Base
from affiliate.web import auth

PASSWORD = "dummy-dashboard-pass"


@pytest.fixture()
def web_env(tmp_path, monkeypatch):
    eng = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    monkeypatch.setattr(db.session, "SessionLocal", sessionmaker(bind=eng, autoflush=False, expire_on_commit=False))
    monkeypatch.setattr(settings, "media_dir", str(tmp_path / "media"))
    monkeypatch.setattr(settings, "dashboard_password", PASSWORD)
    monkeypatch.setattr("affiliate.web.routes.time.sleep", lambda s: None)
    monkeypatch.setattr("affiliate.web.review.export_soon", lambda: None)
    return tmp_path


@pytest.fixture()
def web(web_env):
    c = TestClient(app, follow_redirects=False)
    c.cookies.set(auth.COOKIE, auth.new_session())
    return c
