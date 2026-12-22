from __future__ import annotations

import httpx
import pytest

from config.settings import settings
from db.models import Product
from db.session import get_session
from affiliate.products import dbusana

BASE = "https://catalog.example.test"


def _item(slug, nama, stok=10, terjual=5, tautan=None, harga_pasar=None, gambar=("/catalog/image/1",)):
    return {"slug": slug, "nama": nama, "harga_min": 175000.0, "stok_total": stok, "terjual": terjual,
            "harga_pasar": harga_pasar or {"tiktok": {"kini": 91900.0, "normal": 175000.0},
                                           "shopee": {"kini": 110000.0, "normal": 175000.0}},
            "tautan": tautan or {"shopee": "https://shopee.co.id/product/1/2",
                                 "tiktok": "https://shop-id.tokopedia.com/pdp/3"},
            "dibuat_at": "2026-12-01T00:00:00+00:00", "gambar": list(gambar)}


@pytest.fixture()
def catalog(web_env, monkeypatch):
    state = {"items": [], "skus": {}}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/catalog/products":
            return httpx.Response(200, json={"total": len(state["items"]), "items": state["items"]})
        slug = request.url.path.rsplit("/", 1)[-1]
        return httpx.Response(200, json={"kombinasi": [{"sku": s} for s in state["skus"].get(slug, [])]})

    real = httpx.Client
    monkeypatch.setattr(dbusana.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(settings, "catalog_api_url", BASE)
    return state


def test_short_name_drops_brand_quotes_and_tags():
    assert dbusana.short_name('D\'BUSANA "Cellie" Pants Linen Angel Celana Panjang Wanita') == "Cellie Pants Linen Angel"
    assert dbusana.short_name("D’BUSANA Cheryl | Dress Panjang Wanita Polos | Bahan Katun") == "Cheryl Dress Panjang"
    assert dbusana.short_name("[CUCI GUDANG] D'BUSANA Yumma One Set Wanita Polos") == "Yumma One Set Wanita"


def test_base_sku_uses_the_shared_variant_prefix():
    assert dbusana.base_sku(["Cellie-Khaki", "Cellie-Off White"]) == "CELLIE"
    assert dbusana.base_sku(["EMA MERAH", "EMA IVORY"]) == "EMA"
    assert dbusana.base_sku([]) is None
    assert dbusana.fallback_sku("LUNA x JOOL Premium") == "LUNA-X-JOOL"


def test_sync_creates_then_updates_without_a_price_on_video(catalog):
    catalog["items"] = [_item("cellie", 'D\'BUSANA "Cellie" Pants Linen Angel')]
    catalog["skus"] = {"cellie": ["Cellie-Khaki", "Cellie-Black"]}
    assert dbusana.sync_catalog() == {"created": 1, "updated": 0, "unlisted": 0}
    with get_session() as s:
        p = s.get(Product, "CELLIE")
        assert p.name == "Cellie Pants Linen Angel" and p.price is None
        assert int(p.price_now) == 91900 and p.discount_pct == 47 and p.stock == 10 and p.sold_90d == 5
        assert p.links["tiktok"].startswith("https://shop-id") and p.product_url.startswith("https://shopee")
        assert p.image_url == f"{BASE}/catalog/image/1"
    catalog["items"] = [_item("cellie", 'D\'BUSANA "Cellie" Pants Linen Angel', stok=3)]
    assert dbusana.sync_catalog() == {"created": 0, "updated": 1, "unlisted": 0}
    with get_session() as s:
        assert s.get(Product, "CELLIE").stock == 3


def test_sync_avoids_sku_collisions_and_marks_unlisted(catalog):
    catalog["items"] = [_item("luna-kemeja", "D'BUSANA Luna | Kemeja Wanita"),
                        _item("luna-jool", "D'BUSANA LUNA x JOOL Premium Blouse")]
    catalog["skus"] = {"luna-kemeja": ["Luna-Hitam"], "luna-jool": ["Luna-Putih"]}
    dbusana.sync_catalog()
    with get_session() as s:
        assert {p.sku for p in s.query(Product)} == {"LUNA", "LUNA-X-JOOL"}
    catalog["items"] = catalog["items"][:1]
    assert dbusana.sync_catalog()["unlisted"] == 1
    with get_session() as s:
        assert s.get(Product, "LUNA-X-JOOL").stock == 0


def test_sync_adopts_a_manual_product_with_the_same_sku(catalog):
    with get_session() as s:
        s.add(Product(sku="NIKI", name="Niki manual", price=100000))
    catalog["items"] = [_item("niki", "D'BUSANA Niki | Dress Polos Wanita")]
    catalog["skus"] = {"niki": ["Niki-Hitam"]}
    dbusana.sync_catalog()
    with get_session() as s:
        p = s.get(Product, "NIKI")
        assert p.catalog_slug == "niki" and p.name == "Niki Dress Polos" and p.price is None


def test_sync_requires_a_url(web_env, monkeypatch):
    monkeypatch.setattr(settings, "catalog_api_url", "")
    with pytest.raises(RuntimeError):
        dbusana.sync_catalog()
