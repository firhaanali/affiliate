from __future__ import annotations

import re

from db.models import Product, SourceType, Video, VideoStatus
from db.session import get_session


def _form(**kw):
    return {"sku": "niki-1", "name": "Niki Dress", "price": "Rp177.000", "product_url": "https://s.example/p", **kw}


def test_create_list_and_edit_product(web):
    response = web.post("/products/new", data=_form())
    assert response.headers["location"] == "/products?m=product_saved"
    with get_session() as s:
        product = s.get(Product, "NIKI-1")
        assert (product.name, int(product.price), product.product_url) == ("Niki Dress", 177000, "https://s.example/p")
    html = web.get("/products").text
    assert "Niki Dress" in html and "Rp177.000" in html

    web.post("/products/NIKI-1", data={"name": "Niki Dress Baru", "price": "", "product_url": ""})
    with get_session() as s:
        product = s.get(Product, "NIKI-1")
        assert (product.name, product.price, product.product_url) == ("Niki Dress Baru", None, None)


def test_invalid_product_shows_errors_and_keeps_input(web):
    response = web.post("/products/new", data=_form(sku="bad sku!", price="murah", product_url="javascript:alert(1)"))
    assert response.status_code == 422
    assert "SKU may only use letters" in response.text and "Price must be a rupiah amount" in response.text
    assert "The link must start with" in response.text and 'value="murah"' in response.text
    with get_session() as s:
        assert s.query(Product).count() == 0


def test_duplicate_sku_is_rejected(web):
    web.post("/products/new", data=_form())
    response = web.post("/products/new", data=_form(name="Lain"))
    assert response.status_code == 422 and "This SKU already exists" in response.text


def test_product_used_by_a_video_cannot_be_deleted(web):
    web.post("/products/new", data=_form())
    web.post("/products/new", data=_form(sku="SOCK-1", name="Kaos Kaki"))
    with get_session() as s:
        s.add(Video(id=1, drive_file_id="d", checksum="c", source_type=SourceType.final, sku="SOCK-9",
                    extra_skus=["NIKI-1"], file_name="x.mp4", status=VideoStatus.completed))
    assert web.post("/products/NIKI-1/delete").headers["location"] == "/products?m=product_in_use"
    assert web.post("/products/SOCK-1/delete").headers["location"] == "/products?m=product_deleted"
    with get_session() as s:
        assert s.get(Product, "NIKI-1") is not None and s.get(Product, "SOCK-1") is None


def test_import_and_export_csv(web):
    csv_in = "sku,name,price,product_url\nNIKI-1,Niki Dress,177000,https://s.example/p\nSOCK-1,Kaos Kaki,,\n"
    response = web.post("/products/import", files={"file": ("p.csv", csv_in, "text/csv")})
    assert response.headers["location"] == "/products?m=products_imported"
    out = web.get("/products/export.csv")
    assert out.headers["content-type"].startswith("text/csv")
    assert out.text.splitlines() == [
        "sku,name,price,product_url", "NIKI-1,Niki Dress,177000,https://s.example/p", "SOCK-1,Kaos Kaki,,"]


def test_bad_csv_is_reported_and_nothing_changes(web):
    bad = "sku,name,price,product_url\nNIKI-1,Niki Dress,177000,ftp://nope\n"
    response = web.post("/products/import", files={"file": ("p.csv", bad, "text/csv")})
    assert response.status_code == 422 and "CSV not imported" in response.text
    with get_session() as s:
        assert s.query(Product).count() == 0


def test_unknown_product_is_404(web):
    assert web.get("/products/NOPE").status_code == 404
    assert web.post("/products/NOPE/delete").status_code == 404


def test_sku_with_dot_or_slash_is_rejected_not_truncated(web):
    for sku in ("SHOE.01", "A/B-1"):
        response = web.post("/products/new", data=_form(sku=sku))
        assert response.status_code == 422 and "SKU may only use letters" in response.text
    with get_session() as s:
        assert s.query(Product).count() == 0


def _synced():
    with get_session() as s:
        s.add(Product(sku="CELLIE", name="Cellie Pants Linen", full_name="D'BUSANA Cellie Pants Linen Angel",
                      catalog_slug="cellie", price_now=91900, discount_pct=47, stock=36, sold_90d=12,
                      links={"tiktok": "https://shop-id.tokopedia.com/pdp/1"}))


def test_synced_products_are_read_only(web):
    _synced()
    html = web.get("/products").text
    assert "Cellie Pants Linen" in html and "Rp91.900" in html and "Hapus" not in html
    detail = web.get("/products/CELLIE").text
    assert "D&#39;BUSANA Cellie Pants Linen Angel" in detail and "/upload?sku=CELLIE" in detail
    assert web.post("/products/CELLIE", data={"name": "x"}).headers["location"] == "/products/CELLIE?m=synced_readonly"
    assert web.post("/products/CELLIE/delete").headers["location"] == "/products?m=synced_readonly"
    with get_session() as s:
        assert s.get(Product, "CELLIE").name == "Cellie Pants Linen"


def test_sync_button_reports_off_ok_and_failure(web, monkeypatch):
    from affiliate.web import products as web_products

    monkeypatch.setattr(web_products.dbusana, "enabled", lambda: False)
    assert web.post("/products/sync").headers["location"] == "/products?m=catalog_off"
    monkeypatch.setattr(web_products.dbusana, "enabled", lambda: True)
    monkeypatch.setattr(web_products.dbusana, "sync_catalog", lambda: {"created": 1})
    assert web.post("/products/sync").headers["location"] == "/products?m=catalog_synced"

    def boom():
        raise RuntimeError("down")

    monkeypatch.setattr(web_products.dbusana, "sync_catalog", boom)
    assert web.post("/products/sync").headers["location"] == "/products?m=catalog_failed"


def test_home_recommends_products_and_upload_preselects(web):
    _synced()
    html = web.get("/").text
    assert "Videos to make today" in html and "/upload?sku=CELLIE" in html and "12 sold in 90 days" in html
    assert '<option value="CELLIE" selected' in web.get("/upload?sku=CELLIE").text


def test_upload_lists_suggestions_first_and_sold_out_products_last(web):
    _synced()
    with get_session() as s:
        s.add(Product(sku="AORA", name="AORA Oneset", catalog_slug="aora", stock=0))
        s.add(Product(sku="BELLA", name="bella dress", price=None))
    html = web.get("/upload").text
    assert "Today's picks" in html and 'data-pick="CELLIE"' in html
    names = re.findall(r'class="product-option" data-name="([^"]+)"', html)
    assert re.findall(r'role="option" aria-selected="false" data-value="([^"]+)"', html) == ["BELLA", "CELLIE", "AORA"]
    assert names == ["bella dress bella", "cellie pants linen cellie", "aora oneset aora"]
    assert "AORA Oneset · AORA (sold out)" in html and 'data-max="4"' in html


def test_product_page_lists_its_videos_and_why_it_is_suggested(web):
    _synced()
    with get_session() as s:
        s.add(Video(id=1, drive_file_id="d1", checksum="c1", source_type=SourceType.final, sku="NIKI",
                    extra_skus=["CELLIE"], file_name="niki-cellie.mp4", status=VideoStatus.completed))
        s.add(Video(id=2, drive_file_id="d2", checksum="c2", source_type=SourceType.final, sku="OTHER",
                    file_name="other.mp4", status=VideoStatus.completed))
    html = web.get("/products/CELLIE").text
    assert "#1 niki-cellie.mp4" in html and "other.mp4" not in html
    assert "Suggested today" not in html


def test_unvideoed_product_page_shows_suggestion_reasons(web):
    _synced()
    html = web.get("/products/CELLIE").text
    assert "Suggested today" in html and "No videos for this product yet" in html
