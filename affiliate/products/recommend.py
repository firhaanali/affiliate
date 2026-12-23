from __future__ import annotations

import datetime as dt
import math
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from config.settings import settings
from db.models import Product, ProductSale, Video, VideoStatus
from affiliate.products.catalog import video_skus

MIN_STOCK = 5
REST_DAYS = 14
NEW_DAYS = 60
TREND_DAYS = 7
MIN_TREND_UNITS = 3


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


def weekly_units(session, now: dt.datetime) -> dict[str, tuple[int, int]]:
    end = now.astimezone(ZoneInfo(settings.timezone)).date() - dt.timedelta(days=1)
    split = end - dt.timedelta(days=TREND_DAYS - 1)
    start = split - dt.timedelta(days=TREND_DAYS)
    rows = session.execute(select(ProductSale.sku, ProductSale.day >= split, func.sum(ProductSale.units))
                           .where(ProductSale.day >= start, ProductSale.day <= end)
                           .group_by(ProductSale.sku, ProductSale.day >= split))
    units: dict[str, list[int]] = {}
    for sku, recent, total in rows:
        units.setdefault(sku, [0, 0])[1 if recent else 0] += int(total or 0)
    return {sku: (before, recent) for sku, (before, recent) in units.items()}


def rising(before: int, recent: int) -> bool:
    return recent >= MIN_TREND_UNITS and recent >= before * 1.5


def daily_picks(session, now: dt.datetime | None = None, limit: int = 3) -> list[dict]:
    now = now or dt.datetime.now(dt.timezone.utc)
    last = last_videos(session)
    trend = weekly_units(session, now)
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
        before, recent = trend.get(p.sku, (0, 0))
        is_rising = rising(before, recent)
        score = (math.log1p(sold) * 2 + min(stock, 50) / 25 + discount / 25 + (1.5 if made is None else 0)
                 + (1 if is_new else 0) + (1.5 if is_rising else 0))
        reasons = []
        if is_rising:
            reasons.append(f"Selling faster: {recent:,} this week vs {before:,} the week before")
        if sold:
            reasons.append(f"{sold:,} sold in 90 days")
        reasons.append(f"Stock {stock:,}")
        if discount:
            reasons.append(f"{discount}% off")
        if is_new:
            reasons.append("New product")
        reasons.append("No video yet" if made is None else f"Last video {made.astimezone(ZoneInfo(settings.timezone)):%d/%m}")
        picks.append({"score": score, "product": p, "reasons": reasons})
    picks.sort(key=lambda x: (-x["score"], x["product"].sku))
    return picks[:limit]


def picks_message(picks: list[dict]) -> str | None:
    if not picks:
        return None
    lines = ["Videos to make today"]
    for i, pick in enumerate(picks, start=1):
        product = pick["product"]
        lines.append(f"{i}. {product.name} ({product.sku}): {', '.join(pick['reasons'])}")
    return "\n".join(lines)
