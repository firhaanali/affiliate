from __future__ import annotations

import datetime as dt
import os
import re
from typing import Any

import httpx
from sqlalchemy import select

from config.logging_config import get_logger
from config.settings import settings
from db.models import Product
from db.session import get_session
from affiliate.ingest.scan import normalize_sku

log = get_logger(__name__)

PAGE = 500
PLATFORMS = ("shopee", "tiktok")
BRAND_PREFIX = re.compile(r"^\s*D\W{0,2}\s*BUSANA\s*", re.IGNORECASE)


def enabled() -> bool:
    return bool(settings.catalog_api_url.strip())


def short_name(full: str) -> str:
    name = re.sub(r"\[[^\]]*\]", " ", full)
    name = BRAND_PREFIX.sub("", name.strip())
    name = re.sub(r"[\"“”]", "", name)
    parts = [x.split() for x in name.split("|") if x.strip()]
    if not parts:
        return full.strip()[:60]
    words = parts[0] + parts[1][:2] if len(parts) > 1 and len(parts[0]) < 3 else parts[0][:4]
    return " ".join(words)[:60]


def base_sku(variant_skus: list[str]) -> str | None:
    heads = {re.split(r"[-\s]", s.strip(), maxsplit=1)[0] for s in variant_skus if s and s.strip()}
    if len(heads) != 1:
        prefix = os.path.commonprefix([s.strip() for s in variant_skus if s and s.strip()])
        heads = {prefix.rstrip(" -_")}
    return normalize_sku(heads.pop().replace(" ", "-")) if heads else None


def fallback_sku(name: str) -> str | None:
    return normalize_sku("-".join(re.sub(r"[^A-Za-z0-9 ]", " ", name).split()[:3]))


def _url(value: Any) -> str | None:
    url = str(value or "").strip()
    return url if url.startswith("https://") and len(url) <= 500 else None


def _prices(item: dict) -> tuple[float | None, int | None]:
    now, discount = [], 0
    for market in (item.get("harga_pasar") or {}).values():
        current, normal = market.get("kini"), market.get("normal")
        if current:
            now.append(float(current))
            if normal and normal > current:
                discount = max(discount, round((normal - current) / normal * 100))
    if not now and item.get("harga_min"):
        now.append(float(item["harga_min"]))
    return (min(now) if now else None), (discount or None)


def _listed_at(raw: str | None) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(raw) if raw else None
    except ValueError:
        return None


def fetch_catalog(client: httpx.Client) -> list[dict]:
    items: list[dict] = []
    while True:
        resp = client.get("/catalog/products", params={"limit": PAGE, "offset": len(items)})
        resp.raise_for_status()
        page = resp.json()["items"]
        items += page
        if len(page) < PAGE:
            return items


def fetch_variant_skus(client: httpx.Client, slug: str) -> list[str]:
    resp = client.get(f"/catalog/products/{slug}")
    resp.raise_for_status()
    return [str(k.get("sku") or "") for k in resp.json().get("kombinasi") or []]


def _fields(item: dict, base_url: str) -> dict:
    links = {p: url for p in PLATFORMS if (url := _url((item.get("tautan") or {}).get(p)))}
    price_now, discount = _prices(item)
    images = item.get("gambar") or []
    return {
        "name": short_name(item["nama"]),
        "full_name": item["nama"].strip()[:300],
        "price": None,
        "price_now": price_now,
        "discount_pct": discount,
        "stock": int(item.get("stok_total") or 0),
        "sold_90d": int(item.get("terjual") or 0),
        "links": links,
        "product_url": links.get("shopee") or links.get("tiktok"),
        "image_url": f"{base_url}{images[0]}" if images else None,
        "listed_at": _listed_at(item.get("dibuat_at")),
    }


def sync_catalog() -> dict[str, int]:
    if not enabled():
        raise RuntimeError("CATALOG_API_URL is empty")
    base_url = settings.catalog_api_url.strip().rstrip("/")
    counts = {"created": 0, "updated": 0, "unlisted": 0}
    with httpx.Client(base_url=base_url, timeout=30) as client:
        items = [i for i in fetch_catalog(client) if i.get("slug") and i.get("nama")]
        with get_session() as session:
            by_slug = {p.catalog_slug: p for p in session.scalars(select(Product).where(Product.catalog_slug.is_not(None)))}
            taken = {p.sku: p.catalog_slug for p in session.scalars(select(Product))}
            seen: set[str] = set()
            for item in items:
                slug = item["slug"]
                seen.add(slug)
                product = by_slug.get(slug)
                if product is None:
                    sku = base_sku(fetch_variant_skus(client, slug))
                    if sku is None or (sku in taken and taken[sku] is not None):
                        sku = fallback_sku(short_name(item["nama"]))
                    if sku is None or (sku in taken and taken[sku] is not None):
                        log.warning("catalog product %s skipped: no free SKU", slug)
                        continue
                    product = session.get(Product, sku) or Product(sku=sku)
                    product.catalog_slug = slug
                    session.add(product)
                    taken[sku] = slug
                    counts["created"] += 1
                else:
                    counts["updated"] += 1
                for key, value in _fields(item, base_url).items():
                    setattr(product, key, value)
                product.synced_at = dt.datetime.now(dt.timezone.utc)
            for slug, product in by_slug.items():
                if slug not in seen and product.stock != 0:
                    product.stock = 0
                    counts["unlisted"] += 1
    log.info("catalog sync: %s", counts)
    return counts
