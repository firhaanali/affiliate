from __future__ import annotations

import datetime as dt
import math
from zoneinfo import ZoneInfo

from sqlalchemy import select

from config.settings import settings
from db.models import Product, Video, VideoStatus
from affiliate.planner.schema import format_count
from affiliate.products.catalog import video_skus

MIN_STOCK = 5
REST_DAYS = 14
NEW_DAYS = 60


def _aware(value: dt.datetime | None) -> dt.datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)


def last_videos(session) -> dict[str, dt.datetime]:
    last: dict[str, dt.datetime] = {}
    for video in session.scalars(select(Video).where(Video.status != VideoStatus.failed)):
        created = _aware(video.created_at)
        for sku in video_skus(video):
            if sku not in last or created > last[sku]:
                last[sku] = created
    return last


def daily_picks(session, now: dt.datetime | None = None, limit: int = 3) -> list[dict]:
    now = now or dt.datetime.now(dt.timezone.utc)
    last = last_videos(session)
    picks = []
    products = session.scalars(select(Product).where(Product.catalog_slug.is_not(None),
                                                     Product.stock >= MIN_STOCK)).all()
    for p in products:
        made = last.get(p.sku)
        if made and now - made < dt.timedelta(days=REST_DAYS):
            continue
        listed = _aware(p.listed_at)
        is_new = listed is not None and now - listed < dt.timedelta(days=NEW_DAYS)
        sold, stock, discount = p.sold_90d or 0, p.stock or 0, p.discount_pct or 0
        score = math.log1p(sold) * 2 + min(stock, 50) / 25 + discount / 25 + (1.5 if made is None else 0) + (1 if is_new else 0)
        reasons = []
        if sold:
            reasons.append(f"Terjual {format_count(sold)} dalam 90 hari")
        reasons.append(f"Stok {format_count(stock)}")
        if discount:
            reasons.append(f"Diskon {discount}%")
        if is_new:
            reasons.append("Produk baru")
        reasons.append("Belum pernah dibuat video" if made is None else f"Video terakhir {made.astimezone(ZoneInfo(settings.timezone)):%d/%m}")
        picks.append({"score": score, "product": p, "reasons": reasons})
    picks.sort(key=lambda x: (-x["score"], x["product"].sku))
    return picks[:limit]


def picks_message(picks: list[dict]) -> str | None:
    if not picks:
        return None
    lines = ["Saran video hari ini"]
    for i, pick in enumerate(picks, start=1):
        product = pick["product"]
        lines.append(f"{i}. {product.name} ({product.sku}): {', '.join(pick['reasons'])}")
    return "\n".join(lines)
