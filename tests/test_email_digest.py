from __future__ import annotations

import datetime as dt
import ssl

import pytest

from config.settings import settings
from db.models import EditPlan, JobEvent, Product, ProductSale, SourceType, Video, VideoStatus
from db.session import get_session
from affiliate import alerts, mailer, report
from affiliate.celery_app import beat_schedule
from affiliate.planner.prompt import build_user_prompt
from affiliate.products import recommend, sales
from affiliate.specs import load_brand, load_platforms
from db.models import Platform

NOW = dt.datetime(2026, 12, 23, 0, 30, tzinfo=dt.timezone.utc)
TODAY = dt.date(2026, 12, 23)


class FakeSMTP:
    sent: list = []

    def __init__(self, host, port, timeout, context=None):
        self.host, self.port, self.calls = host, port, []
        self.context = context

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context=None):
        self.calls.append("starttls")
        self.context = context

    def login(self, user, password):
        self.calls.append(("login", user))

    def send_message(self, message):
        FakeSMTP.sent.append((self, message))


@pytest.fixture()
def smtp(monkeypatch):
    FakeSMTP.sent = []
    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", FakeSMTP)
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.test")
    monkeypatch.setattr(settings, "smtp_user", "me@example.test")
    monkeypatch.setattr(settings, "smtp_password", "dummy-pass")
    monkeypatch.setattr(settings, "email_to", "me@example.test, partner@example.test")
    monkeypatch.setattr(settings, "dashboard_url", "https://dash.example.test/")
    return FakeSMTP


def _video(vid, status, sku="REFI"):
    return Video(id=vid, drive_file_id=f"local:{vid}", checksum=str(vid), source_type=SourceType.final, sku=sku,
                 file_name=f"{vid}.mp4", status=status)


def _uploaded(vid, day):
    return JobEvent(video_id=vid, step="uploaded", status="done", message="tiktok v1 by web",
                    created_at=dt.datetime.combine(day, dt.time(3), dt.timezone.utc))


def test_email_uses_starttls_and_sends_to_every_recipient(smtp):
    assert mailer.enabled()
    mailer.send_email("Subject", "Body")
    client, message = smtp.sent[0]
    assert client.port == 587 and client.calls == ["starttls", ("login", "me@example.test")]
    assert client.context.verify_mode == ssl.CERT_REQUIRED and client.context.check_hostname
    assert message["To"] == "me@example.test, partner@example.test" and message["From"] == "me@example.test"


def test_port_465_uses_ssl_without_starttls(smtp, monkeypatch):
    monkeypatch.setattr(settings, "smtp_port", 465)
    mailer.send_email("Subject", "Body")
    client = smtp.sent[0][0]
    assert "starttls" not in client.calls and client.context.verify_mode == ssl.CERT_REQUIRED


def test_email_is_off_without_host_or_recipients(monkeypatch):
    monkeypatch.setattr(settings, "smtp_host", "")
    monkeypatch.setattr(settings, "email_to", "me@example.test")
    assert not mailer.enabled()


def test_notify_emails_and_redacts_secrets(smtp, monkeypatch):
    monkeypatch.setattr(settings, "token_encryption_key", "dummy-secret-key")
    monkeypatch.setattr(alerts, "approver_ids", lambda: set())
    alerts.notify("Subject", "failed with dummy-secret-key")
    assert "dummy-secret-key" not in smtp.sent[0][1].get_content()


def test_daily_digest_lists_work_with_links(web_env, smtp):
    with get_session() as s:
        s.add_all([Product(sku="REFI", name="Refi", catalog_slug="refi", stock=20, sold_90d=10),
                   _video(1, VideoStatus.awaiting_approval), _video(2, VideoStatus.failed)])
    assert report.send_daily_digest(NOW)
    message = smtp.sent[0][1]
    body = message.get_content()
    assert message["Subject"] == "Affiliate today: 1 needs review, 1 failed"
    assert "- #1 1.mp4 (REFI) https://dash.example.test/videos/1/review" in body
    assert "https://dash.example.test/videos/2" in body
    assert "Videos to make today" not in body


def test_daily_digest_is_skipped_when_there_is_nothing(web_env, smtp):
    assert not report.send_daily_digest(NOW) and smtp.sent == []


def test_digest_is_scheduled_only_with_email(monkeypatch):
    monkeypatch.setattr(settings, "catalog_api_url", "https://catalog.example.test")
    monkeypatch.setattr(settings, "smtp_host", "")
    assert "daily-digest" not in beat_schedule(False)
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.test")
    monkeypatch.setattr(settings, "email_to", "me@example.test")
    assert "daily-digest" in beat_schedule(False)


def _sales(sku, per_day):
    return [ProductSale(sku=sku, day=d, units=n) for d, n in per_day.items()]


def test_weekly_report_ranks_videos_whose_window_just_closed(web_env, monkeypatch):
    monkeypatch.setattr(sales, "enabled", lambda: True)
    with get_session() as s:
        s.add_all([Product(sku="REFI", name="Refi", catalog_slug="refi"), Product(sku="LUNA", name="Luna", catalog_slug="luna"),
                   _video(1, VideoStatus.completed), _video(2, VideoStatus.completed, sku="LUNA"),
                   _video(3, VideoStatus.completed)])
        s.flush()
        s.add_all([_uploaded(1, dt.date(2026, 12, 12)), _uploaded(2, dt.date(2026, 12, 14)),
                   _uploaded(3, dt.date(2026, 12, 20))])
        s.add_all(_sales("REFI", {dt.date(2026, 12, 11): 1, dt.date(2026, 12, 13): 6}))
        s.add_all(_sales("LUNA", {dt.date(2026, 12, 10): 2}))
    with get_session() as s:
        lines = report.impact_lines(s, NOW)
    assert lines[1] == "Sales after upload, 7 days before vs 7 days after"
    assert lines[2].startswith("#1 1.mp4: Refi 1 → 6 (+5)") and lines[3].startswith("#2 2.mp4: Luna 2 → 0 (-2)")
    assert len(lines) == 4


def test_rising_products_get_a_reason_and_a_boost(web_env):
    with get_session() as s:
        s.add_all([Product(sku="HOT", name="Hot", catalog_slug="hot", stock=20, sold_90d=10),
                   Product(sku="FLAT", name="Flat", catalog_slug="flat", stock=20, sold_90d=10)])
        s.flush()
        s.add_all(_sales("HOT", {dt.date(2026, 12, 10): 1, dt.date(2026, 12, 20): 4, dt.date(2026, 12, 23): 50}))
        s.add_all(_sales("FLAT", {dt.date(2026, 12, 10): 4, dt.date(2026, 12, 20): 4}))
    with get_session() as s:
        assert recommend.weekly_units(s, NOW) == {"HOT": (1, 4), "FLAT": (4, 4)}
        picks = recommend.daily_picks(s, NOW)
    assert picks[0]["product"].sku == "HOT"
    assert picks[0]["reasons"][0] == "Selling faster: 4 this week vs 1 the week before"
    assert not any(r.startswith("Selling faster") for r in picks[1]["reasons"])


def test_hooks_of_videos_that_lifted_sales_feed_the_prompt(web_env):
    with get_session() as s:
        s.add_all([Product(sku="REFI", name="Refi", catalog_slug="refi"),
                   _video(1, VideoStatus.completed), _video(2, VideoStatus.completed), _video(3, VideoStatus.completed)])
        s.flush()
        s.add_all([_uploaded(1, dt.date(2026, 11, 1)), _uploaded(2, dt.date(2026, 12, 1)), _uploaded(3, dt.date(2026, 12, 20))])
        s.add_all(_sales("REFI", {dt.date(2026, 11, 2): 5, dt.date(2026, 12, 2): 1}))
        for vid, hook in ((1, "Ruffle-nya jatuh cantik dari samping"), (3, "Terlalu baru")):
            s.add(EditPlan(video_id=vid, version=1, llm_provider="x", llm_model="x",
                           plan_json={"platforms": {"tiktok": {"caption": f"{hook}\nIsi caption."}}}))
    with get_session() as s:
        hooks = sales.winning_hooks(s, now=TODAY)
        assert sales.winning_hooks(s, exclude_video_id=1, now=TODAY) == []
    assert hooks == ["Ruffle-nya jatuh cantik dari samping"]
    prompt = build_user_prompt(transcript="", duration_s=10, product_name="Refi", platforms=[Platform.tiktok],
                               specs=load_platforms(), brand=load_brand(), winning_hooks=hooks)
    assert "penjualannya naik setelah diunggah" in prompt and "- Ruffle-nya jatuh cantik dari samping" in prompt
