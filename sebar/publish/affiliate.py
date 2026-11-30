from __future__ import annotations

from db.models import Product


def affiliate_footer(products: list[Product], disclosure: str) -> str:
    links = [p.product_url.strip() for p in products if p.product_url and p.product_url.strip()]
    return "\n".join([disclosure.strip(), *dict.fromkeys(links)])


def with_footer(text: str, footer: str, max_len: int) -> str:
    body = text.strip()
    room = max_len - len(footer) - 2
    if not body or room <= 0:
        return footer
    return f"{body[:room].rstrip()}\n\n{footer}"
