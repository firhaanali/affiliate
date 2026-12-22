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
