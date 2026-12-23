from __future__ import annotations

import csv
import datetime as dt
import io
from pathlib import Path
import tempfile

from fastapi import APIRouter, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy import select

from config.logging_config import get_logger
from db.models import Product, Video
from db.session import get_session
from affiliate.ingest.scan import normalize_sku
from affiliate.products import dbusana, sales
from affiliate.products.catalog import video_skus
from affiliate.products.recommend import daily_picks
from affiliate.products.sync import parse_price, parse_url, sync_products
from affiliate.web.common import back, page
from affiliate.web.review import cover_files

router = APIRouter(prefix="/products")
log = get_logger(__name__)
VIDEO_LIMIT = 8
MAX_CSV_BYTES = 2 * 1024 * 1024


def _usage(session) -> dict[str, int]:
    usage: dict[str, int] = {}
    for video in session.scalars(select(Video)):
        for sku in video_skus(video):
            usage[sku] = usage.get(sku, 0) + 1
    return usage


def _clean(sku: str, name: str, price: str, product_url: str) -> tuple[dict, dict[str, str]]:
    errors: dict[str, str] = {}
    data = {"sku": normalize_sku(sku), "name": name.strip(), "price": None, "product_url": None}
    if data["sku"] is None:
        errors["sku"] = "SKU may only use letters, numbers, - and _, up to 64 characters."
    if not data["name"]:
        errors["name"] = "Product name is required."
    elif len(data["name"]) > 200:
        errors["name"] = "Product name can be up to 200 characters."
    try:
        data["price"] = parse_price(price, 0)
    except ValueError:
        errors["price"] = "Price must be a rupiah amount, for example 177000 or Rp177.000."
    try:
        data["product_url"] = parse_url(product_url, 0)
    except ValueError:
        errors["product_url"] = "The link must start with https://."
    return data, errors


def _list_page(request: Request, status_code: int = 200, import_error: str | None = None):
    with get_session() as s:
        items = s.scalars(select(Product).order_by(Product.catalog_slug.is_(None), Product.stock.desc().nulls_last(),
                                                   Product.name)).all()
        usage = _usage(s)
        last_sync = max((p.synced_at for p in items if p.catalog_slug), default=None)
    return page(request, "products.html", status_code=status_code, products=items, usage=usage,
                import_error=import_error, catalog_on=dbusana.enabled(), last_sync=last_sync)


def _form(request: Request, product: dict | None, errors: dict | None = None, *, is_new: bool, status_code=200,
          videos: list | None = None, pick_reasons: list | None = None, chart: dict | None = None):
    return page(request, "product_form.html", status_code=status_code, product=product or {}, errors=errors or {},
                is_new=is_new, videos=videos or [], pick_reasons=pick_reasons, chart=chart)


def _product_videos(session, sku: str) -> list[dict]:
    videos = [v for v in session.scalars(select(Video).order_by(Video.created_at.desc(), Video.id.desc()))
              if sku in video_skus(v)][:VIDEO_LIMIT]
    covers = cover_files(session, [v.id for v in videos])
    return [{"id": v.id, "file_name": v.file_name, "status": v.status.value, "created_at": v.created_at,
             "has_cover": v.id in covers} for v in videos]


@router.get("")
def list_products(request: Request):
    return _list_page(request)


@router.post("/sync")
def sync_catalog():
    if not dbusana.enabled():
        return back("/products", "catalog_off")
    try:
        dbusana.sync_catalog()
    except Exception as exc:
        log.error("catalog sync failed: %s", exc)
        return back("/products", "catalog_failed")
    if sales.enabled():
        try:
            sales.sync_sales()
        except Exception as exc:
            log.error("sales sync failed: %s", exc)
            return back("/products", "sales_failed")
    return back("/products", "catalog_synced")


@router.get("/new")
def new_product(request: Request):
    return _form(request, None, is_new=True)


@router.post("/new")
def create_product(request: Request, sku: str = Form(""), name: str = Form(""),
                   price: str = Form(""), product_url: str = Form("")):
    data, errors = _clean(sku, name, price, product_url)
    with get_session() as s:
        if not errors and s.get(Product, data["sku"]) is not None:
            errors["sku"] = "This SKU already exists."
        if errors:
            return _form(request, {"sku": sku, "name": name, "price": price, "product_url": product_url},
                         errors, is_new=True, status_code=422)
        s.add(Product(**data))
    return back("/products", "product_saved")


@router.get("/export.csv")
def export_products():
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["sku", "name", "price", "product_url"])
    with get_session() as s:
        for p in s.scalars(select(Product).order_by(Product.sku)):
            writer.writerow([p.sku, p.name, "" if p.price is None else int(p.price), p.product_url or ""])
    return Response(out.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="products.csv"'})


@router.post("/import")
async def import_products(request: Request, file: UploadFile):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "products.csv"
        content = await file.read(MAX_CSV_BYTES + 1)
        path.write_bytes(content)
        try:
            if len(content) > MAX_CSV_BYTES:
                raise ValueError("file is larger than 2 MB")
            sync_products(path)
        except (ValueError, UnicodeDecodeError) as exc:
            return _list_page(request, status_code=422, import_error=f"CSV not imported: {exc}")
    return back("/products", "products_imported")


@router.get("/{sku}")
def edit_product(request: Request, sku: str):
    with get_session() as s:
        product = s.get(Product, sku)
        if product is None:
            raise HTTPException(status_code=404)
        data = {"sku": product.sku, "name": product.name, "product_url": product.product_url,
                "price": "" if product.price is None else int(product.price), "catalog_slug": product.catalog_slug,
                "full_name": product.full_name, "links": product.links or {}, "image_url": product.image_url,
                "stock": product.stock, "sold_90d": product.sold_90d, "price_now": product.price_now,
                "discount_pct": product.discount_pct}
        videos = _product_videos(s, sku)
        chart = None
        if product.catalog_slug and sales.enabled():
            ids = [v.id for v in s.scalars(select(Video)) if sku in video_skus(v)]
            chart = sales.sales_chart(s, sku, ids)
        pick_reasons = next((x["reasons"] for x in daily_picks(s) if x["product"].sku == sku), None)
    return _form(request, data, is_new=False, videos=videos, pick_reasons=pick_reasons, chart=chart)


@router.post("/{sku}")
def update_product(request: Request, sku: str, name: str = Form(""),
                   price: str = Form(""), product_url: str = Form("")):
    data, errors = _clean(sku, name, price, product_url)
    with get_session() as s:
        product = s.get(Product, sku)
        if product is None:
            raise HTTPException(status_code=404)
        if product.catalog_slug:
            return back(f"/products/{sku}", "synced_readonly")
        if errors:
            return _form(request, {"sku": sku, "name": name, "price": price, "product_url": product_url},
                         errors, is_new=False, status_code=422)
        product.name, product.price, product.product_url = data["name"], data["price"], data["product_url"]
        product.synced_at = dt.datetime.now(dt.timezone.utc)
    return back("/products", "product_saved")


@router.post("/{sku}/delete")
def delete_product(sku: str):
    with get_session() as s:
        product = s.get(Product, sku)
        if product is None:
            raise HTTPException(status_code=404)
        if product.catalog_slug:
            return back("/products", "synced_readonly")
        if _usage(s).get(sku):
            return back("/products", "product_in_use")
        s.delete(product)
    return back("/products", "product_deleted")
