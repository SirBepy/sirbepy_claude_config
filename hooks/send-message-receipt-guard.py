"""PreToolUse hook on send_message: deny text that says a ticket post happened
(posted, posting, sent, replied, commented) next to an sc-N or a Shortcut story
URL when this session holds no receipt for that story.

2026-11-20, sc-56680: the hub told Joe "The reply to Stevan is posting now" 7 s
after a bare subchat send, with no post behind it. The post did not happen for
10 hours. Conductor-side fixes cover the known paths; this is the model-side guard
for any future one.

A receipt for story N is one of, anywhere in this session's transcript:
  - a successful tool result of `kickoff.py comment` (`comment <id> on #N`) or
    `kickoff.py describe` (`#N description updated`),
  - a successful `mcp__shortcut__stories-create-comment` / `-update` result for N,
  - a hand-back or tool result (a finished sub's rider) whose line says Posted and
    that names N.

Fails CLOSED where it matters: a claim with no readable transcript is denied. An
unexpected error is denied only when the text already holds a claim next to a story
reference, so a bug here can never silence send_message for text that makes none.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

_HOOKS_DIR = Path(__file__).resolve().parent
if str(_HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(_HOOKS_DIR))

try:
    import _hookboot  # retries a shared module another session is mid-way through writing
    from _hooklib import read_payload, deny
    from _outbound_verify_transcript import tool_result_text, entry_strings
except Exception as e:
    sys.stderr.write(f"[send-message-receipt-guard] FATAL: cannot import _hooklib ({e}); blocking to avoid silently disabling this guard.\n")
    sys.exit(2)

GUARDED_SUFFIXES = {"send_message"}

STORY_RE = re.compile(r"(?i)\bsc-?(\d{3,})\b|shortcut\.com/[\w.-]+/story/(\d+)")
CLAIM_RE = re.compile(r"(?i)\b(?:post(?:ed|ing)|sent|repl(?:ied|ying)|comment(?:ed|ing))\b")
# A word right before the claim that makes it a negation or a plan, not a report.
NOT_A_CLAIM_BEFORE_RE = re.compile(
    r"(?i)\b(?:not|never|no|nothing|without|until|before|once|if|when|be|will|would|should|can|could|cannot|un|yet to)\W*(?:\w+\W+){0,1}$"
    r"|n't\W*(?:\w+\W+){0,1}$"
)
NEAR_CHARS = 80
LOOKBACK_CHARS = 30

COMMENT_RESULT_RE = re.compile(r"\bcomment\s+\d+\s+on\s+#(\d+)\b")
DESCRIBE_RESULT_RE = re.compile(r"#(\d+)\s+description updated\b")
POSTED_LINE_RE = re.compile(r"(?im)^[^\n]*\bPosted\b[^\n]*$")
SHORTCUT_WRITE_TOOL_RE = re.compile(r"(?:^|__)shortcut__stories-(?:create-comment|update)$")


def strings_in(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in strings_in(v)]
    if isinstance(value, list):
        return [s for v in value for s in strings_in(v)]
    return []


def claimed_stories(text: str) -> set[str]:
    """Story ids the text says a post happened on, per CLAIM_RE next to a story
    reference within NEAR_CHARS, ignoring a claim that is negated or a plan."""
    stories = [(m.start(), m.end(), m.group(1) or m.group(2)) for m in STORY_RE.finditer(text)]
    if not stories:
        return set()
    found = set()
    for claim in CLAIM_RE.finditer(text):
        before = text[max(0, claim.start() - LOOKBACK_CHARS):claim.start()]
        if NOT_A_CLAIM_BEFORE_RE.search(before):
            continue
        for start, end, story in stories:
            gap = claim.start() - end if claim.start() >= end else start - claim.end()
            if gap <= NEAR_CHARS:
                found.add(story)
    return found


def message_text(tool_input: dict) -> str:
    return "\n".join(strings_in({k: v for k, v in tool_input.items() if k != "kind"}))


def receipted_stories(transcript_path: str) -> set[str]:
    """Story ids this session's transcript holds a receipt for. Raises OSError when
    the transcript cannot be read."""
    receipts: set[str] = set()
    pending_shortcut: dict[str, str] = {}  # tool_use id -> story id
    kickoff_calls: set[str] = set()  # ids of Bash/PowerShell calls that ran kickoff.py
    with open(transcript_path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if not isinstance(entry, dict):
                continue
            content = (entry.get("message") or {}).get("content")
            blocks = content if isinstance(content, list) else []
            for block in blocks:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "tool_use" and block.get("id") and re.search(r"(?:^|__)(?:Bash|PowerShell)$", block.get("name") or "")                         and "kickoff.py" in str((block.get("input") or {}).get("command") or ""):
                    kickoff_calls.add(block["id"])
                elif block.get("type") == "tool_use" and SHORTCUT_WRITE_TOOL_RE.search(block.get("name") or ""):
                    story = (block.get("input") or {}).get("storyPublicId") or (block.get("input") or {}).get("story_id")
                    if story is not None and block.get("id"):
                        pending_shortcut[block["id"]] = str(story)
                elif block.get("type") == "tool_result" and not block.get("is_error"):
                    text = tool_result_text(block)
                    # Only a kickoff.py run's own output is a receipt: a Read or grep that
                    # happens to print "comment N on #M" is not a post.
                    if block.get("tool_use_id") in kickoff_calls:
                        for m in COMMENT_RESULT_RE.finditer(text):
                            receipts.add(m.group(1))
                        for m in DESCRIBE_RESULT_RE.finditer(text):
                            receipts.add(m.group(1))
                    story = pending_shortcut.get(block.get("tool_use_id") or "")
                    if story:
                        receipts.add(story)
                    receipts |= posted_rider_stories(text)
            # Hand-backs arrive as user text or as `attachment` entries; Claude's own
            # (assistant) text is never a receipt.
            if entry.get("type") != "assistant" and not any(isinstance(b, dict) and b.get("type") == "tool_result" for b in blocks):
                for text in entry_strings(entry):
                    receipts |= posted_rider_stories(text)
    return receipts


def posted_rider_stories(text: str) -> set[str]:
    """Stories named on a line that says Posted in a hand-back or tool result: a
    finished sub's verdict (`Posted`) next to the ticket it posted to."""
    out: set[str] = set()
    for line in POSTED_LINE_RE.findall(text):
        if re.search(r"(?i)\b(?:not|never|un)\W*posted\b|\bposted\s+nothing\b", line):
            continue
        for m in STORY_RE.finditer(line):
            out.add(m.group(1) or m.group(2))
    return out


def deny_unreceipted(stories: set[str], detail: str) -> None:
    ids = ", ".join(f"sc-{s}" for s in sorted(stories))
    deny(
        f"[send-message-receipt-guard] This message claims a ticket post on {ids}, but {detail}.\n"
        "Run the post and wait for its output (`kickoff.py comment` prints `comment <id> on #<N>`), "
        "or let the finished sub's verdict arrive, then send. If nothing went out, say what is true "
        "(\"draft ready, not sent\")."
    )


def check(payload: dict) -> None:
    tool_name = payload.get("tool_name", "") or ""
    if tool_name.rsplit("__", 1)[-1] not in GUARDED_SUFFIXES:
        sys.exit(0)

    stories = claimed_stories(message_text(payload.get("tool_input") or {}))
    if not stories:
        sys.exit(0)

    transcript_path = payload.get("transcript_path") or ""
    if not transcript_path:
        deny_unreceipted(stories, "the hook payload carries no transcript to look for a receipt in")
    try:
        have = receipted_stories(transcript_path)
    except OSError:
        deny_unreceipted(stories, "this session's transcript could not be read to look for a receipt")
    missing = stories - have
    if missing:
        deny_unreceipted(missing, "this session has no receipt for it (no `kickoff.py comment` result, no Shortcut comment result, no finished sub reporting it)")
    sys.exit(0)


def main() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass
    payload = read_payload()
    try:
        check(payload)
    except SystemExit:
        raise
    except Exception as e:
        # Closed only where the text already makes a claim; see the module docstring.
        stories = claimed_stories(message_text(payload.get("tool_input") or {}))
        if stories:
            deny_unreceipted(stories, f"the receipt check itself failed ({e})")
        sys.stderr.write(f"[send-message-receipt-guard] hook error, no claim in the text, allowing: {e}\n")
        sys.exit(0)


if __name__ == "__main__":
    main()
