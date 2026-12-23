from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import delete, func, select

from config.logging_config import get_logger
from config.settings import settings
from db.models import EditPlan, JobEvent, Product, ProductSale, Video
from db.session import get_session
from affiliate.products import dbusana
from affiliate.products.catalog import video_skus
from affiliate.publish.packs import UPLOADED

log = get_logger(__name__)

SYNC_DAYS = 60
CHUNK = 100
WINDOW_DAYS = 7
CHART_DAYS = 30


def enabled() -> bool:
    return dbusana.enabled() and bool(
        settings.sales_api_user.strip() and settings.sales_api_password
    )


def today() -> dt.date:
    return dt.datetime.now(ZoneInfo(settings.timezone)).date()


def _local_day(at: dt.datetime) -> dt.date:
    if at.tzinfo is None:
        at = at.replace(tzinfo=dt.timezone.utc)
    return at.astimezone(ZoneInfo(settings.timezone)).date()


def fetch_daily_units(
    client: httpx.Client, slugs: list[str], start: dt.date, end: dt.date
) -> dict[str, dict[dt.date, int]]:
    login = client.post(
        "/auth/login",
        json={
            "username": settings.sales_api_user.strip(),
            "password": settings.sales_api_password,
        },
    )
    login.raise_for_status()
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    units: dict[str, dict[dt.date, int]] = {}
    for i in range(0, len(slugs), CHUNK):
        resp = client.get(
            "/report/penjualan-produk",
            headers=headers,
            params={
                "slug": slugs[i : i + CHUNK],
                "dari": start.isoformat(),
                "sampai": end.isoformat(),
            },
        )
        resp.raise_for_status()
        for item in resp.json()["produk"]:
            units[item["slug"]] = {
                dt.date.fromisoformat(d["tanggal"]): int(d["unit"])
                for d in item["harian"]
            }
    return units


def sync_sales(days: int = SYNC_DAYS) -> int:
    if not enabled():
        raise RuntimeError("SALES_API_USER or SALES_API_PASSWORD is empty")
    end = today()
    start = end - dt.timedelta(days=days - 1)
    with get_session() as session:
        sku_by_slug = dict(
            session.execute(
                select(Product.catalog_slug, Product.sku).where(
                    Product.catalog_slug.is_not(None)
                )
            ).all()
        )
    if not sku_by_slug:
        return 0
    with httpx.Client(
        base_url=settings.catalog_api_url.strip().rstrip("/"), timeout=30
    ) as client:
        units = fetch_daily_units(client, sorted(sku_by_slug), start, end)
    rows = [
        ProductSale(sku=sku_by_slug[slug], day=day, units=n)
        for slug, per_day in units.items()
        if slug in sku_by_slug
        for day, n in per_day.items()
        if n > 0
    ]
    with get_session() as session:
        session.execute(
            delete(ProductSale).where(
                ProductSale.day >= start,
                ProductSale.sku.in_(list(sku_by_slug.values())),
            )
        )
        session.add_all(rows)
    log.info("sales sync: %d product days from %s", len(rows), start)
    return len(rows)


def upload_days(session, video_ids: list[int]) -> dict[int, dt.date]:
    if not video_ids:
        return {}
    return {
        vid: _local_day(at)
        for vid, at in session.execute(
            select(JobEvent.video_id, func.min(JobEvent.created_at))
            .where(JobEvent.video_id.in_(video_ids), JobEvent.step == UPLOADED)
            .group_by(JobEvent.video_id)
        )
    }


def _units(session, sku: str, start: dt.date, end: dt.date) -> int:
    return int(
        session.scalar(
            select(func.coalesce(func.sum(ProductSale.units), 0)).where(
                ProductSale.sku == sku, ProductSale.day >= start, ProductSale.day <= end
            )
        )
        or 0
    )


def video_impact(session, video: Video, now: dt.date | None = None) -> dict | None:
    uploaded = upload_days(session, [video.id]).get(video.id)
    if uploaded is None:
        return None
    products = [
        p
        for sku in video_skus(video)
        if (p := session.get(Product, sku)) and p.catalog_slug
    ]
    if not products:
        return None
    days = max(0, min(WINDOW_DAYS, ((now or today()) - uploaded).days))
    rows = []
    for p in products:
        before = (
            _units(
                session,
                p.sku,
                uploaded - dt.timedelta(days=days),
                uploaded - dt.timedelta(days=1),
            )
            if days
            else 0
        )
        after = (
            _units(session, p.sku, uploaded, uploaded + dt.timedelta(days=days - 1))
            if days
            else 0
        )
        rows.append({"sku": p.sku, "name": p.name, "before": before, "after": after})
    return {"uploaded_on": uploaded, "days": days, "products": rows}


def sales_chart(
    session, sku: str, video_ids: list[int], now: dt.date | None = None
) -> dict:
    end = (now or today()) - dt.timedelta(days=1)
    start = end - dt.timedelta(days=CHART_DAYS - 1)
    units = dict(
        session.execute(
            select(ProductSale.day, ProductSale.units).where(
                ProductSale.sku == sku, ProductSale.day >= start, ProductSale.day <= end
            )
        ).all()
    )
    uploads = set(upload_days(session, video_ids).values())
    days = [start + dt.timedelta(days=i) for i in range(CHART_DAYS)]
    bars = [{"day": d, "units": units.get(d, 0), "upload": d in uploads} for d in days]
    return {
        "bars": bars,
        "total": sum(b["units"] for b in bars),
        "peak": max((b["units"] for b in bars), default=0),
    }


def finished_impacts(session, now: dt.date | None = None) -> list[dict]:
    now = now or today()
    first, last = now - dt.timedelta(days=WINDOW_DAYS * 2 - 1), now - dt.timedelta(days=WINDOW_DAYS)
    since = dt.datetime.combine(first - dt.timedelta(days=1), dt.time(), dt.timezone.utc)
    ids = list(session.scalars(select(JobEvent.video_id).where(
        JobEvent.step == UPLOADED, JobEvent.created_at >= since).distinct()))
    result = []
    for vid, day in upload_days(session, ids).items():
        if not first <= day <= last:
            continue
        video = session.get(Video, vid)
        impact = video_impact(session, video, now)
        if impact and impact["days"] == WINDOW_DAYS:
            change = sum(p["after"] - p["before"] for p in impact["products"])
            result.append({"video": video, "change": change, **impact})
    return sorted(result, key=lambda x: (-x["change"], x["video"].id))


MIN_WIN_UNITS = 3
WIN_LOOKBACK_DAYS = 180
HOOK_PLATFORMS = ("tiktok", "instagram", "shopee")


def _hook(plan_json: dict) -> str | None:
    platforms = plan_json.get("platforms") or {}
    for name in HOOK_PLATFORMS:
        caption = ((platforms.get(name) or {}).get("caption") or "").strip()
        if caption:
            return caption.splitlines()[0].strip()[:120]
    return None


def winning_hooks(session, exclude_video_id: int | None = None, limit: int = 3, now: dt.date | None = None) -> list[str]:
    now = now or today()
    since = dt.datetime.combine(now - dt.timedelta(days=WIN_LOOKBACK_DAYS), dt.time(), dt.timezone.utc)
    ids = [vid for vid in session.scalars(select(JobEvent.video_id).where(
        JobEvent.step == UPLOADED, JobEvent.created_at >= since).distinct()) if vid != exclude_video_id]
    scored = []
    for vid in ids:
        impact = video_impact(session, session.get(Video, vid), now)
        if not impact or impact["days"] < WINDOW_DAYS:
            continue
        change = sum(p["after"] - p["before"] for p in impact["products"])
        if change >= MIN_WIN_UNITS:
            scored.append((change, vid))
    hooks: list[str] = []
    for _, vid in sorted(scored, key=lambda x: (-x[0], x[1])):
        plan = session.scalar(select(EditPlan.plan_json).where(EditPlan.video_id == vid)
                              .order_by(EditPlan.version.desc()))
        hook = _hook(plan or {})
        if hook and hook not in hooks:
            hooks.append(hook)
        if len(hooks) == limit:
            break
    return hooks
