"""Self-test for _broker_calls.py and the guards that read it (pc-1375 G1).

Run directly: python hooks/test_broker_calls.py
Exits 0 on all-pass, 1 on any failure, printing a PASS/FAIL line per case.

A write through the Conductor token broker (the `mcp__cc_conductor__api_write` tool, or the
`scripts/cc-api/cc_api.py|cc_api.mjs` command) carries no URL, so the guards that matched the
command string never saw it. These cases hold that each guard now judges a broker write the
way it judges the curl twin, that the old command-string path still works, and that a read
(`api_read`, a GET) is never blocked. Verifier transcripts and the subprocess runner come from
test_outbound_verify_guard.py.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import _testlib
import _outbound_window
import _broker_calls as bc
import test_outbound_verify_guard as ov

HOOKS = Path(__file__).resolve().parent
create_guard = _testlib.load_module("sc_create", HOOKS / "shortcut-create-guard.py")
lin_create = _testlib.load_module("lin_create", HOOKS / "linear-create-guard.py")
lin_update = _testlib.load_module("lin_update", HOOKS / "linear-update-guard.py")
raw_guard = _testlib.load_module("raw_write", HOOKS / "shortcut-raw-write-guard.py")

WRITE = bc.BROKER_WRITE_TOOL
READ = "mcp__cc_conductor__api_read"
CLAIM, OTHER, TITLE = ov.CLAIM, ov.OTHER, ov.TITLE
CC = "python C:/Users/tecno/Desktop/Projects/claude_conductor/scripts/cc-api/cc_api.py"
CCNODE = "node C:/Users/tecno/Desktop/Projects/claude_conductor/scripts/cc-api/cc_api.mjs"
# Assembled so a literal mutation name in this file never matches a guard that reads command text.
COMMENT_MUT = "comment" + "Create"
ISSUE_MUT = "issue" + "Create"
UPDATE_MUT = "issue" + "Update"
fails: list = []


def expect(label: str, ok: bool) -> None:
    if not _testlib.report(ok, label):
        fails.append(label)


def sc_comment(text: str = CLAIM, method: str = "POST") -> dict:
    return {"service": "shortcut", "method": method, "path": "/api/v3/stories/12/comments", "body": {"text": text}}


def lin(mutation: str, variables: dict) -> dict:
    return {"service": "linear", "body": {"query": f"mutation($i: X!) {{ {mutation}(input: $i) {{ success }} }}", "variables": {"i": variables}}}


LIN_COMMENT = lin(COMMENT_MUT, {"issueId": "abc", "body": CLAIM})
LIN_CREATE = lin(ISSUE_MUT, {"teamId": "t", "title": TITLE, "description": CLAIM})
LIN_UPDATE_TEXT = lin(UPDATE_MUT, {"description": CLAIM})
LIN_UPDATE_STATE = lin(UPDATE_MUT, {"stateId": "s"})
SC_CREATE = {"service": "shortcut", "method": "POST", "path": "/api/v3/stories", "body": {"name": TITLE, "description": CLAIM}}


def cmd(service: str, path: str, flags: str = "") -> dict:
    return {"command": f"{CC} {service} {path} {flags}".strip()}


def hook(tool_name: str, tool_input: dict, entries=None, env=None) -> int:
    return ov.run_hook(tool_input, [] if entries is None else entries, env, tool_name=tool_name)


# --- the parser -----------------------------------------------------------------------------

def parsed(tool_name, tool_input):
    return bc.calls_of(tool_name, tool_input, None)


calls = parsed(WRITE, sc_comment())
expect("api_write is one call with its service, method, path and body",
       calls == [bc.BrokerCall("shortcut", "POST", "/api/v3/stories/12/comments", {"text": CLAIM}, False)])
expect("api_read is never a call", parsed(READ, {"service": "shortcut", "path": "/api/v3/stories/12"}) == [])
expect("a string body holding JSON is parsed", parsed(WRITE, {**sc_comment(), "body": json.dumps({"text": CLAIM})})[0].body == {"text": CLAIM})
expect("Linear defaults to POST and /graphql", parsed(WRITE, {"service": "linear", "body": {"query": "x"}})[0][1:3] == ("POST", "/graphql"))
expect("a non-dict tool_input is no call", parsed(WRITE, None) == [] and parsed("Bash", None) == [])

CMD_CASES = [
    (f"{CC} shortcut /api/v3/stories/12/comments -X POST -d '{{\"text\": \"hi\"}}'", True, ("shortcut", "POST", "/api/v3/stories/12/comments", {"text": "hi"}), "cc_api.py with -X and -d"),
    (f"{CCNODE} shortcut /api/v3/stories/12/comments -X POST -d '{{\"text\": \"hi\"}}'", True, ("shortcut", "POST", "/api/v3/stories/12/comments", {"text": "hi"}), "cc_api.mjs"),
    (f"{CC} shortcut /api/v3/stories/12/comments -XPOST -d'{{\"text\": \"hi\"}}'", True, ("shortcut", "POST", "/api/v3/stories/12/comments", {"text": "hi"}), "attached -XPOST and -d values"),
    (f"{CC} shortcut /api/v3/stories/12/comments --method=POST --data '{{\"text\": \"hi\"}}'", True, ("shortcut", "POST", "/api/v3/stories/12/comments", {"text": "hi"}), "long flags"),
    (f"{CC} shortcut /api/v3/stories/12/comments --meth POST --da '{{\"text\": \"hi\"}}'", True, ("shortcut", "POST", "/api/v3/stories/12/comments", {"text": "hi"}), "argparse abbreviations of the long flags"),
    (f"{CC} shortcut /api/v3/stories/12/comments -o out.json -X POST -d '{{\"text\": \"hi\"}}'", True, ("shortcut", "POST", "/api/v3/stories/12/comments", {"text": "hi"}), "-o before the verb"),
    (f"{CC} shortcut /api/v3/stories/12", True, ("shortcut", "GET", "/api/v3/stories/12", None), "a bare read is a GET"),
    (f"{CC} shortcut /api/v3/stories/12/comments -d '{{\"text\": \"hi\"}}'", True, ("shortcut", "POST", "/api/v3/stories/12/comments", {"text": "hi"}), "a body with no verb is judged as a write"),
    (f"echo \"{CC} shortcut /api/v3/stories -X POST -d '{{}}'\"", False, None, "echo of a cc_api write is prose"),
    (f"echo \"$({CC} shortcut /api/v3/stories -X POST -d '{{}}')\"", True, ("shortcut", "POST", "/api/v3/stories", {}), "a substitution inside echo still runs"),
    (f"bash -c \"{CC} shortcut /api/v3/stories -X POST -d '{{}}'\"", True, ("shortcut", "POST", "/api/v3/stories", {}), "inside bash -c"),
    ("grep -rn cc_api src/ | head", False, None, "cc_api as a grep pattern is no call"),
    (f"{CC} shortcut", False, None, "no path is no call"),
]
for command, expected, shape, label in CMD_CASES:
    got = bc.from_command(command, True)
    ok = bool(got) == expected and (not expected or tuple(got[0][:4]) == shape)
    expect(f"cc_api parse: {label}", ok)
ps = bc.from_command(f"{CC} linear /graphql -d '{{\"query\": \"query {{ me {{ id }} }}\"}}'", False)
expect("cc_api parse: PowerShell, a Linear call defaults to POST", len(ps) == 1 and ps[0].service == "linear" and ps[0].method == "POST")
with tempfile.TemporaryDirectory() as tmp:
    body = Path(tmp) / "b.json"
    body.write_text(json.dumps({"text": CLAIM}), encoding="utf-8")
    got = bc.from_command(f"{CC} shortcut /api/v3/stories/12/comments -X POST -d @b.json", True, tmp)
    expect("cc_api parse: -d @file reads the file, relative to the cwd", len(got) == 1 and got[0].body == {"text": CLAIM})
    got = bc.from_command(f"{CC} shortcut /api/v3/stories/12/comments -X POST -d @missing.json", True, tmp)
    expect("cc_api parse: a missing -d file is marked unreadable", len(got) == 1 and got[0].body_unreadable)

# --- outbound-verify-guard: the 3-verifier gate on broker writes ----------------------------

expect("api_write Shortcut comment, no verifier: DENIED", hook(WRITE, sc_comment(), []) == 2)
expect("api_write Shortcut comment, 3 PASS: allowed", hook(WRITE, sc_comment(), ov.three_inline(CLAIM)) == 0)
expect("api_write Shortcut comment, another text verified: DENIED", hook(WRITE, sc_comment(), ov.three_inline(OTHER)) == 2)
expect("api_write Shortcut comment, one FAIL: DENIED", hook(WRITE, sc_comment(), ov.three_inline(CLAIM, ("PASS", "PASS", "FAIL"))) == 2)
expect("api_write Shortcut comment, 2 PASS: DENIED", hook(WRITE, sc_comment(), ov.three_inline(CLAIM, ("PASS", "PASS"))) == 2)
expect("api_write Shortcut comment with the text in a string body: DENIED", hook(WRITE, {**sc_comment(), "body": json.dumps({"text": CLAIM})}, []) == 2)
expect("api_write Shortcut comment, bypass env: allowed", hook(WRITE, sc_comment(), [], {"CLAUDE_OUTBOUND_VERIFY_BYPASS": "1"}) == 0)
expect("api_write Shortcut comment with no text at all: DENIED", hook(WRITE, {**sc_comment(), "body": {}}, []) == 2)
expect("api_write Shortcut story create, no verifier: DENIED", hook(WRITE, SC_CREATE, []) == 2)
expect("api_write Shortcut story create, title and body verified: allowed", hook(WRITE, SC_CREATE, ov.three_inline(TITLE + "\n" + CLAIM)) == 0)
expect("api_write Shortcut text rewrite (PUT), no verifier: DENIED",
       hook(WRITE, {"service": "shortcut", "method": "PUT", "path": "/api/v3/stories/12", "body": {"description": CLAIM}}, []) == 2)
expect("api_write Shortcut state move stays ungated",
       hook(WRITE, {"service": "shortcut", "method": "PUT", "path": "/api/v3/stories/12", "body": {"workflow_state_id": 500000011}}, []) == 0)
expect("api_write Shortcut DELETE stays ungated", hook(WRITE, {"service": "shortcut", "method": "DELETE", "path": "/api/v3/stories/12"}, []) == 0)
expect("api_write Shortcut bulk PUT of states stays ungated",
       hook(WRITE, {"service": "shortcut", "method": "PUT", "path": "/api/v3/stories/bulk", "body": {"story_ids": [1], "workflow_state_id": 500000011}}, []) == 0)
expect("api_write Shortcut bulk POST (a create), no verifier: DENIED",
       hook(WRITE, {"service": "shortcut", "method": "POST", "path": "/api/v3/stories/bulk", "body": {"stories": [{"name": TITLE}]}}, []) == 2)
expect("api_write Shortcut search POST stays ungated",
       hook(WRITE, {"service": "shortcut", "method": "POST", "path": "/api/v3/search/stories", "body": {"query": CLAIM}}, []) == 0)
expect("api_write Linear comment, no verifier: DENIED", hook(WRITE, LIN_COMMENT, []) == 2)
expect("api_write Linear comment, 3 PASS: allowed", hook(WRITE, LIN_COMMENT, ov.three_inline(CLAIM)) == 0)
expect("api_write Linear comment, another text verified: DENIED", hook(WRITE, LIN_COMMENT, ov.three_inline(OTHER)) == 2)
expect("api_write Linear issue create, no verifier: DENIED", hook(WRITE, LIN_CREATE, []) == 2)
expect("api_write Linear issue create, verified: allowed", hook(WRITE, LIN_CREATE, ov.three_inline(TITLE + "\n" + CLAIM)) == 0)
expect("api_write Linear text update, no verifier: DENIED", hook(WRITE, LIN_UPDATE_TEXT, []) == 2)
expect("api_write Linear state-only update stays ungated", hook(WRITE, LIN_UPDATE_STATE, []) == 0)
expect("api_write Linear query (a read by POST) stays ungated",
       hook(WRITE, {"service": "linear", "body": {"query": "query { issues { nodes { id } } }"}}, []) == 0)
expect("api_write to another service has no prose gate",
       hook(WRITE, {"service": "trello", "method": "POST", "path": "/1/cards/5/actions/comments", "body": {"text": CLAIM}}, []) == 0)
expect("api_read is never blocked, even carrying prose-shaped text",
       hook(READ, {"service": "shortcut", "method": "POST", "path": "/api/v3/stories/12/comments", "body": {"text": CLAIM}}, []) == 0)
expect("api_read of Linear is never blocked", hook(READ, {"service": "linear", "body": LIN_COMMENT["body"]}, []) == 0)

CC_COMMENT = cmd("shortcut", "/api/v3/stories/12/comments", f"-X POST -d '{json.dumps({'text': CLAIM})}'")
expect("cc_api Shortcut comment, no verifier: DENIED", hook("Bash", CC_COMMENT, []) == 2)
expect("cc_api Shortcut comment, 3 PASS: allowed", hook("Bash", CC_COMMENT, ov.three_inline(CLAIM)) == 0)
expect("cc_api Shortcut comment, another text verified: DENIED", hook("Bash", CC_COMMENT, ov.three_inline(OTHER)) == 2)
expect("cc_api from PowerShell, no verifier: DENIED", hook("PowerShell", CC_COMMENT, []) == 2)
expect("cc_api from PowerShell, 3 PASS: allowed", hook("PowerShell", CC_COMMENT, ov.three_inline(CLAIM)) == 0)
expect("cc_api.mjs Shortcut comment, no verifier: DENIED", hook("Bash", {"command": CC_COMMENT["command"].replace(CC, CCNODE)}, []) == 2)
expect("cc_api Linear comment, no verifier: DENIED",
       hook("Bash", {"command": f"{CC} linear /graphql -d '{json.dumps(LIN_COMMENT['body'])}'"}, []) == 2)
expect("cc_api Linear comment, verified: allowed",
       hook("Bash", {"command": f"{CC} linear /graphql -d '{json.dumps(LIN_COMMENT['body'])}'"}, ov.three_inline(CLAIM)) == 0)
expect("cc_api GET read is never blocked", hook("Bash", cmd("shortcut", "/api/v3/stories/12"), []) == 0)
expect("cc_api Shortcut search POST is never blocked",
       hook("Bash", cmd("shortcut", "/api/v3/search/stories", "-X POST -d '{\"query\": \"x\"}'"), []) == 0)
expect("cc_api Linear query is never blocked",
       hook("Bash", {"command": f"{CC} linear /graphql -d '{{\"query\": \"query {{ viewer {{ id }} }}\"}}'"}, []) == 0)
expect("cc_api with the text in a shell variable: DENIED (text not visible)",
       hook("Bash", cmd("shortcut", "/api/v3/stories/12/comments", "-X POST -d \"$BODY\""), ov.three_inline(CLAIM)) == 2)
with tempfile.TemporaryDirectory() as tmp:
    body = Path(tmp) / "c.json"
    body.write_text(json.dumps({"text": CLAIM}), encoding="utf-8")
    from_file = cmd("shortcut", "/api/v3/stories/12/comments", f"-X POST -d @{body.as_posix()}")
    expect("cc_api -d @file: the file's text is what gets checked, unverified DENIED", hook("Bash", from_file, []) == 2)
    expect("cc_api -d @file: verified allowed", hook("Bash", from_file, ov.three_inline(CLAIM)) == 0)
    missing = cmd("shortcut", "/api/v3/stories/12/comments", f"-X POST -d @{tmp}/nope.json")
    expect("cc_api -d @missing file: DENIED, the text cannot be seen", hook("Bash", missing, ov.three_inline(CLAIM)) == 2)
expect("a chained cc_api write cannot hide behind a verified one",
       hook("Bash", {"command": f"{CC_COMMENT['command']} && {CC_COMMENT['command'].replace(CLAIM, OTHER)}"}, ov.three_inline(CLAIM)) == 2)
expect("echo of a cc_api write is not a write", hook("Bash", {"command": f"echo \"{CC_COMMENT['command']}\""}, []) == 0)

# The old command-string path is unchanged.
expect("old path: curl comment, no verifier: DENIED",
       hook("Bash", {"command": f"curl -X POST {ov.SC}/12/comments -d '{json.dumps({'text': CLAIM})}'"}, []) == 2)
expect("old path: curl comment, verified: allowed",
       hook("Bash", {"command": f"curl -X POST {ov.SC}/12/comments -d '{json.dumps({'text': CLAIM})}'"}, ov.three_inline(CLAIM)) == 0)
expect("old path: gh pr comment, no verifier: DENIED", hook("Bash", ov.COMMENT, []) == 2)
expect("old path: the Shortcut MCP comment still blocks", hook("mcp__shortcut__stories-create-comment", {"storyPublicId": 1, "text": CLAIM}, []) == 2)
expect("old path: a command with no cc_api and no endpoint is untouched", hook("Bash", {"command": "git status"}, []) == 0)

# Spellings argparse accepts that a naive flag reader would miss.
BODY_JSON = json.dumps({"text": CLAIM})
expect("cc_api -X=POST is a POST: unverified DENIED",
       hook("Bash", cmd("shortcut", "/api/v3/stories/12/comments", f"-X=POST -d '{BODY_JSON}'"), []) == 2)
expect("cc_api -X=POST, verified: allowed",
       hook("Bash", cmd("shortcut", "/api/v3/stories/12/comments", f"-X=POST -d '{BODY_JSON}'"), ov.three_inline(CLAIM)) == 0)
with tempfile.TemporaryDirectory() as tmp:
    body = Path(tmp) / "eq.json"
    body.write_text(BODY_JSON, encoding="utf-8")
    eq_file = cmd("shortcut", "/api/v3/stories/12/comments", f"-X POST -d=@{body.as_posix()}")
    expect("cc_api -d=@file reads the file: unverified DENIED", hook("Bash", eq_file, []) == 2)
    expect("cc_api -d=@file reads the file: verified allowed", hook("Bash", eq_file, ov.three_inline(CLAIM)) == 0)

    # A body file that is not UTF-8 (PowerShell 5.1 `>` writes UTF-16) cannot be read, so it cannot pass.
    utf16 = Path(tmp) / "u16.json"
    utf16.write_bytes(BODY_JSON.encode("utf-16"))
    got = bc.from_command(f"{CC} shortcut /api/v3/stories/12/comments -X POST -d @{utf16.as_posix()}", True, tmp)
    expect("cc_api -d @utf16 file: parsed as unreadable, no crash", len(got) == 1 and got[0].body_unreadable)
    expect("cc_api -d @utf16 file: DENIED even with a verified text",
           hook("Bash", cmd("shortcut", "/api/v3/stories/12/comments", f"-X POST -d @{utf16.as_posix()}"), ov.three_inline(CLAIM)) == 2)
    expect("an unreadable cc_api body cannot hide a chained curl create",
           hook("Bash", {"command": f"{CC} shortcut /api/v3/stories/12/comments -X POST -d @{utf16.as_posix()} && curl -X POST {ov.SC} -d '{json.dumps({'name': TITLE})}'"}, []) == 2)

# A script path with a space in it is one quoted token, not an unparsable one.
SPACED = 'python "C:/My Tools/cc-api/cc_api.py"'
expect("a quoted cc_api path with a space still parses",
       [tuple(c[:3]) for c in bc.from_command(f"{SPACED} shortcut /api/v3/stories/12/comments -X POST -d '{{}}'", True)] == [("shortcut", "POST", "/api/v3/stories/12/comments")])
expect("a quoted cc_api path with a space: unverified comment DENIED",
       hook("Bash", {"command": f"{SPACED} shortcut /api/v3/stories/12/comments -X POST -d '{BODY_JSON}'"}, []) == 2)

# Text that merely mentions a cc_api command is prose, not a call.
expect("a gh PR body quoting a cc_api command is no call",
       bc.from_command(f"gh pr create --title t --body \"Run {CC} shortcut /api/v3/stories -X POST -d x to file it\"", True) == [])
expect("a git commit message quoting a cc_api command is no call",
       bc.from_command(f"git commit -m \"docs: {CC} shortcut /api/v3/stories/12/comments -X POST -d x\"", True) == [])
expect("a pipe into a shell still runs the quoted cc_api command",
       len(bc.from_command(f"echo \"{CC} shortcut /api/v3/stories -X POST -d '{{}}'\" | bash", True)) == 1)

# `/stories/search` is a read by POST: its body names a story, it writes none.
SEARCH_BODY = {"name": "some long enough story title", "query": 'title:"login page broken"'}
expect("api_write Shortcut /stories/search POST stays ungated",
       hook(WRITE, {"service": "shortcut", "method": "POST", "path": "/api/v3/stories/search", "body": SEARCH_BODY}, []) == 0)
expect("cc_api Shortcut /stories/search POST stays ungated",
       hook("Bash", cmd("shortcut", "/api/v3/stories/search", f"-X POST -d '{json.dumps(SEARCH_BODY)}'"), []) == 0)
expect("cc_api Shortcut search with an unreadable body file stays ungated",
       hook("Bash", cmd("shortcut", "/api/v3/search/stories", "-X POST -d @/nonexistent/q.json"), []) == 0)

# Services with no prose gate are not read for their body, even when it comes from stdin.
expect("cc_api trello -d @- is not denied", hook("Bash", cmd("trello", "/1/cards", "-X POST -d @-"), []) == 0)

# --- shortcut-create-guard: the ground check on a broker create ------------------------------

def run_main(guard, payload: dict, marker_dir: Path | None = None) -> tuple:
    """(exit code, stderr) of the guard's main() for `payload`, its marker folder swapped for a temp one."""
    guard.read_payload = lambda: payload
    saved = getattr(guard, "MARKER_DIR", None)
    if marker_dir is not None:
        guard.MARKER_DIR = marker_dir
    err = io.StringIO()
    env_saved = os.environ.pop(guard.OVERRIDE_ENV, None)
    try:
        with contextlib.redirect_stderr(err):
            try:
                guard.main()
                code = 0
            except SystemExit as e:
                code = e.code
    finally:
        if marker_dir is not None:
            guard.MARKER_DIR = saved
        if env_saved is not None:
            os.environ[guard.OVERRIDE_ENV] = env_saved
    return code, err.getvalue()


def payload(tool_name: str, tool_input: dict, cwd: str = "") -> dict:
    return {"tool_name": tool_name, "tool_input": tool_input, "cwd": cwd, "session_id": "s-broker"}


CREATE_CMD = cmd("shortcut", "/api/v3/stories", "-X POST -d @p.json")
with tempfile.TemporaryDirectory() as tmp:
    tmpdir = Path(tmp)
    for label, tool, tin in (("api_write", WRITE, SC_CREATE), ("cc_api", "Bash", CREATE_CMD),
                             ("api_write bulk POST", WRITE, {**SC_CREATE, "path": "/api/v3/stories/bulk"})):
        code, _ = run_main(create_guard, payload(tool, tin, tmp), tmpdir)
        expect(f"shortcut-create-guard: {label} without a ground-check marker is DENIED", code == 2)
        marker = tmpdir / ".outbound-marker-x"
        marker.touch()
        code, _ = run_main(create_guard, payload(tool, tin, tmp), tmpdir)
        expect(f"shortcut-create-guard: {label} with a fresh marker passes (and spends it)", code == 0 and not marker.exists())
    for label, tool, tin in (
        ("api_write comment", WRITE, sc_comment()),
        ("api_write update", WRITE, {"service": "shortcut", "method": "PUT", "path": "/api/v3/stories/12", "body": {"description": CLAIM}}),
        ("api_write bulk PUT", WRITE, {"service": "shortcut", "method": "PUT", "path": "/api/v3/stories/bulk", "body": {}}),
        ("api_write search POST", WRITE, {"service": "shortcut", "method": "POST", "path": "/api/v3/search/stories", "body": {"query": "x"}}),
        ("api_write Trello POST", WRITE, {"service": "trello", "method": "POST", "path": "/1/cards", "body": {"name": TITLE}}),
        ("api_read", READ, {"service": "shortcut", "path": "/api/v3/stories"}),
        ("cc_api GET of the stories list", "Bash", cmd("shortcut", "/api/v3/stories")),
        ("cc_api comment", "Bash", cmd("shortcut", "/api/v3/stories/12/comments", "-X POST -d @p.json")),
    ):
        code, _ = run_main(create_guard, payload(tool, tin, tmp), tmpdir)
        expect(f"shortcut-create-guard: {label} is not a creation", code == 0)
    expect("shortcut-create-guard: the old curl create is still denied",
           run_main(create_guard, payload("Bash", {"command": f"curl -X POST {ov.SC} -d @p.json"}, tmp), tmpdir)[0] == 2)
    expect("shortcut-create-guard: the old MCP create is still denied",
           run_main(create_guard, payload("mcp__shortcut__stories-create", {}, tmp), tmpdir)[0] == 2)

# --- linear guards ---------------------------------------------------------------------------

with tempfile.TemporaryDirectory() as tmp:
    tmpdir = Path(tmp)
    expect("linear-create-guard: api_write issue create without a marker is DENIED", run_main(lin_create, payload(WRITE, LIN_CREATE), tmpdir)[0] == 2)
    expect("linear-create-guard: cc_api issue create without a marker is DENIED",
           run_main(lin_create, payload("Bash", {"command": f"{CC} linear /graphql -d '{json.dumps(LIN_CREATE['body'])}'"}), tmpdir)[0] == 2)
    marker = tmpdir / ".outbound-marker-x"
    marker.touch()
    expect("linear-create-guard: a fresh marker passes", run_main(lin_create, payload(WRITE, LIN_CREATE), tmpdir)[0] == 0)
    for label, tin in (("a comment", LIN_COMMENT), ("an update", LIN_UPDATE_TEXT),
                       ("a query", {"service": "linear", "body": {"query": "query { viewer { id } }"}}),
                       ("a Shortcut write naming the mutation", {**SC_CREATE, "body": {"name": ISSUE_MUT}})):
        expect(f"linear-create-guard: {label} is not an issue creation", run_main(lin_create, payload(WRITE, tin), tmpdir)[0] == 0)
    expect("linear-create-guard: api_read is untouched", run_main(lin_create, payload(READ, {"service": "linear", "body": LIN_CREATE["body"]}), tmpdir)[0] == 0)
    expect("linear-create-guard: the old curl create is still denied",
           run_main(lin_create, payload("Bash", {"command": f"curl -X POST https://api.linear.app/graphql -d '{json.dumps(LIN_CREATE['body'])}'"}), tmpdir)[0] == 2)

    expect("linear-update-guard: api_write comment without a marker is DENIED", run_main(lin_update, payload(WRITE, LIN_COMMENT), tmpdir)[0] == 2)
    expect("linear-update-guard: api_write text update without a marker is DENIED", run_main(lin_update, payload(WRITE, LIN_UPDATE_TEXT), tmpdir)[0] == 2)
    expect("linear-update-guard: cc_api comment without a marker is DENIED",
           run_main(lin_update, payload("Bash", {"command": f"{CC} linear /graphql -d '{json.dumps(LIN_COMMENT['body'])}'"}), tmpdir)[0] == 2)
    marker.touch()
    expect("linear-update-guard: a fresh marker passes a comment", run_main(lin_update, payload(WRITE, LIN_COMMENT), tmpdir)[0] == 0)
    expect("linear-update-guard: a state-only update passes with no marker", run_main(lin_update, payload(WRITE, LIN_UPDATE_STATE), tmpdir)[0] == 0)
    expect("linear-update-guard: api_read is untouched", run_main(lin_update, payload(READ, {"service": "linear", "body": LIN_COMMENT["body"]}), tmpdir)[0] == 0)
    expect("linear-update-guard: the old curl comment is still denied",
           run_main(lin_update, payload("Bash", {"command": f"curl -X POST https://api.linear.app/graphql -d '{json.dumps(LIN_COMMENT['body'])}'"}), tmpdir)[0] == 2)
    # A delete asks (exit 0 with a JSON ask on stdout), it never silently passes as an ordinary call.
    delete = lin("issue" + "Delete", {"id": "abc"})
    expect("linear-update-guard: an api_write issue delete is recognised", lin_update.is_issue_delete(WRITE, delete))
    expect("linear-update-guard: an api_write comment is not a delete", not lin_update.is_issue_delete(WRITE, LIN_COMMENT))

# --- shortcut-raw-write-guard: the Testing ceiling -------------------------------------------

CEILING = int(raw_guard.CEILING_STATE_IDS[0])
for label, tool, tin, expect_code in (
    ("api_write PUT to Ready for deploy", WRITE, {"service": "shortcut", "method": "PUT", "path": "/api/v3/stories/12", "body": {"workflow_state_id": CEILING}}, 2),
    ("api_write PUT to Complete", WRITE, {"service": "shortcut", "method": "PUT", "path": "/api/v3/stories/12", "body": {"workflow_state_id": int(raw_guard.CEILING_STATE_IDS[1])}}, 2),
    ("cc_api PUT to Ready for deploy", "Bash", cmd("shortcut", "/api/v3/stories/12", f"-X PUT -d '{{\"workflow_state_id\": {CEILING}}}'"), 2),
    ("api_write PUT to Testing", WRITE, {"service": "shortcut", "method": "PUT", "path": "/api/v3/stories/12", "body": {"workflow_state_id": 500018257}}, 0),
    ("api_write comment on a story", WRITE, sc_comment(), 0),
    ("api_write story create", WRITE, SC_CREATE, 0),
    ("api_write on another service naming the id", WRITE, {"service": "trello", "method": "PUT", "path": "/1/cards/12", "body": {"idList": CEILING}}, 0),
    ("api_read of a story", READ, {"service": "shortcut", "path": "/api/v3/stories/12"}, 0),
    ("cc_api GET of a story", "Bash", cmd("shortcut", "/api/v3/stories/12"), 0),
):
    raw_guard.read_payload = lambda t=tool, i=tin: {"tool_name": t, "tool_input": i, "cwd": "", "transcript_path": ""}
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err):
            raw_guard.main()
        code = 0
    except SystemExit as e:
        code = e.code
    expect(f"shortcut-raw-write-guard: {label} -> exit {expect_code}", code == expect_code)

# --- the night window covers a broker write too ----------------------------------------------

cw = _outbound_window.commit_window()
verify_guard = ov.guard
with tempfile.TemporaryDirectory() as tmp:
    tmpdir = Path(tmp)
    cw.ALLOW_DIR = tmpdir / ".commit-window-ok"
    import subprocess
    repo = tmpdir / "zng-app-wt"
    repo.mkdir()
    for args in (("init", "-q"), ("remote", "add", "origin", "git@github-work:zirtue-corp/zng-app.git")):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(repo), *args], check=True, capture_output=True)
    cw.now_fn = lambda: datetime(2026, 11, 7, 23, 30)
    for label, guard, tool, tin in (
        ("outbound-verify-guard, api_write comment", verify_guard, WRITE, sc_comment()),
        ("outbound-verify-guard, cc_api comment", verify_guard, "Bash", CC_COMMENT),
        ("shortcut-create-guard, api_write create", create_guard, WRITE, SC_CREATE),
        ("shortcut-create-guard, cc_api create", create_guard, "Bash", CREATE_CMD),
    ):
        code, err = run_main(guard, payload(tool, tin, str(repo)), tmpdir)
        expect(f"night window: {label} from a client repo at 23:30 is DENIED by the window", code == 2 and "[outbound-window]" in err)
    code, err = run_main(verify_guard, payload(READ, sc_comment(), str(repo)), tmpdir)
    expect("night window: api_read is never held", code == 0)

# --- review fixes: path normalisation, quoted-string calls, unknown flags, unreadable ceiling body ---

def one(command, posix=True):
    got = bc.from_command(command, posix)
    return got[0] if len(got) == 1 else None

POST_BODY = "-X POST -d '{\"name\": \"t\"}'"
for odd in ("/api/v3//stories", "/api/v3/./stories", "//api//v3/stories//", "api/v3/stories", "/api/v3/x/../stories", "/api/v3/stories/./"):
    got = one(f"{CC} shortcut {odd} {POST_BODY}")
    expect(f"path {odd!r} canonicalises to a Shortcut create", got is not None and bc.is_shortcut_creation(got))
    tool = bc.from_tool(WRITE, {"service": "shortcut", "method": "POST", "path": odd, "body": {"name": "t"}})
    expect(f"api_write path {odd!r} canonicalises to a Shortcut create", tool is not None and bc.is_shortcut_creation(tool))
expect("a doubled-slash create is DENIED by the create guard",
       run_main(create_guard, payload("Bash", cmd("shortcut", "/api/v3//stories", "-X POST -d @p.json"), ""), Path(tempfile.gettempdir()) / "nonexistent-marker-dir")[0] == 2)
expect("a doubled-slash comment still reaches the verifier gate",
       hook("Bash", cmd("shortcut", "/api/v3//stories/12/comments", f"-X POST -d '{BODY_JSON}'"), []) == 2)
expect("a doubled-slash story id still resolves", bc.shortcut_story_id(one(f"{CC} shortcut /api/v3//stories//12 -X PUT -d '{{}}'")) == 12)

SIG = "-X POST -d '{}'"
for label, command, posix in (
    ("here-string into bash", f'bash <<< "python {CC.split(" ", 1)[1]} shortcut /api/v3/stories {SIG}"', True),
    ("assigned then eval", f'CMD="python {CC.split(" ", 1)[1]} shortcut /api/v3/stories {SIG}"; eval $CMD', True),
    ("PowerShell assigned then iex", f'$cmd = "python {CC.split(" ", 1)[1]} shortcut /api/v3/stories {SIG}"; iex $cmd', False),
    ("ssh host '...'", f"ssh host 'python {CC.split(' ', 1)[1]} shortcut /api/v3/stories {SIG}'", True),
):
    got = bc.from_command(command, posix)
    expect(f"quoted cc_api write ({label}) is parsed as a call", len(got) == 1 and got[0].method == "POST" and got[0].path == "/api/v3/stories")
for label, command in (
    ("printf", f"printf '%s' \"python {CC.split(' ', 1)[1]} shortcut /api/v3/stories {SIG}\""),
):
    expect(f"quoted cc_api text stays prose ({label})", bc.from_command(command, True) == [])
expect("Write-Host of a cc_api write stays prose",
       bc.from_command(f'Write-Host "python {CC.split(" ", 1)[1]} shortcut /api/v3/stories {SIG}"', False) == [])

for label, command in (
    ("unknown --flag with a value", f"{CC} --timeout 30 shortcut /api/v3/stories {SIG}"),
    ("unknown -t flag with a value", f"{CC} -t 30 shortcut /api/v3/stories {SIG}"),
    ("unknown --flag glued with =", f"{CC} --timeout=30 shortcut /api/v3/stories {SIG}"),
):
    got = one(command)
    expect(f"cc_api parse: {label} keeps service shortcut", got is not None and got.service == "shortcut" and got.path == "/api/v3/stories" and got.method == "POST")
expect("cc_api parse: an unknown boolean flag before the service keeps the service",
       (one(f"{CC} --verbose shortcut /api/v3/stories {SIG}") or bc.BrokerCall("", "", "", None)).service == "shortcut")
expect("cc_api parse: an unknown flag after the service never eats the path",
       (one(f"{CC} shortcut --foo /api/v3/stories {SIG}") or bc.BrokerCall("", "", "", None)).path == "/api/v3/stories")

# Quoted-string calls: every spelling of the verb and body, any interpreter spelling, no prose false positives.
CCP = CC.split(" ", 1)[1]
SC12 = "/api/v3/stories/12"
for label, command, posix, want in (
    ("-X with a quoted verb", f"ssh host 'python {CCP} shortcut {SC12} -X \"PUT\" -d {{}}'", True, "PUT"),
    ("--method DELETE", f"ssh host 'python {CCP} shortcut {SC12} --method DELETE'", True, "DELETE"),
    ("-d glued to a quoted body", f"ssh host 'python {CCP} shortcut {SC12} -d\"{{}}\"'", True, "POST"),
    ("python -X utf8 interpreter flags", f"ssh host 'python -X utf8 {CCP} shortcut {SC12} -X PUT -d {{}}'", True, "PUT"),
    ("python3.12 spelling", f"ssh host 'python3.12 {CCP} shortcut {SC12} -X PUT -d {{}}'", True, "PUT"),
    ("env python", f"ssh host 'env python {CCP} shortcut {SC12} -X PUT -d {{}}'", True, "PUT"),
    ("printf -v then eval", f"printf -v CMD '%s' \"python {CCP} shortcut {SC12} -X PUT -d {{}}\"; eval \"$CMD\"", True, "PUT"),
):
    got = bc.from_command(command, posix)
    expect(f"quoted cc_api write ({label}) is parsed as a {want} call", len(got) == 1 and got[0].method == want and got[0].path == SC12)
for label, command, posix in (
    ("gh pr create --body", f"gh pr create --title t --body \"python {CCP} shortcut {SC12} -X PUT -d '{{}}'\"", True),
    ("commit-pathspec -m", f"bash commit-pathspec.sh -m \"python {CCP} shortcut {SC12} -X PUT -d '{{}}'\" a.py", True),
    ("git commit -m", f"git commit -m \"python {CCP} shortcut {SC12} -X PUT -d '{{}}'\"", True),
    ("echo", f"echo \"python {CCP} shortcut {SC12} -X PUT -d '{{}}'\"", True),
    ("printf without -v", f"printf '%s' \"python {CCP} shortcut {SC12} -X PUT -d '{{}}'\"", True),
    ("Write-Host", f"Write-Host \"python {CCP} shortcut {SC12} -X PUT -d '{{}}'\"", False),
):
    expect(f"quoted cc_api text stays prose ({label})", bc.from_command(command, posix) == [])
expect("a bodyless quoted cc_api string is a GET, never a write",
       all(not bc.is_write(c) for c in bc.from_command(f"ssh host 'python {CCP} shortcut {SC12}'", True)))

# Round-3 false denials: prose that merely names the command is never a write.
PROSE_BODY = f"{CCP} shortcut {SC12} -X PUT -d @body.json"
for label, command, posix in (
    ("--body=\"...\" glued with =", f'gh pr create --title t --body="python {PROSE_BODY}"', True),
    ("MSG assignment with words first", f'MSG="Joe, run {PROSE_BODY}"', True),
    ("PowerShell $msg with words first", f'$msg = "please run {PROSE_BODY}"', False),
    ("python script argument", f'python tools/notify.py "please run {PROSE_BODY}"', True),
    ("node script argument", f"node notes.js \"{CCP.replace('.py', '.mjs')} shortcut /api/v3/stories -X POST -d '{{}}'\"", True),
    ("script argument after e.g.", f"python x.py \"e.g. {CCP} linear /graphql -d '{{}}'\"", True),
    ("rg search", f'rg "python {PROSE_BODY}" refs', True),
    ("git grep search", f'git grep "python {PROSE_BODY}"', True),
    ("rg piped to head", f'rg "python {PROSE_BODY}" refs | head', True),
    ("grep search", f'grep -rn "python {PROSE_BODY}" refs', True),
    ("Select-String search", f'Select-String -Pattern "python {PROSE_BODY}" -Path refs', False),
    ("findstr search", f'findstr /s "python {PROSE_BODY}" *.md', False),
):
    expect(f"prose naming cc_api stays prose ({label})", bc.from_command(command, posix) == [])
for label, command, posix in (
    ("bash -c after prose-looking words", f'bash -c "python {PROSE_BODY}"', True),
    ("env assignment then python", f"ssh host 'FOO=1 python {PROSE_BODY}'", True),
    ("sudo env python", f"ssh host 'sudo env python {PROSE_BODY}'", True),
    ("python.exe with a path", f"ssh host 'C:/Python/python.exe {PROSE_BODY}'", True),
    ("glued -d quoted body after python -X utf8", f"ssh host 'python -X utf8 {CCP} shortcut {SC12} -d\"{{}}\"'", True),
):
    got = bc.from_command(command, posix)
    expect(f"cc_api write still parsed ({label})", len(got) == 1 and got[0].path == SC12 and bc.is_write(got[0]))
# pc-1385: an unquoted-comma-free prose assignment, a PowerShell variable fed by a pipe, and a here-string that is run.
expect("MSG=\"please run cc_api ...\" (no comma) is prose, not an env prefix plus a runner",
       bc.from_command(f'MSG="please run {PROSE_BODY}"', True) == [])
expect("MSG=\"python cc_api ...\" is still a call when the shell runs it",
       len(bc.from_command(f'MSG="python {PROSE_BODY}"; eval $MSG', True)) == 1)
PS_WRITE = f"python {CCP} shortcut {SC12} -X PUT -d '{{}}'"
for label, command, want in (
    ("Write-Output | Set-Variable, iex", f'Write-Output "{PS_WRITE}" | Set-Variable c; iex $c', 1),
    ("Write-Output | sv, & $c", f'Write-Output "{PS_WRITE}" | sv c; & $c', 1),
    ("Write-Output | Set-Variable, never run", f'Write-Output "{PS_WRITE}" | Set-Variable c', 0),
    ("here-string piped into iex", f"@'\n{PS_WRITE}\n'@ | iex", 1),
    ("here-string assigned then iex", f"$s = @'\n{PS_WRITE}\n'@; iex $s", 1),
    ('here-string with @" quotes piped to iex', f'@"\n{PS_WRITE}\n"@ | Invoke-Expression', 1),
    ("here-string run through a scriptblock", f"$s = @'\n{PS_WRITE}\n'@; . ([scriptblock]::Create($s))", 1),
    ("here-string run through Invoke-Command", f"$s = @'\n{PS_WRITE}\n'@; Invoke-Command -ScriptBlock ([scriptblock]::Create($s))", 1),
    ("here-string that is never run", f"$s = @'\n{PS_WRITE}\n'@\nWrite-Host done", 0),
    ("here-string next to `&& (` and `&& $x`, never run", f"$s = @'\n{PS_WRITE}\n'@\nWrite-Host done && (Get-Date) && $s.Length", 0),
    ("here-string run by `& $s` beside `&&`", f"$s = @'\n{PS_WRITE}\n'@\nWrite-Host done && & $s", 1),
):
    got = bc.from_command(command, False)
    expect(f"PowerShell ({label}) yields {want} call(s)", len(got) == want and all(c.method == "PUT" and c.path == SC12 for c in got))
# `printf -v` is rewritten only for the display-segment pass; a body that says so is judged as written.
got = bc.from_command(f"{CC} shortcut {SC12}/comments -X POST -d '{{\"text\":\"use printf -v x to assign\"}}'", True)
expect("a body mentioning printf -v is parsed byte-identical", len(got) == 1 and got[0].body == {"text": "use printf -v x to assign"})

# An unreadable -d @file on a Shortcut story PUT cannot be shown to avoid the ceiling states.
def raw_code(tin, tool="Bash"):
    raw_guard.read_payload = lambda: {"tool_name": tool, "tool_input": tin, "cwd": "", "transcript_path": ""}
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            raw_guard.main()
        return 0
    except SystemExit as e:
        return e.code

expect("shortcut-raw-write-guard: a PUT with an unreadable -d @file is DENIED",
       raw_code(cmd("shortcut", "/api/v3/stories/12", "-X PUT -d @/nonexistent/b.json")) == 2)
expect("shortcut-raw-write-guard: a PATCH with an unreadable -d @file is DENIED",
       raw_code(cmd("shortcut", "/api/v3/stories/12", "-X PATCH -d @/nonexistent/b.json")) == 2)
BULK = "/api/v3/stories/bulk"
expect("shortcut-raw-write-guard: a cc_api bulk PUT to Complete is DENIED",
       raw_code(cmd("shortcut", BULK, "-X PUT -d '{\"story_ids\":[12],\"workflow_state_id\":500018258}'")) == 2)
expect("shortcut-raw-write-guard: an api_write bulk PUT to Ready for deploy is DENIED",
       raw_code({"service": "shortcut", "method": "PUT", "path": BULK, "body": {"story_ids": [12], "workflow_state_id": 500018659}}, WRITE) == 2)
expect("shortcut-raw-write-guard: a bulk PUT with an unreadable -d @file is DENIED",
       raw_code(cmd("shortcut", BULK, "-X PUT -d @/nonexistent/b.json")) == 2)
expect("shortcut-raw-write-guard: a bulk PUT to Testing passes",
       raw_code(cmd("shortcut", BULK, "-X PUT -d '{\"story_ids\":[12],\"workflow_state_id\":500018257}'")) == 0)
expect("shortcut-raw-write-guard: a bulk story create is left to the create guard",
       raw_code(cmd("shortcut", BULK, "-X POST -d '{\"stories\":[{\"name\":\"x\",\"workflow_state_id\":500018258}]}'")) == 0)
expect("shortcut-raw-write-guard: an unreadable body on a comment POST is not a ceiling matter",
       raw_code(cmd("shortcut", "/api/v3/stories/12/comments", "-X POST -d @/nonexistent/b.json")) == 0)

# Every case above calls the guard directly; the guard is inert for the broker tool unless its
# settings.json PreToolUse matcher also names that tool.
import re  # noqa: E402

SETTINGS = json.loads((HOOKS.parent / "settings.json").read_text(encoding="utf-8"))


def matchers_for(script):
    return [e.get("matcher", "") for e in SETTINGS["hooks"]["PreToolUse"]
            if any(script in h.get("command", "") for h in e.get("hooks", []))]


for script in ("shortcut-create-guard.py", "linear-create-guard.py", "linear-update-guard.py",
               "outbound-verify-guard.py", "shortcut-raw-write-guard.py"):
    found = matchers_for(script)
    expect(f"settings.json: the {script} matcher fires for {WRITE}",
           bool(found) and any(re.fullmatch(m, WRITE) for m in found))
    expect(f"settings.json: the {script} matcher still fires for Bash",
           bool(found) and any(re.fullmatch(m, "Bash") for m in found))

sys.exit(_testlib.summarize(fails))
