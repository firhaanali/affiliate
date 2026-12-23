from __future__ import annotations

import re
from pathlib import PurePath

from sqlalchemy.orm import Session

from db.models import Product, Video


def _words(text: str) -> list[str]:
    return [w for w in re.split(r"[^a-z0-9]+", text.lower()) if len(w) > 2]


def guess_sku(file_name: str, products: list[Product]) -> str | None:
    tokens = set(_words(PurePath(file_name).stem))
    best, best_score, tie = None, 0, False
    for p in products:
        parts = _words(p.name)
        if not parts or not (parts[0] in tokens or p.sku.lower() in tokens):
            continue
        score = sum(1 for w in parts if w in tokens) + 1
        if score > best_score:
            best, best_score, tie = p.sku, score, False
        elif score == best_score:
            tie = True
    return None if tie else best


def video_skus(video: Video) -> list[str]:
    return [video.sku, *(video.extra_skus or [])] if video.sku else []


def video_products(session: Session, video: Video) -> list[Product]:
    products = (session.get(Product, sku) for sku in video_skus(video))
    return [p for p in products if p is not None]


def missing_skus(session: Session, video: Video) -> list[str]:
    return [sku for sku in video_skus(video) if session.get(Product, sku) is None]
