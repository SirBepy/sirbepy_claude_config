"""Append-only price history in SQLite (stdlib only).

Why it persists: a "Black Friday" or "lowest price" claim is only checkable against what the same
listing cost last week, and the shops' own "was" prices are not trustworthy (EU Omnibus 30-day-low
figures, stale struck-through prices). Each run of listing_scan.py --db appends what it saw.

Nothing here deletes or overwrites a price: a new observation is written only when price or
condition changed. Never UPDATE/DELETE the file by hand.

    python history.py ingest rows.json            # append the rows listing_scan.py --json wrote
    python history.py show --category hdd         # latest price per listing, cheapest first
    python history.py trend "<match_key>"         # every observation of one product across shops

Database path: --db, else env SHOP_SEARCH_DB, else ~/.shop-search/history.sqlite3 (outside any repo).
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY, shop TEXT NOT NULL, url TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
    category TEXT NOT NULL, match_key TEXT, sku TEXT, brand TEXT, model TEXT,
    specs_json TEXT NOT NULL DEFAULT '{}', first_seen TEXT NOT NULL, last_seen TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS price_observations (
    id INTEGER PRIMARY KEY, product_id INTEGER NOT NULL REFERENCES products(id), price REAL NOT NULL,
    was_price REAL, currency TEXT NOT NULL DEFAULT 'EUR', condition TEXT NOT NULL, observed_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_products_match_key ON products(match_key);
CREATE INDEX IF NOT EXISTS idx_obs_product_time ON price_observations(product_id, observed_at);
"""


def default_path() -> Path:
    return Path(os.environ.get("SHOP_SEARCH_DB") or Path.home() / ".shop-search" / "history.sqlite3")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    p = Path(path) if path else default_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


def record(conn: sqlite3.Connection, row: dict, now: str | None = None) -> bool:
    """Upsert the listing (identity = url) and append a price observation if price/condition changed.
    Returns True iff an observation was inserted."""
    now = now or row.get("scraped_at") or _now()
    specs = {k: v for k, v in (row.get("specs") or {}).items() if k not in ("brand", "model")}
    specs_json = json.dumps(specs, ensure_ascii=False, sort_keys=True)
    conn.execute(
        """INSERT INTO products (shop, url, name, category, match_key, sku, brand, model, specs_json, first_seen, last_seen)
           VALUES (:shop, :url, :name, :category, :match_key, :sku, :brand, :model, :specs_json, :now, :now)
           ON CONFLICT(url) DO UPDATE SET name=excluded.name, match_key=excluded.match_key, sku=excluded.sku,
             brand=excluded.brand, model=excluded.model, specs_json=excluded.specs_json, last_seen=excluded.last_seen""",
        {"shop": row["shop"], "url": row["url"], "name": row["name"], "category": row.get("category") or "generic",
         "match_key": row.get("match_key"), "sku": row.get("sku"), "brand": row.get("brand"),
         "model": (row.get("specs") or {}).get("model"), "specs_json": specs_json, "now": now})
    pid = conn.execute("SELECT id FROM products WHERE url = ?", (row["url"],)).fetchone()["id"]
    last = conn.execute("SELECT price, condition FROM price_observations WHERE product_id = ? "
                        "ORDER BY observed_at DESC, id DESC LIMIT 1", (pid,)).fetchone()
    condition = row.get("condition") or "new"
    if last is not None and last["price"] == row["price"] and last["condition"] == condition:
        conn.commit()
        return False
    conn.execute("INSERT INTO price_observations (product_id, price, was_price, currency, condition, observed_at) "
                 "VALUES (?, ?, ?, ?, ?, ?)",
                 (pid, row["price"], row.get("was_price"), row.get("currency") or "EUR", condition, now))
    conn.commit()
    return True


def snapshot(conn: sqlite3.Connection, category: str, min_price: float | None = None,
             max_price: float | None = None) -> list[dict]:
    """Latest observation per listing in `category`, cheapest first. specs_json is returned raw."""
    q = """SELECT p.shop, p.name, po.condition, p.brand, p.model, p.specs_json, p.match_key, po.price,
                  po.currency, po.was_price, p.url, p.sku, po.observed_at AS price_changed_at, p.last_seen
           FROM products p JOIN price_observations po ON po.id = (
               SELECT id FROM price_observations WHERE product_id = p.id ORDER BY observed_at DESC, id DESC LIMIT 1)
           WHERE p.category = ?"""
    params: list = [category]
    if min_price is not None:
        q += " AND po.price >= ?"
        params.append(min_price)
    if max_price is not None:
        q += " AND po.price <= ?"
        params.append(max_price)
    return [dict(r) for r in conn.execute(q + " ORDER BY po.price ASC", params).fetchall()]


def trend(conn: sqlite3.Connection, match_key: str) -> list[dict]:
    """Every observation for every product sharing `match_key`, oldest first."""
    rows = conn.execute(
        """SELECT p.shop, p.name, p.url, po.price, po.was_price, po.currency, po.condition, po.observed_at
           FROM price_observations po JOIN products p ON p.id = po.product_id
           WHERE p.match_key = ? ORDER BY po.observed_at ASC, po.id ASC""", (match_key,)).fetchall()
    return [dict(r) for r in rows]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("ingest")
    s.add_argument("rows_json")
    s = sub.add_parser("show")
    s.add_argument("--category", required=True)
    s.add_argument("--max-price", type=float)
    s = sub.add_parser("trend")
    s.add_argument("match_key")
    a = ap.parse_args()
    conn = connect(a.db)
    # Closed explicitly: an open handle on the db file blocks deleting it on Windows (a test's temp dir).
    try:
        if a.cmd == "ingest":
            rows = json.load(open(a.rows_json, encoding="utf-8"))
            new = sum(record(conn, r) for r in rows)
            print(f"{len(rows)} rows read, {new} new observations appended to {a.db or default_path()}")
        elif a.cmd == "show":
            for r in snapshot(conn, a.category, max_price=a.max_price):
                # last_seen, not price_changed_at: the latter is when the price last CHANGED, which can be weeks old.
                print(f"{r['price']:>8.2f}  {r['shop']:<22} {r['name']}  [{r['last_seen'][:16]}]")
        else:
            for r in trend(conn, a.match_key):
                print(f"{r['observed_at'][:16]}  {r['price']:>8.2f}  {r['shop']:<22} {r['name']}")
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
