from __future__ import annotations

from db.models import Product


def affiliate_footer(product: Product | None, disclosure: str) -> str:
    lines = [disclosure.strip()]
    if product is not None and product.product_url:
        lines.append(product.product_url.strip())
    return "\n".join(lines)


def with_footer(text: str, footer: str, max_len: int) -> str:
    body = text.strip()
    room = max_len - len(footer) - 2
    if not body or room <= 0:
        return footer
    return f"{body[:room].rstrip()}\n\n{footer}"
