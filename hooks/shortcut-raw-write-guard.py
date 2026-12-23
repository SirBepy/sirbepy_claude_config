"""PreToolUse hook: apply the Shortcut requester rule and the Testing ceiling to
raw REST writes made from a Bash/PowerShell command.

`shortcut-mutation-guard.py` only sees the Shortcut MCP tools. On 2026-10-05 a
zng-biller session made 34 state/owner changes through `urllib`/`curl` against
`/api/v3/stories/{id}`, 31 of them on stories johannachen requested, and no
guard saw any of them. Joe's rule (answered 2026-10-07): another requester's
story may be written only when Joe names that ticket in the current session,
and nobody PUTs Ready for deploy (`500018659`) or Complete (`500018258`) by
hand - see skills/ticket/shortcut.md "State ladder".

Scope: a command whose HTTP tool (curl, Invoke-RestMethod/-WebRequest,
wget, or python/node running an inline script) sits at command position and
writes (PUT/POST/PATCH/DELETE, or curl data without -G) to
`api.app.shortcut.com/api/v3/stories/<id>[/...]`. Story creation (no id) is
`shortcut-create-guard.py`'s. A write issued from inside a script FILE is not
visible in the command string; that is the stated limit.

Exempt: a session that actually invoked `/zirtue-release-backfill` or
`/shortcut-done-audit` (a real user turn starting with the command, its
<command-name> block, or a Skill tool call that returned without an error), the two skills whose job is to set
Release on and close other people's stories. Mentioning the name in prose does
not count.

A write through the Conductor token broker (the `api_write` tool or a `cc_api` command, see
`_broker_calls.py`) gets the Testing ceiling here. Its requester rule is the broker engine's
`require_owner` policy row (`owner_ids` or `requested_by_id` is Joe), not this hook's, so the
"Joe named it in this session" exception does not exist for it.

Fails closed when a write is detected but the requester cannot be verified
(no token, network error), matching shortcut-mutation-guard.py. Set
CLAUDE_SHORTCUT_RAW_WRITE_BYPASS=1 if the guard itself is broken.
"""

import importlib.util
import json
import os
import re
import sys
from pathlib import Path

_HOOKS_DIR = Path(__file__).resolve().parent
if str(_HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(_HOOKS_DIR))

try:
    import _hookboot  # retries a shared module another session is mid-way through writing
    from _hooklib import read_payload, deny, is_tool_result_entry, is_injected_user_entry, split_command_segments
    from _broker_calls import calls_of as broker_calls_of, body_text, shortcut_path, shortcut_story_id
    _spec = importlib.util.spec_from_file_location("_shortcut_mutation_guard", _HOOKS_DIR / "shortcut-mutation-guard.py")
    _mutation_guard = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_mutation_guard)
    fetch_story = _mutation_guard.fetch_story
    load_env_file = _mutation_guard.load_env_file
    ENV_FILE = _mutation_guard.ENV_FILE
except Exception as e:
    sys.stderr.write(f"[shortcut-raw-write-guard] FATAL: cannot import helpers ({e}); blocking to avoid silently disabling this guard.\n")
    sys.exit(2)

OVERRIDE_ENV = "CLAUDE_SHORTCUT_RAW_WRITE_BYPASS"
CEILING_STATE_IDS = ("500018659", "500018258")
EXEMPT_SKILLS = ("/zirtue-release-backfill", "/shortcut-done-audit")

STORY_ID_RE = re.compile(r"api\.app\.shortcut\.com/api/v3/stories/(\d+)", re.IGNORECASE)
# `/stories/bulk` names no id. Only PUT/PATCH/DELETE moves stories; a bulk POST is creation (shortcut-create-guard.py's).
BULK_URL_RE = re.compile(r"api\.app\.shortcut\.com/api/v3/stories/bulk(?![\w-])", re.IGNORECASE)
BULK_VERB_RE = re.compile(
    r"(?:(?:^|\s)-T(?:\s|$)|--upload-file\s+)|(?:-X\s*|--request\s+)[\"']?(?:PUT|PATCH|DELETE)\b"
    r"|-Method\s+[\"']?(?:Put|Patch|Delete)\b"
    r"|method\s*=\s*[\"'](?:PUT|PATCH|DELETE)[\"']"
    r"|requests\.(?:put|patch|delete)\(",
    re.IGNORECASE,
)
HTTP_TOOL_RE = re.compile(
    r"\b(?:curl(?:\.exe)?|invoke-restmethod|invoke-webrequest|irm|iwr|wget|python3?|py|node)\b",
    re.IGNORECASE,
)
# Command position, plus `=` so `$r = Invoke-RestMethod ...` counts.
COMMAND_START_RE = re.compile(r"(?:^|[|;&(){\n=])\s*$")
WRITE_VERB_RE = re.compile(
    r"(?:-X\s*|--request\s+)[\"']?(?:PUT|POST|PATCH|DELETE)\b"
    r"|-Method\s+[\"']?(?:Put|Post|Patch|Delete)\b"
    r"|method\s*=\s*[\"'](?:PUT|POST|PATCH|DELETE)[\"']"
    r"|requests\.(?:put|post|patch|delete)\(",
    re.IGNORECASE,
)
DATA_FLAG_RE = re.compile(r"(?:^|\s)(?:-d\b|--data(?:-raw|-binary|-urlencode)?\b)", re.IGNORECASE)
# `-T`, `--upload-file` and `-InFile` name the body file directly (no `@`).
DATA_FILE_RE = re.compile(
    r"(?:^|\s)(?:-d|--data(?:-raw|-binary)?|--json)[=\s]*[\"']?@|(?:^|\s)(?:-T|--upload-file|-InFile)[=\s]+[\"']?\S",
    re.IGNORECASE,
)
GET_FLAG_RE = re.compile(r"(?:^|\s)(?:-G\b|--get\b)", re.IGNORECASE)


def _segment_write_ids(segment: str) -> list[int]:
    ids = [int(m) for m in STORY_ID_RE.findall(segment)]
    if not ids:
        return []
    if not any(COMMAND_START_RE.search(segment[: m.start()]) for m in HTTP_TOOL_RE.finditer(segment)):
        return []
    writes = WRITE_VERB_RE.search(segment) or (DATA_FLAG_RE.search(segment) and not GET_FLAG_RE.search(segment))
    return ids if writes else []


def _segment_bulk_write(segment: str) -> bool:
    if not BULK_URL_RE.search(segment) or not BULK_VERB_RE.search(segment):
        return False
    return any(COMMAND_START_RE.search(segment[: m.start()]) for m in HTTP_TOOL_RE.finditer(segment))


def bulk_story_write(command: str) -> bool:
    """True when a shell command PUTs/PATCHes/DELETEs `/stories/bulk`, judged per statement."""
    return any(_segment_bulk_write(seg) for seg in split_command_segments(command))


def written_story_ids(command: str) -> list[int]:
    """Story ids a shell command writes to, judged per statement so one chained
    call's flags never decide whether another call writes."""
    return sorted({sid for seg in split_command_segments(command) for sid in _segment_write_ids(seg)})


def real_user_texts(transcript_path: str) -> list[str]:
    path = Path(transcript_path or "")
    if not transcript_path or not path.is_file():
        return []
    texts = []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if entry.get("type") != "user" or is_tool_result_entry(entry) or is_injected_user_entry(entry):
                continue
            content = (entry.get("message", {}) or {}).get("content")
            if isinstance(content, str):
                texts.append(content)
            elif isinstance(content, list):
                texts.append("\n".join(b.get("text", "") for b in content if isinstance(b, dict)))
    return texts


def _skill_called(transcript_path: str, name: str) -> bool:
    """True when the session called `name` through the Skill tool (assistant side)
    and that call returned without an error. Both exempt skills are
    disable-model-invocation, so a model-issued Skill call fails; a failed call
    must not lift the requester and ceiling rules. A call with no result yet
    counts as not called."""
    path = Path(transcript_path or "")
    if not transcript_path or not path.is_file():
        return False
    call_ids: set[str] = set()
    ok_result_ids: set[str] = set()
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            content = (entry.get("message", {}) or {}).get("content")
            if not isinstance(content, list):
                continue
            for block in content:
                if not isinstance(block, dict):
                    continue
                if entry.get("type") == "assistant" and block.get("type") == "tool_use" and block.get("name") == "Skill":
                    called = str((block.get("input") or {}).get("skill") or "").strip().lstrip("/")
                    if (called == name or called.endswith(":" + name)) and block.get("id"):
                        call_ids.add(str(block["id"]))
                elif entry.get("type") == "user" and block.get("type") == "tool_result" and not block.get("is_error"):
                    ok_result_ids.add(str(block.get("tool_use_id") or ""))
    return bool(call_ids & ok_result_ids)


def skill_invoked(texts: list[str], transcript_path: str, skill: str) -> bool:
    """True when the session actually ran `skill`: a real user turn that STARTS with
    `/skill` (typed, then expanded to a command block) or carries its
    <command-name> tag, or a Skill tool call naming it. The name merely appearing
    in prose, a pasted ticket or a quoted message is not an invocation; the old
    substring match let any mention lift both the requester rule and the ceiling."""
    bare = skill.lstrip("/")
    typed = re.compile(rf"^\s*/{re.escape(bare)}(?=\s|$)")
    tagged = re.compile(rf"<command-name>\s*/?{re.escape(bare)}\s*</command-name>")
    if any(typed.search(t) or tagged.search(t) for t in texts):
        return True
    try:
        return _skill_called(transcript_path, bare)
    except OSError:
        return False


def named_in_session(story_id: int, texts: list[str]) -> bool:
    pattern = re.compile(rf"(?<!\d)(?:sc-)?{story_id}(?!\d)", re.IGNORECASE)
    return any(pattern.search(t) for t in texts)


def main() -> None:
    payload = read_payload()
    tool_name = payload.get("tool_name")
    tool_input = payload.get("tool_input") or {}
    command = (tool_input.get("command", "") or "") if tool_name in ("Bash", "PowerShell") else ""
    story_ids = written_story_ids(command)
    # A write through the token broker (api_write, or a cc_api command) names no URL. The broker's own
    # ownership rule decides the requester there, so only the ceiling below applies to it.
    # `/stories/bulk` PUT/PATCH/DELETE moves many stories at once and names no id in its path: its body carries
    # the state, so it takes the same ceiling check. A bulk POST is creation, `shortcut-create-guard.py`'s.
    broker_writes = [c for c in broker_calls_of(tool_name, tool_input, payload.get("cwd"))
                     if shortcut_story_id(c) is not None
                     or (c.method in ("PUT", "PATCH", "DELETE") and shortcut_path(c) == "/api/v3/stories/bulk")]
    raw_bulk = bulk_story_write(command)
    if not (story_ids or broker_writes or raw_bulk) or os.environ.get(OVERRIDE_ENV):
        sys.exit(0)

    texts = real_user_texts(payload.get("transcript_path", ""))
    transcript_path = payload.get("transcript_path", "")
    if any(skill_invoked(texts, transcript_path, skill) for skill in EXEMPT_SKILLS):
        sys.exit(0)

    if raw_bulk and DATA_FILE_RE.search(command):
        # A `-d @file` body is not in the command string, so the ceiling check below cannot see its state id.
        deny(
            "[shortcut-raw-write-guard] This raw `/stories/bulk` write sends its body from a file, so it cannot "
            "be checked against the Testing ceiling. Pass the body inline or use the broker."
        )

    if any(c.method in ("PUT", "PATCH") and c.body_unreadable and "/comments" not in shortcut_path(c) for c in broker_writes):
        # body_text is "" for an unreadable `-d @file`, so the ceiling check below could not see a
        # state id in it: refuse rather than let that body through unjudged.
        deny(
            "[shortcut-raw-write-guard] This Shortcut story write sends a `-d @file` body that cannot be "
            "read, so it cannot be checked against the Testing ceiling. Fix the file path or encoding "
            "(UTF-8), or pass the body inline."
        )

    if any(state in command or any(state in body_text(c) for c in broker_writes) for state in CEILING_STATE_IDS):
        deny(
            "[shortcut-raw-write-guard] This write sets Ready for deploy or Complete by hand. Testing "
            "(500018257) is the ceiling for Joe and Claude: QA promotes from Testing and "
            "/zirtue-release-backfill closes. See skills/ticket/shortcut.md \"State ladder\"."
        )

    unnamed = [sid for sid in story_ids if not named_in_session(sid, texts)]
    if not unnamed:
        sys.exit(0)

    load_env_file(ENV_FILE)
    token = os.environ.get("SHORTCUT_API_TOKEN")
    owner = os.environ.get("SHORTCUT_OWNER_UUID")
    if not token or not owner:
        deny(f"[shortcut-raw-write-guard] cannot verify the requester of sc-{unnamed[0]}: SHORTCUT_API_TOKEN or SHORTCUT_OWNER_UUID not set.")

    for sid in unnamed:
        try:
            story = fetch_story(sid, token)
        except Exception as e:
            deny(f"[shortcut-raw-write-guard] cannot verify the requester of sc-{sid} ({e}); refusing the write.")
        if story.get("requested_by_id") != owner:
            deny(
                f"[shortcut-raw-write-guard] refusing a raw write to sc-{sid} '{story.get('name', '?')}': "
                "someone else requested it and Joe has not named it in this session. Ask Joe, or "
                "route it through /ticket."
            )

    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        sys.stderr.write(f"[shortcut-raw-write-guard] hook error, failing open: {e}\n")
        sys.exit(0)
