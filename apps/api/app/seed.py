"""Seeds QueryLens with demo users, a realistic e-commerce target database, a slow-query
log and a few completed analyses.

The demo shop deliberately has only primary keys: no indexes on foreign keys or filter
columns, which is the most common real-world performance problem, so the advisor has
real wins to find.

    python -m app.seed               # uses DATABASE_URL, DEMO_TARGET_DATABASE_URL, SEED_PASSWORD
    python -m app.seed --scale 0.1   # smaller dataset (tests / CI)
"""

import argparse
import os
import sys

import psycopg
from sqlalchemy import delete

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.core.security import encrypt, hash_password
from app.models import Analysis, Connection, Role, SlowLog, User
from app.services import slowlog
from app.services.target import display_target

SHOP_SCHEMA = """
DROP TABLE IF EXISTS order_items, orders, products, customers CASCADE;

CREATE TABLE customers (
  id          bigint PRIMARY KEY,
  email       text NOT NULL,
  country     text NOT NULL,
  tier        text NOT NULL,
  created_at  timestamptz NOT NULL
);

CREATE TABLE products (
  id          bigint PRIMARY KEY,
  sku         text NOT NULL,
  name        text NOT NULL,
  category    text NOT NULL,
  price_cents integer NOT NULL
);

CREATE TABLE orders (
  id           bigint PRIMARY KEY,
  customer_id  bigint NOT NULL REFERENCES customers(id),
  status       text NOT NULL,
  total_cents  integer NOT NULL,
  created_at   timestamptz NOT NULL
);

CREATE TABLE order_items (
  id          bigint PRIMARY KEY,
  order_id    bigint NOT NULL REFERENCES orders(id),
  product_id  bigint NOT NULL REFERENCES products(id),
  quantity    integer NOT NULL,
  unit_cents  integer NOT NULL
);
"""


def shop_data_sql(scale: float) -> str:
    customers = max(1_000, int(50_000 * scale))
    products = max(200, int(2_000 * scale))
    orders = max(5_000, int(300_000 * scale))
    items = orders * 3
    return f"""
INSERT INTO customers
SELECT g,
       'customer' || g || '@example.com',
       (ARRAY['IN','US','GB','DE','FR','BR','JP','CA','AU','SG'])[1 + (g % 10)],
       (ARRAY['free','free','free','pro','pro','enterprise'])[1 + (g % 6)],
       now() - (g % 1000) * interval '1 day'
FROM generate_series(1::bigint, {customers}) g;

INSERT INTO products
SELECT g,
       'SKU-' || lpad(g::text, 6, '0'),
       'Product ' || g,
       (ARRAY['books','electronics','home','toys','garden','sports','beauty','grocery'])[1 + (g % 8)],
       199 + (g * 37) % 20000
FROM generate_series(1::bigint, {products}) g;

INSERT INTO orders
SELECT g,
       1 + (g * 7919) % {customers},
       CASE WHEN g % 50 = 0 THEN 'refunded' WHEN g % 10 = 0 THEN 'pending' WHEN g % 3 = 0 THEN 'shipped' ELSE 'delivered' END,
       500 + (g * 131) % 50000,
       now() - ((g * 17) % (365 * 24 * 60)) * interval '1 minute'
FROM generate_series(1::bigint, {orders}) g;

INSERT INTO order_items
SELECT g,
       1 + (g - 1) / 3,
       1 + (g * 104729) % {products},
       1 + g % 4,
       199 + (g * 37) % 20000
FROM generate_series(1::bigint, {items}) g;

ANALYZE customers; ANALYZE products; ANALYZE orders; ANALYZE order_items;
"""


SAMPLE_LOG = """\
2026-12-01 09:14:02.118 UTC [4121] app@shop LOG:  duration: 412.553 ms  statement: SELECT * FROM orders WHERE customer_id = 4211 ORDER BY created_at DESC LIMIT 20
2026-12-01 09:14:05.731 UTC [4122] app@shop LOG:  duration: 398.104 ms  statement: SELECT * FROM orders WHERE customer_id = 917 ORDER BY created_at DESC LIMIT 20
2026-12-01 09:14:09.004 UTC [4121] app@shop LOG:  duration: 455.870 ms  statement: SELECT * FROM orders WHERE customer_id = 30012 ORDER BY created_at DESC LIMIT 20
2026-12-01 09:15:11.402 UTC [4130] app@shop LOG:  duration: 1288.020 ms  statement: SELECT p.category, sum(oi.quantity * oi.unit_cents) AS revenue
	FROM order_items oi
	JOIN products p ON p.id = oi.product_id
	JOIN orders o ON o.id = oi.order_id
	WHERE o.status = 'delivered' AND o.created_at >= now() - interval '30 days'
	GROUP BY p.category ORDER BY revenue DESC
2026-12-01 09:15:40.009 UTC [4131] app@shop LOG:  duration: 241.611 ms  statement: SELECT count(*) FROM orders WHERE status = 'pending' AND created_at < now() - interval '7 days'
2026-12-01 09:16:02.553 UTC [4122] app@shop LOG:  duration: 0.912 ms  parse <unnamed>: SELECT * FROM order_items WHERE order_id = $1
2026-12-01 09:16:02.560 UTC [4122] app@shop LOG:  duration: 0.044 ms  bind <unnamed>: SELECT * FROM order_items WHERE order_id = $1
2026-12-01 09:16:02.911 UTC [4122] app@shop LOG:  duration: 350.218 ms  execute <unnamed>: SELECT * FROM order_items WHERE order_id = $1
2026-12-01 09:16:02.912 UTC [4122] app@shop DETAIL:  parameters: $1 = '120044'
2026-12-01 09:16:03.488 UTC [4123] app@shop LOG:  duration: 362.774 ms  execute <unnamed>: SELECT * FROM order_items WHERE order_id = $1
2026-12-01 09:16:03.489 UTC [4123] app@shop DETAIL:  parameters: $1 = '88'
2026-12-01 09:17:20.140 UTC [4140] app@shop LOG:  duration: 175.300 ms  statement: SELECT id, email FROM customers WHERE country = 'IN' AND tier = 'enterprise'
2026-12-01 09:17:20.141 UTC [4140] app@shop LOG:  checkpoint starting: time
2026-12-01 09:18:44.900 UTC [4121] app@shop LOG:  duration: 430.012 ms  statement: SELECT * FROM orders WHERE customer_id = 77 ORDER BY created_at DESC LIMIT 20
"""

SAMPLE_QUERIES = [
    "SELECT * FROM orders WHERE customer_id = 4211 ORDER BY created_at DESC LIMIT 20",
    "SELECT * FROM order_items WHERE order_id = 120044",
    """SELECT p.category, sum(oi.quantity * oi.unit_cents) AS revenue
FROM order_items oi
JOIN products p ON p.id = oi.product_id
JOIN orders o ON o.id = oi.order_id
WHERE o.status = 'delivered' AND o.created_at >= now() - interval '30 days'
GROUP BY p.category ORDER BY revenue DESC""",
]


def seed_shop(dsn: str, scale: float) -> None:
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(SHOP_SCHEMA)
        conn.execute(shop_data_sql(scale))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scale", type=float, default=1.0)
    parser.add_argument("--skip-analyses", action="store_true")
    args = parser.parse_args()

    settings = get_settings()
    password = os.environ.get("SEED_PASSWORD")
    target = str(settings.demo_target_database_url) if settings.demo_target_database_url else None
    if not password or not target:
        sys.exit("SEED_PASSWORD and DEMO_TARGET_DATABASE_URL are required")

    print(f"Building demo shop database (scale {args.scale})…")
    seed_shop(target, args.scale)

    db = get_sessionmaker()()
    for model in (Analysis, SlowLog, Connection, User):
        db.execute(delete(model))
    pw = hash_password(password)
    admin = User(email="admin@querylens.dev", name="Ada Admin", role=Role.ADMIN, password_hash=pw)
    analyst = User(email="analyst@querylens.dev", name="Priya Analyst", role=Role.ANALYST, password_hash=pw)
    viewer = User(email="viewer@querylens.dev", name="Vik Viewer", role=Role.VIEWER, password_hash=pw)
    db.add_all([admin, analyst, viewer])
    db.flush()
    connection = Connection(name="Demo shop", dsn_encrypted=encrypt(target), display_target=display_target(target), created_by=admin.id)
    db.add(connection)

    entries = slowlog.parse_entries(SAMPLE_LOG)
    log = SlowLog(
        name="prod-db-01 · 2026-12-01 09:00–10:00",
        user_id=analyst.id,
        entry_count=len(entries),
        total_ms=round(sum(e.ms for e in entries), 3),
    )
    from app.models import SlowQuery

    log.queries = [
        SlowQuery(
            fingerprint=g.fingerprint,
            normalized_sql=g.normalized,
            example_sql=g.example,
            calls=g.calls,
            total_ms=round(g.total_ms, 3),
            mean_ms=round(g.mean_ms, 3),
            p95_ms=round(g.p95_ms, 3),
            max_ms=round(g.max_ms, 3),
        )
        for g in slowlog.aggregate(entries)
    ]
    db.add(log)
    db.commit()

    if not args.skip_analyses:
        from app.services.analysis import run_analysis

        for sql in SAMPLE_QUERIES:
            analysis = run_analysis(db, analyst, connection, sql)
            print(f"  analysed: {sql.splitlines()[0][:60]}… → {len(analysis.recommendations)} recommendation(s)")

    print("Seeded 3 users (admin/analyst/viewer @querylens.dev), the 'Demo shop' connection, 1 slow log.")
    db.close()


if __name__ == "__main__":
    main()
