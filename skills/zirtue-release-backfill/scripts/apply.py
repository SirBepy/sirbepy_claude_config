"""Apply pass for /zirtue-release-backfill (SKILL.md step 10). Writes only with --apply.

Usage:
    python -I apply.py --plan plan.json            # dry run: prints what would be PUT
    python -I apply.py --plan plan.json --apply    # write

plan.json, built from the approved gates:
    {"items": [{"id": 54109,
                "gate": "D" | "E" | null,
                "changes": [{"field_id": "...", "value_id": "..."}],
                "estimate": 1 | null}]}

Every item is re-fetched live right before its PUT, because the plan can be minutes old:
  - gate D moves to Complete only while the story is still Ready for deploy;
  - every item (gated or not) is skipped when QA bounced the story backward, and a Release is only
    written to a story that is in Ready for deploy right now (never with gate E);
  - gate E moves to Testing only while it is still Backlog / To Do / In Progress;
  - a story in Testing is never moved, a story QA bounced backward is never touched;
  - a story whose state no longer matches its gate is skipped whole (no Release either), since
    "any other state gets no Release this run";
  - custom_fields are always PUT as the full merged array, fills are insert-only, and an estimate
    is set only when empty. After the PUT the story is re-read and every field is checked.
Exit code is non-zero if any item failed verification or errored.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rb_lib as rb  # noqa: E402

GATE_RULES = {
    "D": ({rb.STATE_READY}, rb.STATE_COMPLETE),
    "E": (rb.EARLY_STATES, rb.STATE_TESTING),
}


def plan_item(story: dict, item: dict, history: List[dict], move_to_complete: bool = True) -> Dict[str, Any]:
    """Decide, from a fresh story, what to PUT for one plan item. Pure: no network."""
    sid = item["id"]
    gate = item.get("gate")
    state = story["workflow_state_id"]
    result: Dict[str, Any] = {"id": sid, "gate": gate, "action": "skip", "reason": None, "payload": None}

    if state in rb.TERMINAL_STATES:
        result["reason"] = "already terminal"
        return result
    if gate is not None and gate not in GATE_RULES:
        result["reason"] = f"unknown gate {gate!r}"
        return result
    if gate is not None:
        allowed, _ = GATE_RULES[gate]
        if state not in allowed:
            result["reason"] = f"state changed since the report (now {state}), gate {gate} needs {sorted(allowed)}"
            return result
    # Rejection applies to every item, gated or not: a bounced ticket gets no Release, fill or move.
    rej = rb.rejection(history)
    if rej:
        result["reason"] = f"rejected by {rej['actor']} at {rej['at']}"
        return result
    if gate == "D" and not move_to_complete:
        gate = None  # the dev's opt-out: fills still apply, the move does not
        result["gate"] = None

    changes = item.get("changes", [])
    if any("field_id" not in c or "value_id" not in c for c in changes):
        result["reason"] = "malformed change (needs field_id and value_id)"
        return result
    # Only a ticket sitting in Ready for deploy right now gets a Release (Gate A); gate E tickets and
    # every other state get none this run.
    if state != rb.STATE_READY or gate == "E":
        changes = [c for c in changes if c["field_id"] != rb.RELEASE_FIELD]
    merged, applied = rb.merge_custom_fields(story.get("custom_fields", []), changes)
    payload: Dict[str, Any] = {}
    if applied:
        # Always the whole merged array: PUT replaces, it never merges.
        payload["custom_fields"] = merged
    if item.get("estimate") is not None and story.get("estimate") is None:
        payload["estimate"] = item["estimate"]
    if gate is not None:
        payload["workflow_state_id"] = GATE_RULES[gate][1]
    if not payload:
        result["reason"] = "nothing to change"
        return result

    result.update(action="put", payload=payload, applied_changes=applied)
    return result


def verify(before: dict, after: dict, decision: Dict[str, Any]) -> List[str]:
    """Problems found by comparing the story before and after its PUT; empty means clean."""
    problems = []
    payload = decision["payload"]
    changed = {c["field_id"]: c["value_id"] for c in decision.get("applied_changes", [])}
    after_cf = {cf["field_id"]: cf.get("value_id") for cf in after.get("custom_fields", [])}
    for cf in before.get("custom_fields", []):
        fid = cf["field_id"]
        if fid not in after_cf:
            problems.append(f"field {fid} lost")
        elif fid not in changed and after_cf[fid] != cf.get("value_id"):
            problems.append(f"field {fid} changed from {cf.get('value_id')} to {after_cf[fid]}")
    for fid, vid in changed.items():
        if after_cf.get(fid) != vid:
            problems.append(f"field {fid} is {after_cf.get(fid)}, expected {vid}")
    if "workflow_state_id" in payload and after.get("workflow_state_id") != payload["workflow_state_id"]:
        problems.append(f"state is {after.get('workflow_state_id')}, expected {payload['workflow_state_id']}")
    if "workflow_state_id" not in payload and after.get("workflow_state_id") != before.get("workflow_state_id"):
        problems.append("state moved without a gate")
    if "estimate" in payload and after.get("estimate") != payload["estimate"]:
        problems.append(f"estimate is {after.get('estimate')}, expected {payload['estimate']}")
    return problems


def run(client: "rb.Shortcut", plan: dict, apply: bool, move_to_complete: bool = True) -> List[Dict[str, Any]]:
    report = []
    for item in plan["items"]:
        sid = item["id"]
        decision: Dict[str, Any] = {}
        try:
            before = client.get(f"/stories/{sid}")
            history = client.get(f"/stories/{sid}/history")
            decision = plan_item(before, item, history, move_to_complete)
            if decision["action"] == "put":
                if apply:
                    client.put(f"/stories/{sid}", decision["payload"])
                    # The write landed from here on; a failed re-read must not hide that in the report.
                    decision["written"] = True
                    problems = verify(before, client.get(f"/stories/{sid}"), decision)
                    decision["verified"] = not problems
                    decision["problems"] = problems
                else:
                    decision["dry_run"] = True
        except rb.NotFound:
            decision = {"id": sid, "action": "skip", "reason": "story not found"}
        except rb.ApiError as e:
            decision = {"id": sid, "action": "error", "reason": str(e), "written": decision.get("written", False)}
        report.append(decision)
    return report


def main(argv: Optional[List[str]] = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--no-complete", action="store_true", help="the dev's opt-out: never move to Complete")
    args = ap.parse_args(argv)

    plan = json.loads(Path(args.plan).read_text(encoding="utf-8-sig"))
    client = rb.Shortcut(rb.load_token())
    report = run(client, plan, args.apply, move_to_complete=not args.no_complete)
    json.dump(report, sys.stdout, indent=2)
    sys.stdout.write("\n")
    bad = [r for r in report if r["action"] == "error" or r.get("verified") is False]
    if bad:
        sys.exit(f"{len(bad)} item(s) failed: {[r['id'] for r in bad]}")


if __name__ == "__main__":
    main()
