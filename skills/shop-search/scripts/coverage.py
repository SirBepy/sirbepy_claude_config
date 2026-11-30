"""Shop coverage check: every shop in the shops.md roster is either read or listed as unread with a reason.

A re-check once read 4 shops after the first check read 10, and the answer sounded complete. This tool
makes that impossible to do silently: it compares a read log against the roster (and optionally against the
first check's log) and prints every shop that was not read.

    python coverage.py --log read.json --category hdd
    python coverage.py --log recheck.json --baseline first.json --category hdd

The log is a JSON list: [{"host": "links.hr", "status": "read", "note": ""},
{"host": "tehnomedia.hr", "status": "unread", "note": "no DNS from this machine"}]. status is "read" or "unread";
an unread entry needs a note (the reason). A roster shop missing from the log is reported as "not attempted".
Exit code 1 when any shop is unread, not attempted, or (with --baseline) read in the first check but not now.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SHOPS_MD = Path(__file__).resolve().parent.parent / "shops.md"
ROSTER_HEADING = "## Shop roster"


def load_roster(text: str) -> list[dict]:
    """Rows of the table under '## Shop roster': | host | cats | how |. cats is 'all' or a comma list."""
    lines = text.splitlines()
    try:
        start = next(i for i, ln in enumerate(lines) if ln.strip().startswith(ROSTER_HEADING))
    except StopIteration:
        raise ValueError(f"shops.md has no '{ROSTER_HEADING}' section") from None
    rows = []
    for ln in lines[start + 1:]:
        if ln.startswith("## "):
            break
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if len(cells) < 3 or cells[0].lower() in ("host", "") or set(cells[0]) <= set("-: "):
            continue
        cats = {c.strip() for c in cells[1].split(",")}
        rows.append({"host": cells[0].lower(), "cats": cats, "how": cells[2]})
    if not rows:
        raise ValueError("the shop roster table is empty")
    return rows


def applies(row: dict, category: str | None) -> bool:
    return category is None or "all" in row["cats"] or category in row["cats"]


def check(roster: list[dict], log: list[dict], category: str | None = None, baseline: list[dict] | None = None) -> dict:
    """Return {read, unread: [(host, reason)], regressed: [host]}; every applicable roster shop lands in exactly one list."""
    seen = {e["host"].lower(): e for e in log}
    read, unread = [], []
    for row in roster:
        if not applies(row, category):
            continue
        entry = seen.get(row["host"])
        if entry is None:
            unread.append((row["host"], "not attempted"))
        elif entry.get("status") == "read":
            read.append(row["host"])
        else:
            unread.append((row["host"], (entry.get("note") or "").strip() or "no reason given"))
    regressed = []
    if baseline is not None:
        was = {e["host"].lower() for e in baseline if e.get("status") == "read"}
        regressed = sorted(was - set(read))
    return {"read": read, "unread": unread, "regressed": regressed}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--log", required=True, help="this run's read log (JSON list)")
    ap.add_argument("--baseline", help="the first check's read log: a re-check must read every shop it read")
    ap.add_argument("--category", help="hdd, monitor, phone, dock: skip roster shops that do not apply")
    ap.add_argument("--shops", default=str(SHOPS_MD), help="path to shops.md")
    a = ap.parse_args(argv)
    roster = load_roster(Path(a.shops).read_text(encoding="utf-8"))
    log = json.loads(Path(a.log).read_text(encoding="utf-8"))
    base = json.loads(Path(a.baseline).read_text(encoding="utf-8")) if a.baseline else None
    res = check(roster, log, a.category, base)
    print(f"READ ({len(res['read'])}): {', '.join(res['read']) or 'none'}")
    print(f"UNREAD ({len(res['unread'])}):")
    for host, why in res["unread"]:
        print(f"  {host}: {why}")
    if res["regressed"]:
        print(f"REGRESSED (read in the baseline, not now): {', '.join(res['regressed'])}")
    return 1 if res["unread"] or res["regressed"] else 0


if __name__ == "__main__":
    sys.exit(main())
