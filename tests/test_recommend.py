from __future__ import annotations

import datetime as dt

from db.models import Product, SourceType, Video, VideoStatus
from db.session import get_session
from affiliate.products.recommend import daily_picks

NOW = dt.datetime(2026, 12, 23, 1, 0, tzinfo=dt.timezone.utc)


def _product(sku, stock=20, sold=10, discount=None, listed_days=400):
    return Product(sku=sku, name=sku.title(), catalog_slug=sku.lower(), stock=stock, sold_90d=sold,
                   discount_pct=discount, listed_at=NOW - dt.timedelta(days=listed_days))


def _video(vid, sku, days_ago, extra=()):
    return Video(id=vid, drive_file_id=f"local:{vid}", checksum=str(vid), source_type=SourceType.final, sku=sku,
                 extra_skus=list(extra), file_name="v.mp4", status=VideoStatus.completed,
                 created_at=NOW - dt.timedelta(days=days_ago))


def test_picks_rank_demand_and_skip_low_stock_and_recent_videos(web_env):
    with get_session() as s:
        s.add_all([_product("BEST", sold=500), _product("MID", sold=40), _product("LOW", sold=5),
                   _product("EMPTY", stock=2, sold=900), _product("RECENT", sold=800),
                   _product("EXTRA", sold=700), Product(sku="MANUAL", name="Manual")])
        s.add_all([_video(1, "RECENT", 3), _video(2, "OTHER", 5, extra=["EXTRA"]), _video(3, "MID", 30)])
    with get_session() as s:
        picks = daily_picks(s, NOW)
    assert [p["product"].sku for p in picks] == ["BEST", "MID", "LOW"]
    assert picks[0]["reasons"] == ["Terjual 500 dalam 90 hari", "Stok 20", "Belum pernah dibuat video"]
    assert picks[1]["reasons"][-1].startswith("Video terakhir")


def test_discount_and_new_products_lift_the_score(web_env):
    with get_session() as s:
        s.add_all([_product("PLAIN", sold=20), _product("PROMO", sold=20, discount=60, listed_days=10)])
    with get_session() as s:
        picks = daily_picks(s, NOW, limit=5)
    assert picks[0]["product"].sku == "PROMO"
    assert "Diskon 60%" in picks[0]["reasons"] and "Produk baru" in picks[0]["reasons"]


def test_failed_videos_do_not_block_a_product_and_counts_use_separators(web_env):
    with get_session() as s:
        s.add(_product("LATANA", stock=1610, sold=1700))
        failed = _video(1, "LATANA", 2)
        failed.status = VideoStatus.failed
        s.add(failed)
    with get_session() as s:
        picks = daily_picks(s, NOW)
    assert picks[0]["product"].sku == "LATANA"
    assert picks[0]["reasons"][:2] == ["Terjual 1.700 dalam 90 hari", "Stok 1.610"]


def test_daily_picks_task_sends_one_message(web_env, monkeypatch):
    import affiliate.alerts
    from affiliate.celery_app import send_daily_picks

    sent = []
    monkeypatch.setattr(affiliate.alerts, "notify_approvers", sent.append)
    assert send_daily_picks() == 0 and sent == []
    with get_session() as s:
        s.add(_product("NIKI", sold=12))
    assert send_daily_picks() == 1
    assert sent[0].startswith("Saran video hari ini\n1. Niki (NIKI): Terjual 12 dalam 90 hari")


def test_daily_picks_are_scheduled_only_with_catalog_and_telegram(monkeypatch):
    from config.settings import settings
    from affiliate.celery_app import beat_schedule

    monkeypatch.setattr(settings, "catalog_api_url", "https://catalog.example.test")
    monkeypatch.setattr(settings, "telegram_bot_token", "")
    assert "daily-picks" not in beat_schedule(False) and "sync-catalog" in beat_schedule(False)
    monkeypatch.setattr(settings, "telegram_bot_token", "dummy-token")
    assert "daily-picks" in beat_schedule(False)
