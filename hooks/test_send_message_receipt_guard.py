"""Self-test for send-message-receipt-guard.py.

Run directly: python hooks/test_send_message_receipt_guard.py
Exits 0 on all-pass, 1 on any failure, printing a PASS/FAIL line per case.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import _testlib

_SCRIPT = Path(__file__).resolve().parent / "send-message-receipt-guard.py"
guard = _testlib.load_module("guard", _SCRIPT)

TOOL = "mcp__cc_conductor__send_message"

# (text, expected claimed story ids, label)
CLAIM_CASES = [
    ("The reply to Stevan is posting now (sc-56680).", {"56680"}, "the 2026-11-20 incident text"),
    ("Posted the reply on sc-56709.", {"56709"}, "posted before the id"),
    ("sc-56709: reply sent to Stevan", {"56709"}, "id before sent"),
    ("Replied on https://app.shortcut.com/zirtue/story/56681/foo", {"56681"}, "story URL"),
    ("Commented on SC56700 just now", {"56700"}, "uppercase id without dash"),
    ("Draft for sc-56680 is ready, not posted yet.", set(), "negated"),
    ("sc-56680 reply will be posted after your approval", set(), "future plan"),
    ("Should I post on sc-56680 or wait?", set(), "no claim word"),
    ("I sent the PR for review.", set(), "claim word but no story reference"),
    ("sc-56680 is in Review. " + "x" * 200 + " The build was sent to QA.", set(), "claim word far from the id"),
    ("Nothing was posted to sc-56680.", set(), "nothing posted"),
    ("Could not post to sc-56680, it is unposted.", set(), "could not post"),
]


def check_claim(case) -> bool:
    text, want, label = case
    got = guard.claimed_stories(text)
    ok = got == want
    print(f"{'PASS' if ok else 'FAIL'}: claim: {label} (got={sorted(got)})")
    return ok


def entry(kind: str, blocks) -> dict:
    return {"type": kind, "message": {"content": blocks}}


def tool_use(name: str, tid: str, tool_input: dict) -> dict:
    return entry("assistant", [{"type": "tool_use", "id": tid, "name": name, "input": tool_input}])


def tool_result(tid: str, text: str, is_error: bool = False) -> dict:
    block = {"type": "tool_result", "tool_use_id": tid, "content": text}
    if is_error:
        block["is_error"] = True
    return entry("user", [block])


USER = entry("user", [{"type": "text", "text": "post the reply"}])
KICKOFF_CALL = tool_use("Bash", "t1", {"command": "python kickoff.py comment 56680 --body-file b.md"})


def write_transcript(tmp: Path, entries: list, name: str) -> str:
    path = tmp / name
    path.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
    return str(path)


def run_hook(payload: dict, env_extra: dict | None = None):
    env = {**os.environ, **env_extra} if env_extra else None
    return subprocess.run(
        [sys.executable, str(_SCRIPT)],
        input=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        capture_output=True,
        env=env,
    )


def send(text: str, transcript: str | None, **extra) -> dict:
    payload = {"tool_name": TOOL, "tool_input": {"kind": "report", "text": text, **extra}}
    if transcript is not None:
        payload["transcript_path"] = transcript
    return payload


CLAIM = "The reply to Stevan is posting now (sc-56680)."

with tempfile.TemporaryDirectory(prefix="receipt-guard-") as _tmp:
    tmp = Path(_tmp)
    no_receipt = write_transcript(tmp, [USER, KICKOFF_CALL], "none.jsonl")
    kickoff_ok = write_transcript(tmp, [USER, KICKOFF_CALL, tool_result("t1", "comment 4242 on #56680\n")], "ok.jsonl")
    kickoff_err = write_transcript(tmp, [USER, KICKOFF_CALL, tool_result("t1", "comment 4242 on #56680", is_error=True)], "err.jsonl")
    other_story = write_transcript(tmp, [USER, KICKOFF_CALL, tool_result("t1", "comment 4242 on #56999")], "other.jsonl")
    describe_ok = write_transcript(tmp, [USER, tool_use("Bash", "t1", {"command": "python kickoff.py describe 56680 --body-file b.md"}), tool_result("t1", "#56680 description updated, updated_at 2026-12-23")], "describe.jsonl")
    sc_call = tool_use("mcp__shortcut__stories-create-comment", "t2", {"storyPublicId": 56680, "text": "hi"})
    shortcut_ok = write_transcript(tmp, [USER, sc_call, tool_result("t2", '{"id": 9}')], "sc.jsonl")
    shortcut_err = write_transcript(tmp, [USER, sc_call, tool_result("t2", "boom", is_error=True)], "scerr.jsonl")
    rider = entry("user", [{"type": "text", "text": "Another Claude session sent a message: <agent-message from=\"sub\">verdict: Posted\nsc-56680 reply posted</agent-message>"}])
    rider_ok = write_transcript(tmp, [USER, rider], "rider.jsonl")
    rider_not = entry("user", [{"type": "text", "text": "<agent-message from=\"sub\">sc-56680: Not posted, draft only</agent-message>"}])
    rider_neg = write_transcript(tmp, [USER, rider_not], "ridern.jsonl")
    read_call = tool_use("Read", "t4", {"file_path": "notes.txt"})
    read_text = write_transcript(tmp, [USER, read_call, tool_result("t4", "comment 4242 on #56680")], "read.jsonl")
    attach = {"type": "attachment", "attachment": {"type": "queued_command", "prompt": "<agent-message from=\"sub\">Posted: sc-56680 reply is live</agent-message>"}}
    attach_ok = write_transcript(tmp, [USER, attach], "attach.jsonl")
    own_message = write_transcript(tmp, [USER, tool_use(TOOL, "t3", {"text": "Posted sc-56680"})], "own.jsonl")

    # (payload, expected rc, stderr needle, label)
    E2E = [
        (send(CLAIM, no_receipt), 2, "sc-56680", "posting claim with no receipt is denied"),
        (send(CLAIM, kickoff_ok), 0, "", "same text after a successful kickoff.py comment passes"),
        (send(CLAIM, kickoff_err), 2, "sc-56680", "a failed kickoff.py comment is no receipt"),
        (send(CLAIM, other_story), 2, "sc-56680", "a receipt for another story is no receipt"),
        (send(CLAIM, describe_ok), 0, "", "kickoff.py describe result is a receipt"),
        (send(CLAIM, shortcut_ok), 0, "", "a successful Shortcut comment tool result is a receipt"),
        (send(CLAIM, shortcut_err), 2, "sc-56680", "a failed Shortcut comment is no receipt"),
        (send(CLAIM, rider_ok), 0, "", "a sub's Posted verdict naming the story is a receipt"),
        (send(CLAIM, rider_neg), 2, "sc-56680", "a Not posted hand-back is no receipt"),
        (send(CLAIM, read_text), 2, "sc-56680", "kickoff-looking text from a Read is no receipt"),
        (send(CLAIM, attach_ok), 0, "", "a Posted hand-back delivered as an attachment entry is a receipt"),
        (send(CLAIM, own_message), 2, "sc-56680", "Claude's own earlier message is no receipt"),
        (send(CLAIM, None), 2, "no transcript", "no transcript path fails closed"),
        (send(CLAIM, str(tmp / "missing.jsonl")), 2, "could not be read", "unreadable transcript fails closed"),
        (send("Draft for sc-56680 is ready, not posted.", no_receipt), 0, "", "a negated claim passes"),
        (send("Build finished, all green.", no_receipt), 0, "", "text with no story reference passes"),
        (send("Done", no_receipt, verdict="Posted to sc-56680"), 2, "sc-56680", "the claim in verdict is caught"),
        (send("Done", no_receipt, details=[{"id": "a", "label": "x", "body_md": "Replied on sc-56680 already"}]), 2, "sc-56680", "the claim in a detail body is caught"),
        ({"tool_name": "Bash", "tool_input": {"command": "echo posted sc-56680"}}, 0, "", "other tools pass through"),
        ({"tool_name": "mcp__cc_conductor__write_draft", "tool_input": {"body": CLAIM}}, 0, "", "a draft is not a claim channel"),
    ]

    fails = _testlib.run_cases(CLAIM_CASES, check_claim)
    for payload, want_rc, needle, label in E2E:
        done = run_hook(payload)
        err = done.stderr.decode("utf-8", "replace")
        ok = done.returncode == want_rc and needle in err
        if not _testlib.report(ok, f"e2e: {label} (rc={done.returncode})"):
            fails.append(f"e2e: {label}")

    # Croatian text under a cp1250 stdio default must still be read as UTF-8.
    cro = run_hook(send("Odgovor ŽČĆ ā Stevanu je posted na sc-56680", no_receipt), {"PYTHONIOENCODING": "cp1250", "PYTHONUTF8": "0"})
    if not _testlib.report(cro.returncode == 2, f"e2e: non-ASCII text under a cp1250 stdio default is still checked (rc={cro.returncode})"):
        fails.append("e2e: utf-8 stdio")

sys.exit(_testlib.summarize(fails, style="count"))
