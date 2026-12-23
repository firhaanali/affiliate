from __future__ import annotations

import datetime as dt

import httpx
import pytest

from config.settings import settings
from db.models import JobEvent, Product, ProductSale, SourceType, Video, VideoStatus
from db.session import get_session
from affiliate.products import sales

BASE = "https://sales.example.test"
TODAY = dt.date(2026, 12, 23)


@pytest.fixture()
def api(web_env, monkeypatch):
    state = {"calls": [], "harian": {}}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/auth/login":
            return httpx.Response(200, json={"access_token": "dummy-token", "expires_in": 3600})
        assert request.headers["authorization"] == "Bearer dummy-token"
        slugs = request.url.params.get_list("slug")
        state["calls"].append((slugs, request.url.params["dari"], request.url.params["sampai"]))
        return httpx.Response(200, json={"produk": [
            {"slug": s, "harian": [{"tanggal": d, "unit": n} for d, n in state["harian"].get(s, {}).items()]}
            for s in slugs]})

    real = httpx.Client
    monkeypatch.setattr(sales.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(settings, "catalog_api_url", BASE)
    monkeypatch.setattr(settings, "sales_api_user", "viewer")
    monkeypatch.setattr(settings, "sales_api_password", "dummy-pass")
    monkeypatch.setattr(sales, "today", lambda: TODAY)
    return state


def _video(vid, sku, extra=()):
    return Video(id=vid, drive_file_id=f"local:{vid}", checksum=str(vid), source_type=SourceType.final, sku=sku,
                 extra_skus=list(extra), file_name="v.mp4", status=VideoStatus.completed)


def _uploaded(vid, day, hour=3):
    return JobEvent(video_id=vid, step="uploaded", status="done", message="tiktok v1 by web",
                    created_at=dt.datetime.combine(day, dt.time(hour), dt.timezone.utc))


def test_disabled_without_credentials(web_env, monkeypatch):
    monkeypatch.setattr(settings, "catalog_api_url", BASE)
    monkeypatch.setattr(settings, "sales_api_user", "")
    assert not sales.enabled()
    with pytest.raises(RuntimeError):
        sales.sync_sales()


def test_sync_replaces_the_window_and_keeps_older_days(api):
    with get_session() as s:
        s.add_all([Product(sku="REFI", name="Refi", catalog_slug="refi"), Product(sku="LUNA", name="Luna", catalog_slug="luna"),
                   Product(sku="MANUAL", name="Manual")])
        s.flush()
        s.add_all([ProductSale(sku="REFI", day=dt.date(2026, 12, 20), units=9),
                   ProductSale(sku="REFI", day=dt.date(2026, 1, 1), units=4)])
    api["harian"] = {"refi": {"2026-12-20": 2, "2026-12-22": 3}}
    assert sales.sync_sales() == 2
    assert sales.sync_sales() == 2
    assert api["calls"][0] == (["luna", "refi"], "2026-09-25", "2026-12-23")
    with get_session() as s:
        rows = {(r.sku, r.day): r.units for r in s.query(ProductSale)}
    assert rows == {("REFI", dt.date(2026, 12, 20)): 2, ("REFI", dt.date(2026, 12, 22)): 3,
                    ("REFI", dt.date(2026, 1, 1)): 4}


def test_slugs_are_sent_in_chunks(api, monkeypatch):
    monkeypatch.setattr(sales, "CHUNK", 2)
    with get_session() as s:
        s.add_all([Product(sku=f"P{i}", name=f"P{i}", catalog_slug=f"p{i}") for i in range(5)])
    sales.sync_sales()
    assert [len(c[0]) for c in api["calls"]] == [2, 2, 1]


def test_impact_compares_equal_windows_around_the_first_upload(web_env):
    with get_session() as s:
        s.add_all([Product(sku="REFI", name="Refi", catalog_slug="refi"), Product(sku="X", name="Manual")])
        s.add(_video(1, "REFI", extra=["X"]))
        s.flush()
        s.add_all([_uploaded(1, dt.date(2026, 12, 10)), _uploaded(1, dt.date(2026, 12, 12))])
        s.add_all([ProductSale(sku="REFI", day=dt.date(2026, 12, d), units=n)
                   for d, n in ((2, 50), (3, 1), (9, 2), (10, 4), (16, 5), (17, 50))])
    with get_session() as s:
        video = s.get(Video, 1)
        full = sales.video_impact(s, video, now=dt.date(2026, 12, 23))
        early = sales.video_impact(s, video, now=dt.date(2026, 12, 12))
        same_day = sales.video_impact(s, video, now=dt.date(2026, 12, 10))
    assert full == {"uploaded_on": dt.date(2026, 12, 10), "days": 7,
                    "products": [{"sku": "REFI", "name": "Refi", "before": 3, "after": 9}]}
    assert early["days"] == 2 and early["products"][0]["before"] == 2 and early["products"][0]["after"] == 4
    assert same_day["days"] == 0 and same_day["products"][0]["after"] == 0


def test_upload_day_uses_local_time(web_env):
    with get_session() as s:
        s.add(_video(1, "REFI"))
        s.flush()
        s.add(_uploaded(1, dt.date(2026, 12, 9), hour=20))
    with get_session() as s:
        assert sales.upload_days(s, [1]) == {1: dt.date(2026, 12, 10)}
        assert sales.upload_days(s, []) == {}


def test_no_impact_before_upload_or_for_manual_products(web_env):
    with get_session() as s:
        s.add_all([Product(sku="X", name="Manual"), _video(1, "X"), _video(2, "X")])
        s.flush()
        s.add(_uploaded(2, dt.date(2026, 12, 1)))
    with get_session() as s:
        assert sales.video_impact(s, s.get(Video, 1)) is None
        assert sales.video_impact(s, s.get(Video, 2)) is None


def test_chart_covers_30_full_days_and_marks_uploads(web_env):
    with get_session() as s:
        s.add_all([Product(sku="REFI", name="Refi", catalog_slug="refi"), _video(1, "REFI")])
        s.flush()
        s.add(_uploaded(1, dt.date(2026, 12, 10)))
        s.add_all([ProductSale(sku="REFI", day=dt.date(2026, 12, 10), units=4),
                   ProductSale(sku="REFI", day=dt.date(2026, 12, 23), units=7),
                   ProductSale(sku="REFI", day=dt.date(2026, 11, 22), units=1),
                   ProductSale(sku="REFI", day=dt.date(2026, 11, 23), units=2)])
    with get_session() as s:
        chart = sales.sales_chart(s, "REFI", [1], now=TODAY)
    assert len(chart["bars"]) == 30 and chart["bars"][0]["day"] == dt.date(2026, 11, 23)
    assert chart["bars"][-1]["day"] == dt.date(2026, 12, 22)
    assert chart["total"] == 6 and chart["peak"] == 4
    assert [b["day"] for b in chart["bars"] if b["upload"]] == [dt.date(2026, 12, 10)]


def test_pages_show_impact_and_chart_when_sales_are_on(web, api):
    with get_session() as s:
        s.add_all([Product(sku="REFI", name="Refi One Set", catalog_slug="refi"), _video(1, "REFI")])
        s.flush()
        s.add(_uploaded(1, dt.date(2026, 12, 10)))
        s.add_all([ProductSale(sku="REFI", day=dt.date(2026, 12, 9), units=1),
                   ProductSale(sku="REFI", day=dt.date(2026, 12, 11), units=3)])
    video = web.get("/videos/1").text
    assert "Sales after upload" in video and "7 days after" in video and "+2" in video
    product = web.get("/products/REFI").text
    assert "Sold in the last 30 days" in product and 'class="upload"' in product and 'class="mark"' in product


def test_sync_button_reports_sales_failures(web, api, monkeypatch):
    monkeypatch.setattr("affiliate.web.products.dbusana.sync_catalog", lambda: {})
    monkeypatch.setattr(sales, "sync_sales", lambda: (_ for _ in ()).throw(httpx.ConnectError("down")))
    assert web.post("/products/sync").headers["location"].endswith("m=sales_failed")
