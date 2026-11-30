from __future__ import annotations

from sqlalchemy.orm import Session

from db.models import Product, Video


def video_skus(video: Video) -> list[str]:
    return [video.sku, *(video.extra_skus or [])] if video.sku else []


def video_products(session: Session, video: Video) -> list[Product]:
    products = (session.get(Product, sku) for sku in video_skus(video))
    return [p for p in products if p is not None]


def missing_skus(session: Session, video: Video) -> list[str]:
    return [sku for sku in video_skus(video) if session.get(Product, sku) is None]
