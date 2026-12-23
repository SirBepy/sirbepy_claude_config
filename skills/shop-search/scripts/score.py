"""Deterministic scorers and buy-list helpers over classified rows. No network, no LLM.

A row is a dict with at least: shop, name, price (EUR), condition, url, specs (from classify.parse_specs)
and optionally was_price, last_seen. listing_scan.py emits exactly this shape with the shop's GROSS sticker
price. Pairs and rankings add and compare `price` as given, so keep one basis per run (all gross Croatian rows
are fine); convert with vat.py before mixing in an EU net price or presenting totals.

    python score.py rows.json --category hdd --tb 4          # hdd buy list: top, best 2-brand pair, docks
    python score.py rows.json --category monitor --max-price 400
"""

from __future__ import annotations

import argparse
import itertools
import json
import re
import sys
from datetime import datetime, timedelta

from classify import CMR_LINES


def monitor_quality_score(specs: dict) -> float:
    """Resolution 0.35, refresh 0.30, panel 0.20, size 0.15. Each part is capped at a generous
    reference (4K, 240 Hz, 32 in) so a 500 Hz esports panel cannot dominate."""
    panel_rank = {"TN": 0.25, "VA": 0.5, "IPS": 0.75, "OLED": 1.0, "QD-OLED": 1.0}
    return round(
        0.35 * min((specs.get("resolution_mp") or 0) / 8.29, 1.0)
        + 0.30 * min((specs.get("refresh_hz") or 0) / 240, 1.0)
        + 0.20 * panel_rank.get((specs.get("panel_type") or "").upper(), 0.0)
        + 0.15 * min((specs.get("size_inches") or 0) / 32, 1.0), 4)


def hdd_quality_score(specs: dict) -> float:
    """Suitability of an internal drive for a NAS/backup pair, 0..1. Recording method dominates
    (0.60): CMR full, UNKNOWN a quarter (not safe, not proven bad), SMR none. 3.5 in 0.20, NAS or
    enterprise line 0.10, cache up to 256 MB 0.10. Price is NOT in the score: EUR/TB breaks ties."""
    rec = {"CMR": 1.0, "UNKNOWN": 0.25, "SMR": 0.0}.get(specs.get("recording"), 0.25)
    # Same set classify.py reads CMR from: a NAS/enterprise line is exactly a known-CMR line, so one list.
    nas = (specs.get("product_line") or "").lower() in CMR_LINES
    return round(0.60 * rec + 0.20 * (specs.get("form_factor") == "3.5") + 0.10 * nas
                 + 0.10 * min((specs.get("cache_mb") or 0) / 256, 1.0), 4)


def price_per_tb(price: float, specs: dict) -> float | None:
    tb = specs.get("capacity_tb")
    return round(price / tb, 2) if tb else None


# Phones have no formula on purpose: the buyer decides on camera, size and brand, so rank by price.
SCORERS = {"monitor": monitor_quality_score, "hdd": hdd_quality_score}


def score_row(category: str, specs: dict) -> float | None:
    scorer = SCORERS.get(category)
    return scorer(specs) if scorer else None


def enrich(rows: list[dict], category: str) -> list[dict]:
    out = []
    for r in rows:
        specs = r.get("specs") or {}
        out.append(dict(r, specs=specs, score=score_row(category, specs),
                        price_per_tb=price_per_tb(r["price"], specs) if category == "hdd" else None))
    return out


def rank(rows: list[dict], category: str) -> list[dict]:
    """Quality tier first (when a scorer exists), then EUR/TB for drives or plain price."""
    rows = enrich(rows, category)
    has_score = any(r["score"] is not None for r in rows)
    tie = lambda r: r["price_per_tb"] if r["price_per_tb"] is not None else r["price"]  # noqa: E731
    return sorted(rows, key=(lambda r: (-(r["score"] or 0), tie(r))) if has_score else (lambda r: r["price"]))


# One shop's category crawl stamps every listing it sees within minutes, so a row stamped well before
# the shop's newest one was not on the page in the latest crawl: delisted or sold out.
STALE_AFTER = timedelta(hours=3)


def drop_stale(rows: list[dict]) -> list[dict]:
    stamps, newest = [], {}
    for r in rows:
        try:
            ts = datetime.fromisoformat(r["last_seen"])
        except (KeyError, TypeError, ValueError):
            ts = None
        stamps.append(ts)
        if ts and (r["shop"] not in newest or ts > newest[r["shop"]]):
            newest[r["shop"]] = ts
    return [r for r, ts in zip(rows, stamps) if ts is None or ts >= newest[r["shop"]] - STALE_AFTER]


def _is_new_35(row: dict) -> bool:
    # No stated form factor counts as 3.5 in from 3 TB up (futura writes "(3.5/4TB/..."). 2.5 in
    # internals of that size are BarraCuda (UNKNOWN) so they can never reach the CMR pair anyway.
    form = row["specs"].get("form_factor")
    big = (row["specs"].get("capacity_tb") or 0) >= 3
    return row.get("condition") == "new" and (form == "3.5" or (form is None and big))


def safe_offers(rows: list[dict], tb: float) -> list[dict]:
    """CMR, new, 3.5 in, exactly `tb` TB, cheapest first."""
    keep = [r for r in rows if _is_new_35(r) and r["specs"].get("recording") == "CMR"
            and r["specs"].get("capacity_tb") == tb]
    return sorted(keep, key=lambda r: (r["price"], r["shop"]))


def unknown_offers(rows: list[dict], tb: float) -> list[dict]:
    """`tb` TB new 3.5 in drives whose CMR/SMR status is unproven: listed, never in a pair."""
    keep = [r for r in rows if _is_new_35(r) and r["specs"].get("recording") == "UNKNOWN"
            and r["specs"].get("capacity_tb") == tb]
    return sorted(keep, key=lambda r: (r["price"], r["shop"]))


def larger_offers(rows: list[dict], tb: float, best_per_tb: float | None) -> list[dict]:
    """CMR drives above `tb` TB whose EUR/TB beats the best `tb` TB offer."""
    if best_per_tb is None:
        return []
    keep = [r for r in rows if _is_new_35(r) and r["specs"].get("recording") == "CMR"
            and (r["specs"].get("capacity_tb") or 0) > tb
            and r.get("price_per_tb") is not None and r["price_per_tb"] < best_per_tb]
    return sorted(keep, key=lambda r: (r["price_per_tb"], r["shop"]))


def best_pair(offers: list[dict], same_shop: bool = False):
    """Cheapest two offers of DIFFERENT brands (optionally one shop, to save a shipping fee).
    Two brands on purpose: one bad batch cannot take both copies of a backup."""
    best = None
    for a, b in itertools.combinations(offers, 2):
        if not a.get("brand") or not b.get("brand") or a["brand"] == b["brand"]:
            continue
        if same_shop and a["shop"] != b["shop"]:
            continue
        total = a["price"] + b["price"]
        if best is None or total < best[0]:
            best = (total, a, b)
    return (best[1], best[2]) if best else None


# A dock needs the drive-holding word AND a USB host link, so laptop docking stations (HDMI/LAN
# hubs) and 2.5 in-only enclosures do not pass.
_DOCK_NAME = re.compile(r"\b(dock\w*|stanica)\b", re.I)
_DOCK_35 = re.compile(r"3[.,]5")
_DOCK_SATA = re.compile(r"\bsata\b|\bhdd\b", re.I)
_DOCK_USB = re.compile(r"\busb\b", re.I)
_DOCK_NOT = re.compile(r"hdmi|\blan\b|rj45|laptop|displayport", re.I)
_ENCLOSURE = re.compile(r"\bku[cć]i[sš]te\b", re.I)  # fixed single-drive case: not a hot-swap dock
_MULTI_BAY = re.compile(r"\b(2x|4x|raid)\b", re.I)


def dock_candidates(rows: list[dict]) -> list[dict]:
    keep = []
    for r in rows:
        n = r.get("name") or ""
        if r.get("condition") == "new" and _DOCK_NAME.search(n) and _DOCK_35.search(n) \
                and _DOCK_USB.search(n) and _DOCK_SATA.search(n) and not _DOCK_NOT.search(n):
            keep.append(r)
    return sorted(keep, key=lambda r: (r["price"], r["shop"]))


def enclosure_candidates(rows: list[dict]) -> list[dict]:
    keep = []
    for r in rows:
        n = r.get("name") or ""
        if r.get("condition") == "new" and _ENCLOSURE.search(n) and _DOCK_35.search(n) and _DOCK_USB.search(n) \
                and _DOCK_SATA.search(n) and not _DOCK_NOT.search(n) and not _MULTI_BAY.search(n):
            keep.append(r)
    return sorted(keep, key=lambda r: (r["price"], r["shop"]))


def hdd_report(hdds: list[dict], docks: list[dict], tb: float = 4.0) -> dict:
    hdds = enrich(hdds, "hdd")
    safe = safe_offers(hdds, tb)
    best = min((r["price_per_tb"] for r in safe), default=None)
    return {"tb": tb, "top": safe[:10], "pair": best_pair(safe), "pair_same_shop": best_pair(safe, same_shop=True),
            "larger": larger_offers(hdds, tb, best)[:5], "unknown": unknown_offers(hdds, tb)[:8],
            "docks": dock_candidates(docks)[:3], "enclosures": enclosure_candidates(docks)[:3]}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("rows_json", help="JSON list of rows (listing_scan.py --json output)")
    ap.add_argument("--category", required=True)
    ap.add_argument("--tb", type=float, default=4.0)
    ap.add_argument("--min-price", type=float)
    ap.add_argument("--max-price", type=float)
    ap.add_argument("--include-used", action="store_true")
    ap.add_argument("--limit", type=int, default=25)
    a = ap.parse_args()
    rows = json.load(open(a.rows_json, encoding="utf-8"))
    cat = [r for r in rows if r.get("category", a.category) == a.category]
    cat = [r for r in cat if (a.min_price is None or r["price"] >= a.min_price)
           and (a.max_price is None or r["price"] <= a.max_price)]
    if not a.include_used:
        cat = [r for r in cat if r.get("condition") == "new"]
    if a.category == "hdd":
        docks = [r for r in rows if r.get("category") == "dock"]
        rep = hdd_report(cat, docks, a.tb)
        for i, r in enumerate(rep["top"], 1):
            print(f"{i:>2}. {r['price']:>8.2f}  {r['price_per_tb']:>6.2f}/TB  {r['shop']:<22} {r['name']}")
        if rep["pair"]:
            x, y = rep["pair"]
            print(f"\nbest 2-brand pair: {x['price'] + y['price']:.2f}  ({x['shop']} + {y['shop']})")
        for title, key in (("UNKNOWN recording, not safe", "unknown"), ("docks", "docks"), ("enclosures", "enclosures")):
            if rep[key]:
                print(f"\n{title}")
                for r in rep[key]:
                    print(f"  {r['price']:>8.2f}  {r['shop']:<22} {r['name']}")
        return
    for r in rank(cat, a.category)[: a.limit]:
        s = f"{r['score']:.3f}" if r["score"] is not None else "  -  "
        print(f"{s:>6}  {r['price']:>8.2f}  {r['shop']:<22} {r['name']}")


if __name__ == "__main__":
    sys.exit(main())
