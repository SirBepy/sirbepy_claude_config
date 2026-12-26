"""PreToolUse hook: block Shortcut story CREATION unless the ground check passed.

`/ticket`'s ground check writes `.shortcut-marker-<suffix>` only when
its queries come back clean or soft. A hard-stop signal (a hit in Done/Testing, a merged
PR touching the same file, the asserted symptom already absent at origin) means the
marker is deliberately NOT written, so the create call dies here and the finding has to
go in front of the dev instead. Absence of a marker is the verdict.

REST carries most of the enforcement: SKILL.md says the Shortcut MCP is "frequently not
connected", so nearly every real creation is a curl/Invoke-RestMethod POST. A creation through
the Conductor token broker (the `api_write` tool or a `cc_api` command, see `_broker_calls.py`)
is the same create and is checked the same way. So is `kickoff.py create` (and `describe`, which
rewrites a story's text): the script POSTs from inside, so the command names no URL.

Deliberately a separate file from `hooks/shortcut-mutation-guard.py`:
that guard fail-closed denies when no `storyPublicId` is present, which is every
not-yet-created story, so adding `stories-create` to its matcher would kill all filing.

Override: set CLAUDE_SHORTCUT_CREATE_HOOK_BYPASS=1 if the ground check itself is broken.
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
    from _hooklib import read_payload, deny, consume_fresh_marker, FRESHNESS_SECONDS, OUTBOUND_MARKER_GLOB, without_display_segments
    from _outbound_window import window_denial
    from _python_http_write import SHORTCUT_HINT_RE, bulk_is_not_a_post, has_bare_stories_path, python_write_verbs, request_posts, runs_kickoff_write
    from _broker_calls import calls_of as broker_calls_of, is_shortcut_creation
except Exception as e:
    sys.stderr.write(f"[shortcut-create-guard] FATAL: cannot import _hooklib ({e}); blocking to avoid silently disabling this guard.\n")
    sys.exit(2)

MARKER_DIR = _HOOKS_DIR
# Shared with linear-create-guard.py. `.shortcut-marker*` is the legacy name, still accepted
# so instructions written before the 2026-08-18 split keep working.
MARKER_GLOBS = (OUTBOUND_MARKER_GLOB, ".shortcut-marker*")
OVERRIDE_ENV = "CLAUDE_SHORTCUT_CREATE_HOOK_BYPASS"
CREATE_TOOL = "mcp__shortcut__stories-create"

# The lookahead is load-bearing: it keeps `/stories/<id>` (update) and
# `/stories/<id>/comments` out, and `/api/v3/search/stories` never matches at all
# because the path segment order differs.
STORIES_URL_RE = re.compile(r"api\.app\.shortcut\.com/api/v3/stories(?P<bulk>/bulk)?(?=[\"'\s?&]|$)", re.IGNORECASE)
POST_VERB_RE = re.compile(r"(?:-X\s*POST\b|--request\s+POST\b|-Method\s+[\"']?Post\b)", re.IGNORECASE)
# curl posts on a bare -d unless -G turns the payload into a query string.
DATA_FLAG_RE = re.compile(r"(?:^|\s)(?:-d\b|--data(?:-raw|-binary|-urlencode)?\b)", re.IGNORECASE)
GET_FLAG_RE = re.compile(r"(?:^|\s)(?:-G\b|--get\b)", re.IGNORECASE)


# A python script often builds the URL from a base (`API + "/stories"`), so the full-URL regex
# above misses it; has_bare_stories_path finds the create path in that case.
def python_posts_to_stories(command: str) -> bool:
    return (
        "POST" in python_write_verbs(command)
        and bool(SHORTCUT_HINT_RE.search(command))
        and has_bare_stories_path(command)
    )


def posts_to_stories(command: str) -> bool:
    # Text that an echo, a grep or a commit message merely names (`echo "curl -X POST <url>"`) sends nothing.
    command = without_display_segments(command)
    if python_posts_to_stories(command):
        return True
    # `kickoff.py create` and `describe` POST/PUT inside the script, so no URL shows up in the command.
    if runs_kickoff_write(command):
        return True
    # `/stories/bulk` creates when POSTed; a PUT or DELETE there is a bulk update or delete, judged
    # from its own statement. Every URL counts, so a bulk PUT ahead of a real create hides nothing.
    urls = [m for m in STORIES_URL_RE.finditer(command) if not (m.group("bulk") and bulk_is_not_a_post(command, m.start()))]
    if not urls:
        return False
    # The word reader sees what the regexes over raw text cannot: a quoted or escaped verb flag, a
    # quoted verb, and the body flags `--json`, `-F`/`--form` and `-T`/`--upload-file`. The regexes stay
    # for what the word reader cannot parse (a URL inside a quoted command, unbalanced quotes).
    if any(request_posts(command, m.start()) for m in urls):
        return True
    if POST_VERB_RE.search(command):
        return True
    return bool(DATA_FLAG_RE.search(command)) and not GET_FLAG_RE.search(command)


def is_story_creation(tool_name: str, tool_input: dict) -> bool:
    if tool_name == CREATE_TOOL:
        return True
    # A broker write (the api_write tool, or a cc_api command) names no URL, so the string matchers
    # above never see it; its service and path say the same thing.
    if any(is_shortcut_creation(c) for c in broker_calls_of(tool_name, tool_input)):
        return True
    if tool_name in ("Bash", "PowerShell"):
        return posts_to_stories(tool_input.get("command", "") or "")
    return False


def main() -> None:
    payload = read_payload()
    tool_name = payload.get("tool_name", "") or ""
    tool_input = payload.get("tool_input") or {}

    if not is_story_creation(tool_name, tool_input):
        sys.exit(0)

    if os.environ.get(OVERRIDE_ENV):
        sys.exit(0)

    # Before the marker is consumed: a call denied for the hour must not spend the ground check.
    night = window_denial(payload, "Shortcut story creation")
    if night:
        deny(night)

    if any(consume_fresh_marker(MARKER_DIR, glob, FRESHNESS_SECONDS) for glob in MARKER_GLOBS):
        sys.exit(0)

    deny(
        "[shortcut-create-guard] Ticket creation blocked: no fresh ground-check marker. "
        "Run /ticket (its ground check, refs/outbound-ground-check.md) first; kickoff.py create and "
        "describe are transport only and need the same marker. "
        "If it returned a HARD STOP, that is the point - the work may already be done; "
        "put the hit in front of the dev instead of filing. "
        f"If the ground check itself is broken, set {OVERRIDE_ENV}=1 to bypass."
    )


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        sys.stderr.write(f"[shortcut-create-guard] hook error, failing open: {e}\n")
        sys.exit(0)
