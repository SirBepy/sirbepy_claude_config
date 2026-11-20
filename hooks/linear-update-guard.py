"""PreToolUse hook: block CLAIM-BEARING Linear updates unless the ground check passed.

Sibling of `linear-create-guard.py`, deliberately narrower. An update that only moves
workflow state or self-assigns asserts nothing about the code, so it passes untouched. An
update that rewrites the title or description, or posts a comment, is a claim - and a false
claim on a live ticket is the 2026-08-14 incident wearing different clothes.

The ground check for an update is also narrower than for a create: per
`refs/outbound-ground-check.md`, the only hard stop that carries over is query 3 finding the
claim absent at the tracked branch. "Somebody already did this" is not a reason to stop an
update, because the ticket exists precisely because the work is live.

A write through the Conductor token broker (the `api_write` tool or a `cc_api` command, see
`_broker_calls.py`) names its service instead of an endpoint; it is judged on the same mutation names.

Known false positive, shared with the other guards: matching is on the command STRING, so a
command that merely mentions the endpoint and mutation name is blocked too. Use the bypass
env var or assemble the string at runtime.

A ticket DELETE (issueDelete, or an MCP delete_issue tool) is a separate branch that always
asks: the dev may delete only tickets he created, and a command string cannot prove that.

Override: set CLAUDE_LINEAR_UPDATE_HOOK_BYPASS=1 if the ground check itself is broken.
"""

import os
import re
import sys
from pathlib import Path

_HOOKS_DIR = Path(__file__).resolve().parent
if str(_HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(_HOOKS_DIR))

try:
    import _hookboot  # retries a shared module another session is mid-way through writing
    from _hooklib import read_payload, deny, ask, consume_fresh_marker, FRESHNESS_SECONDS, OUTBOUND_MARKER_GLOB, CLAIM_FIELDS
    from _broker_calls import calls_of as broker_calls_of, body_text, is_write
except Exception as e:
    sys.stderr.write(f"[linear-update-guard] FATAL: cannot import _hooklib ({e}); blocking to avoid silently disabling this guard.\n")
    sys.exit(2)

MARKER_DIR = _HOOKS_DIR
MARKER_GLOB = OUTBOUND_MARKER_GLOB
OVERRIDE_ENV = "CLAUDE_LINEAR_UPDATE_HOOK_BYPASS"

ENDPOINT_RE = re.compile(r"api\.linear\.app/graphql", re.IGNORECASE)
UPDATE_MUTATION_RE = re.compile(r"\bissueUpdate\b")
COMMENT_MUTATION_RE = re.compile(r"\bcommentCreate\b")
DELETE_MUTATION_RE = re.compile(r"\bissueDelete\b")
# Built from CLAIM_FIELDS["linear"] in hooks/_hooklib.py (todo 381), not hand-written here.
# `stateId` and `assigneeId` deliberately absent: those are the moves that assert nothing.
CLAIM_FIELD_RE = re.compile(r"\b(" + "|".join(CLAIM_FIELDS["linear"]) + r")\b", re.IGNORECASE)

CLAIM_TOOL_RE = re.compile(r"^mcp__.*linear.*__.*(update_issue|issue.?update|create_comment|comment.?create).*$", re.IGNORECASE)
DELETE_TOOL_RE = re.compile(r"^mcp__.*linear.*__.*(delete_issue|issue.?delete)(?![a-z_]).*$", re.IGNORECASE)


def is_issue_delete(tool_name: str, tool_input: dict) -> bool:
    """A ticket delete. skills/linear/SKILL.md allows it only on a ticket the dev created,
    which a command string cannot prove, so it always asks."""
    if DELETE_TOOL_RE.match(tool_name):
        return True
    if any(c.service == "linear" and is_write(c) and DELETE_MUTATION_RE.search(body_text(c))
           for c in broker_calls_of(tool_name, tool_input)):
        return True
    if tool_name in ("Bash", "PowerShell"):
        command = tool_input.get("command", "") or ""
        return bool(ENDPOINT_RE.search(command)) and bool(DELETE_MUTATION_RE.search(command))
    return False


def claim_in(text: str) -> bool:
    if COMMENT_MUTATION_RE.search(text):
        return True
    return bool(UPDATE_MUTATION_RE.search(text)) and bool(CLAIM_FIELD_RE.search(text))


def is_claim_bearing(command: str) -> bool:
    return bool(ENDPOINT_RE.search(command)) and claim_in(command)


def needs_ground_check(tool_name: str, tool_input: dict) -> bool:
    if CLAIM_TOOL_RE.match(tool_name):
        return True
    # A broker write (api_write, or a cc_api command) has no endpoint in its text: the service says it.
    if any(c.service == "linear" and is_write(c) and claim_in(body_text(c))
           for c in broker_calls_of(tool_name, tool_input)):
        return True
    if tool_name in ("Bash", "PowerShell"):
        return is_claim_bearing(tool_input.get("command", "") or "")
    return False


def main() -> None:
    payload = read_payload()
    tool_name = payload.get("tool_name", "") or ""
    tool_input = payload.get("tool_input") or {}

    if is_issue_delete(tool_name, tool_input):
        ask(
            "[linear-update-guard] This deletes a Linear ticket. skills/linear/SKILL.md allows a delete "
            "only on a ticket the dev created (creator.id equals his id) and there is no undo for the team, "
            "so confirm the creator first. Approve only if you have checked it."
        )

    if not needs_ground_check(tool_name, tool_input):
        sys.exit(0)

    if os.environ.get(OVERRIDE_ENV):
        sys.exit(0)

    if consume_fresh_marker(MARKER_DIR, MARKER_GLOB, FRESHNESS_SECONDS):
        sys.exit(0)

    deny(
        "[linear-update-guard] This Linear write rewrites ticket text, so it needs a ground "
        "check: no fresh marker. Run the ground check in refs/outbound-ground-check.md first. "
        "On an update the only hard stop is the claim being absent at the tracked branch - see "
        "its 'Updates are a different question' section. Moving state or self-assigning needs "
        f"no check. If the ground check itself is broken, set {OVERRIDE_ENV}=1 to bypass."
    )


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        sys.stderr.write(f"[linear-update-guard] hook error, failing open: {e}\n")
        sys.exit(0)
