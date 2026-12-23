#!/usr/bin/env python3
"""Measured wall-clock durations of past Claude sessions, for grounding time estimates.

Reads the --limit (default 500) most recently modified session transcripts
(~/.claude*/projects/*/*.jsonl, or the dirs named by --root; 0 = all), takes the first and last event timestamp as wall time, and sums only the gaps
shorter than --idle minutes as active time (a gap longer than that is Joe away, not work).
The job text is the first queued brief or first user message, so a keyword search finds
comparable past jobs.

    python3 durations.py                      # summary over the newest sessions
    python3 durations.py --match "skill,todo" # only sessions whose job text has ALL keywords
    python3 durations.py --subs --list 10     # only sub-chat worktree sessions, list newest 10

Stdlib only so it runs on stock Python 3.9 (Mac) and Windows.
"""

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

DEFAULT_IDLE_MIN = 10
MIN_EVENTS = 6  # a session with a handful of events is a stub, not a job


def parse_ts(value):
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None


def job_text(obj):
    """Job brief text from one transcript event, or None."""
    if obj.get("type") == "queue-operation" and obj.get("operation") == "enqueue":
        content = obj.get("content")
        return content if isinstance(content, str) else None
    if obj.get("type") == "user":
        content = (obj.get("message") or {}).get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    return part.get("text")
    return None


DEFAULT_LIMIT = 500  # a full scan of 1700+ sub-chat dirs ran past 4 minutes


def read_session(path, idle_min):
    stamps = []
    job = None
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if not isinstance(obj, dict):
                continue
            ts = parse_ts(obj.get("timestamp") or "")
            if ts is not None:
                stamps.append(ts)
            if job is None:
                job = job_text(obj)
    if len(stamps) < MIN_EVENTS:
        return None
    stamps.sort()
    active = 0.0
    for prev, cur in zip(stamps, stamps[1:]):
        gap = (cur - prev).total_seconds()
        if gap <= idle_min * 60:
            active += gap
    return {
        "path": str(path),
        "start": stamps[0],
        "wall_min": (stamps[-1] - stamps[0]).total_seconds() / 60,
        "active_min": active / 60,
        "events": len(stamps),
        "job": re.sub(r"\s+", " ", job or "").strip(),
    }


def percentile(sorted_vals, p):
    if not sorted_vals:
        return 0.0
    idx = (len(sorted_vals) - 1) * p
    lo = int(idx)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (idx - lo)


def find_roots(explicit):
    if explicit:
        return [Path(r).expanduser() for r in explicit]
    home = Path.home()
    return sorted(p / "projects" for p in home.glob(".claude*") if (p / "projects").is_dir())


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", action="append", help="a projects/ dir (repeatable)")
    ap.add_argument("--match", help="comma list of keywords, ALL must appear in the job text")
    ap.add_argument("--subs", action="store_true", help="only sub-chat worktree sessions")
    ap.add_argument("--idle", type=float, default=DEFAULT_IDLE_MIN, help="idle gap cutoff, minutes")
    ap.add_argument("--limit", type=int, default=DEFAULT_LIMIT,
                    help="parse only the N most recently modified transcripts (0 = all; a full scan of a busy machine takes minutes)")
    ap.add_argument("--list", type=int, default=0, help="also list the N newest matching sessions")
    args = ap.parse_args(argv)

    keywords = [k.strip().lower() for k in (args.match or "").split(",") if k.strip()]
    rows = []
    candidates = []
    for root in find_roots(args.root):
        for path in root.glob("*/*.jsonl"):
            if args.subs and "worktrees-sub-" not in path.parent.name:
                continue
            try:
                candidates.append((path.stat().st_mtime, path))
            except OSError:
                continue
    candidates.sort(key=lambda c: c[0], reverse=True)
    if args.limit > 0:
        candidates = candidates[: args.limit]
    for _, path in candidates:
        row = read_session(path, args.idle)
        if row is None:
            continue
        text = row["job"].lower()
        if all(k in text for k in keywords):
            rows.append(row)

    if not rows:
        print("no matching sessions with measured durations")
        return 1

    for label, key in (("active", "active_min"), ("wall", "wall_min")):
        vals = sorted(r[key] for r in rows)
        print(
            f"{label:6} n={len(vals)} p25={percentile(vals, .25):.0f}m "
            f"median={percentile(vals, .5):.0f}m p75={percentile(vals, .75):.0f}m "
            f"p90={percentile(vals, .9):.0f}m max={vals[-1]:.0f}m"
        )
    if args.list:
        rows.sort(key=lambda r: r["start"], reverse=True)
        for r in rows[: args.list]:
            print(f"{r['start']:%Y-%m-%d} active={r['active_min']:.0f}m wall={r['wall_min']:.0f}m  {r['job'][:90]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
