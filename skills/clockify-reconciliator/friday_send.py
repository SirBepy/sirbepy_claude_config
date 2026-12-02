#!/usr/bin/env python3
"""Friday HubStaff-screenshot run: message texts, opener rotation and the run-result handshake.

The Friday 15:30 run (SKILL.md "Friday run") records its outcome here, and the 16:00 send job
asks this script whether a fresh screenshot exists before anything goes out. Everything the two
jobs must agree on lives in this one file so a sleepy session cannot reinterpret it.

Subcommands (all print one JSON object on stdout; exit 1 plus a one-line `reason` on a refusal):
  settings                       the friday.json settings
  messages [--date D] [--commit] the text each recipient gets. Without --commit nothing is
                                 written, so a dry run never uses up an opener. --commit advances
                                 the rotation cursor and is run only after a real send.
  record --date D --status ok|failed [--png P] [--hours H] [--reason R]
                                 writes the Friday run's result for the 16:00 job
  verify-png --png P [--date D]  exit 0 only when P is the right week's file (Mon-Sun name), written
                                 today and big enough to be a loaded grid; writes nothing
  check-ready [--date D]         the send-time gate: exit 0 only when the run recorded ok (after its
                                 hand-off) and that run's PNG still passes verify-png
  dry-run [--date D]             messages + readiness, no writes

State (machine-local, gitignored): .friday/opener-state.json (rotation cursor) and
.friday/<date>.json (run result).

Environment: CLOCKIFY_SKILL_DIR overrides the skill folder (tests only).
"""
import argparse
import datetime
import json
import os
import random
import re
import sys
from pathlib import Path

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# hs_weekshot.cjs itself warns below this size: a loaded weekly grid is always bigger.
MIN_PNG_BYTES = 50 * 1024


def skill_dir() -> Path:
    return Path(os.environ.get("CLOCKIFY_SKILL_DIR") or Path(__file__).resolve().parent)


def state_dir() -> Path:
    return skill_dir() / ".friday"


def today() -> str:
    try:
        from zoneinfo import ZoneInfo
        return datetime.datetime.now(ZoneInfo("Europe/Zagreb")).strftime("%Y-%m-%d")
    except Exception:
        # No tzdata on some Windows Pythons: the machine is in the dev's timezone anyway.
        return datetime.date.today().strftime("%Y-%m-%d")


class Refusal(Exception):
    pass


def parse_date(value: str) -> datetime.date:
    if not DATE_RE.match(value or ""):
        raise Refusal(f"bad date {value!r}, want YYYY-MM-DD")
    return datetime.date.fromisoformat(value)


def load_settings() -> dict:
    try:
        settings = json.loads((skill_dir() / "friday.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise Refusal(f"friday.json unreadable: {e}")
    # The repo is public, so chat addresses and a test target live in the gitignored friday.local.json:
    # {"addresses": {"kristina": "...", "hrvoje": "..."}, "send": {...optional override...}}.
    try:
        local = json.loads((skill_dir() / "friday.local.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return settings
    for r in settings["recipients"]:
        r["address"] = local.get("addresses", {}).get(r["key"], r.get("address"))
    if isinstance(local.get("send"), dict):
        settings["send"] = {**settings["send"], **local["send"]}
    return settings


def load_pool() -> list:
    try:
        lines = (skill_dir() / "openers.txt").read_text(encoding="utf-8").splitlines()
    except OSError as e:
        raise Refusal(f"openers.txt unreadable: {e}")
    pool = []
    for line in lines:
        line = line.strip()
        if line and line not in pool:
            pool.append(line)
    if not pool:
        raise Refusal("openers.txt has no openers")
    return pool


def load_state() -> dict:
    # A missing or corrupt cursor means a fresh cycle: at worst one early repeat, never a failed send.
    try:
        data = json.loads((state_dir() / "opener-state.json").read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("used"), list):
            return {"used": [u for u in data["used"] if isinstance(u, str)], "last": data.get("last")}
    except (OSError, ValueError):
        pass
    return {"used": [], "last": None}


def pick_opener(pool: list, state: dict, date: str) -> str:
    """The next opener. Pure: the same date and state always give the same answer, so a dry run
    shows exactly what the real send will use."""
    unused = [o for o in pool if o not in state["used"]] or list(pool)
    # `last` is in `used` mid-cycle, so it is a candidate only at the start of a new cycle,
    # where dropping it keeps the final opener of the old cycle from opening the new one.
    if state["last"] in unused and len(unused) > 1:
        unused.remove(state["last"])
    return random.Random(date).choice(sorted(unused))


def commit_opener(pool: list, state: dict, opener: str) -> dict:
    # Openers dropped from the pool since they were used no longer count toward the cycle.
    used = [u for u in state["used"] if u in pool and u != opener] + [opener]
    if len(used) >= len(pool):
        used = []  # cycle complete: the next pick starts over, minus `last`
    new = {"used": used, "last": opener}
    state_dir().mkdir(parents=True, exist_ok=True)
    (state_dir() / "opener-state.json").write_text(json.dumps(new, ensure_ascii=False, indent=1), encoding="utf-8")
    return new


def week_of(date: datetime.date):
    mon = date - datetime.timedelta(days=date.weekday())
    return mon, mon + datetime.timedelta(days=6)


def build_messages(date: str, commit: bool) -> dict:
    d = parse_date(date)
    settings = load_settings()
    pool = load_pool()
    state = load_state()
    opener = pick_opener(pool, state, date)
    out = []
    for r in settings["recipients"]:
        text = opener if r["text"] == "rotating" else r["text"]
        out.append({"key": r["key"], "name": r["name"], "address": r.get("address"), "text": text})
    if commit:
        commit_opener(pool, state, opener)
    mon, sun = week_of(d)
    return {"date": date, "week": f"{mon}..{sun}", "committed": commit, "messages": out}


def result_path(date: str) -> Path:
    return state_dir() / f"{date}.json"


def record(date: str, status: str, png, hours, reason) -> dict:
    parse_date(date)
    if status not in ("ok", "failed"):
        raise Refusal("status must be ok or failed")
    if status == "ok" and not png:
        raise Refusal("status ok needs --png")
    data = {
        "status": status,
        "png": png,
        "hours": hours,
        "reason": reason,
        "recorded_at": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    state_dir().mkdir(parents=True, exist_ok=True)
    result_path(date).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return data


def validate_png(date: str, png_path: str, hours=None) -> dict:
    """The screenshot is this week's Mon-Sun file, written today, and big enough to be a loaded grid."""
    d = parse_date(date)
    png = Path(png_path or "")
    mon, sun = week_of(d)
    if png.name != f"hubstaff-weekly-{mon}_to_{sun}.png":
        raise Refusal(f"screenshot {png.name!r} is not this week's file (want hubstaff-weekly-{mon}_to_{sun}.png)")
    try:
        st = png.stat()
    except OSError:
        raise Refusal(f"screenshot {png} is missing")
    if datetime.date.fromtimestamp(st.st_mtime).isoformat() != date:
        raise Refusal(f"screenshot {png.name} was not written on {date}: stale file")
    if st.st_size < MIN_PNG_BYTES:
        raise Refusal(f"screenshot {png.name} is only {st.st_size} bytes: the grid probably did not load")
    return {"ready": True, "png": str(png), "bytes": st.st_size, "hours": hours}


def check_ready(date: str) -> dict:
    """The send-time gate: the run recorded ok (which friday.md does only AFTER the hand-off was
    accepted) and its screenshot still validates."""
    parse_date(date)
    try:
        rec = json.loads(result_path(date).read_text(encoding="utf-8"))
    except OSError:
        raise Refusal(f"no Friday run result for {date}: the {load_settings()['run_time']} run did not record one")
    except ValueError:
        raise Refusal(f"Friday run result for {date} is unreadable")
    if rec.get("status") != "ok":
        raise Refusal(f"the Friday run failed: {rec.get('reason') or 'no reason recorded'}")
    return validate_png(date, rec.get("png"), rec.get("hours"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("settings")
    m = sub.add_parser("messages")
    m.add_argument("--date")
    m.add_argument("--commit", action="store_true")
    r = sub.add_parser("record")
    r.add_argument("--date", required=True)
    r.add_argument("--status", required=True)
    r.add_argument("--png")
    r.add_argument("--hours")
    r.add_argument("--reason")
    c = sub.add_parser("check-ready")
    c.add_argument("--date")
    v = sub.add_parser("verify-png")
    v.add_argument("--date")
    v.add_argument("--png", required=True)
    dr = sub.add_parser("dry-run")
    dr.add_argument("--date")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "settings":
            out = load_settings()
        elif a.cmd == "messages":
            out = build_messages(a.date or today(), a.commit)
        elif a.cmd == "record":
            out = record(a.date, a.status, a.png, a.hours, a.reason)
        elif a.cmd == "check-ready":
            out = check_ready(a.date or today())
        elif a.cmd == "verify-png":
            out = validate_png(a.date or today(), a.png)
        else:
            date = a.date or today()
            out = {"messages": build_messages(date, False)}
            try:
                out["ready"] = check_ready(date)
            except Refusal as e:
                out["ready"] = {"ready": False, "reason": str(e)}
    except Refusal as e:
        print(json.dumps({"ok": False, "reason": str(e)}, ensure_ascii=False))
        return 1
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
