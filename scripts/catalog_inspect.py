import re
import sys
from pathlib import Path

import psycopg2

ENV_FILE = Path.home() / "Downloads/sales-etl/backend/.env"


def connect():
    line = next(
        ln for ln in ENV_FILE.read_text().splitlines() if ln.startswith("DATABASE_URL=")
    )
    url = re.sub(r"^postgresql\+\w+://", "postgresql://", line.split("=", 1)[1].strip())
    conn = psycopg2.connect(url, connect_timeout=15)
    conn.set_session(readonly=True, autocommit=True)
    return conn


def main() -> None:
    cur = connect().cursor()
    if sys.argv[1:2] == ["tables"]:
        cur.execute(
            "select table_name from information_schema.tables "
            "where table_schema = 'public' order by 1"
        )
    elif sys.argv[1:2] == ["columns"] and len(sys.argv) == 3:
        cur.execute(
            "select column_name, data_type from information_schema.columns "
            "where table_schema = 'public' and table_name = %s order by ordinal_position",
            (sys.argv[2],),
        )
    elif sys.argv[1:2] == ["top-skus"]:
        cur.execute(
            "select seller_sku, min(product_name), sum(quantity) as units, "
            "round((sum(net_sales) / nullif(sum(quantity), 0))::numeric, -3) as avg_unit_price "
            "from clean_sales "
            "where paid_time >= (select max(paid_time) from clean_sales) - interval '90 days' "
            "and coalesce(is_fake_order, false) = false "
            "and order_status not ilike '%cancel%' and order_status not ilike '%batal%' "
            "and seller_sku is not null "
            "group by seller_sku having sum(quantity) > 0 "
            "order by units desc limit 20"
        )
    else:
        raise SystemExit(__doc__)
    for row in cur.fetchall():
        print(*row)


if __name__ == "__main__":
    main()
