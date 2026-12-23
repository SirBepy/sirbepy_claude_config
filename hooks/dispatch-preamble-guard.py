"""PreToolUse hook: complete (or, when contradictory, block) an Agent/Task dispatch
whose prompt is missing one of the three always-required canonical-preamble
markers (todo 331).

A dispatch with missing markers is denied with the exact lines to append
(fill_lines()), never rewritten through `updatedInput`: auto mode refuses a call
a hook changed after it reviewed it (2026-12-02), so a rewrite cost a
refusal plus a full retype. A bare READ-ONLY DISPATCH (see is_bare_readonly())
passes unchanged. A READ-ONLY DISPATCH combined with a stage/commit line is a
contradiction only the author can resolve, so it is denied.

Verbatim-only by design: this checks three literal substrings and nothing else.
The conditional orphan-check line is deliberately NOT enforced here - deciding
whether a dispatch runs a dev server is a heuristic guess, and this repo killed
three guess-based hooks in one day over exactly that failure mode (see
.claude/todos/PLAN.md, "Hook doctrine"). Pure string comparison only.

The staging line accepts three literal options: "Stage your changes but do NOT
commit", "Leave all changes unstaged", or "Commit your own work with /commit"
(the last for a dispatch that is deliberately allowed to commit its own files).
A READ-ONLY DISPATCH may never combine with the first or third: it has nothing
to stage or commit.

Screenshot-id check has an explicit opt-out: a prompt containing the literal
line `READ-ONLY DISPATCH` is read-only by the orchestrator's own declaration,
so it skips the screenshot marker. See refs/builder-preamble.md.

Also checks the dispatch's own `model` input is present and non-empty (todo
799), same pure-presence shape as the prompt-marker checks above. Exempts
`subagent_type: "fork"`: a fork dispatch always inherits the parent model by
design, so it has no `model` param to give.
"""

from __future__ import annotations

import sys
from pathlib import Path

_HOOKS_DIR = Path(__file__).resolve().parent
if str(_HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(_HOOKS_DIR))

try:
    import _hookboot  # retries a shared module another session is mid-way through writing
    from _hooklib import read_payload, deny
except Exception as e:
    sys.stderr.write(f"[dispatch-preamble-guard] FATAL: cannot import _hooklib ({e}); blocking to avoid silently disabling this guard.\n")
    sys.exit(2)

DISPATCH_TOOLS = ("Agent", "Task")

STAGING_A = "Stage your changes but do NOT commit"
STAGING_B = "Leave all changes unstaged"
STAGING_C = "Commit your own work with /commit"
SCREENSHOT_MARKER = ".for_bepy/screenshots/"
READONLY_MARKER = "READ-ONLY DISPATCH"
# First sentence of the auto-background paragraph in refs/builder-preamble.md.
AUTO_BG_PHRASE = "The harness auto-backgrounds any command past 120 seconds"
# The compact dispatch shape tells the
# builder to read the preamble file and follow it VERBATIM instead of pasting it.
PREAMBLE_FILE = "builder-preamble.md"
READ_VERBATIM = "VERBATIM"
READONLY_REPLACEMENT_LINE = (
    "Leave all changes unstaged. Never run `git add`. "
    "The main agent will run /commit by pathspec after your report-back."
)


def missing_markers(prompt: str) -> list[str]:
    missing = []
    if STAGING_A not in prompt and STAGING_B not in prompt and STAGING_C not in prompt:
        missing.append(
            "staging line (\"Stage your changes but do NOT commit\", "
            "\"Leave all changes unstaged\", or \"Commit your own work with /commit\")"
        )
    if "run_in_background" not in prompt or "FORBIDDEN" not in prompt:
        missing.append("run_in_background ... FORBIDDEN line")
    # A one-line "run_in_background is FORBIDDEN" paraphrase satisfies the check
    # above yet drops the paragraph that tells a builder what to do when a
    # command auto-backgrounds (2026-10-13: a paraphrased preamble left a
    # builder parked ~45 minutes, ~410k tokens). Require the paragraph itself,
    # or the compact read-the-file shape that points the builder at it.
    elif not (AUTO_BG_PHRASE in prompt or (PREAMBLE_FILE in prompt and READ_VERBATIM in prompt)):
        missing.append(
            f"auto-background paragraph (\"{AUTO_BG_PHRASE}...\") from refs/builder-preamble.md, "
            f"or an instruction naming {PREAMBLE_FILE} to be followed {READ_VERBATIM}"
        )
    if READONLY_MARKER not in prompt and SCREENSHOT_MARKER not in prompt:
        missing.append(f"{SCREENSHOT_MARKER} id line (or the READ-ONLY DISPATCH opt-out)")
    # A READ-ONLY DISPATCH has nothing to stage - "Stage your changes" invites
    # exactly the `git add -A` it should never run (2026-10-08: a
    # /cleanup-memory deep-pass subagent staged two unrelated untracked files
    # this way). Use the always-true unstaged variant instead.
    if READONLY_MARKER in prompt and STAGING_A in prompt:
        missing.append(
            f"READ-ONLY DISPATCH combined with the \"{STAGING_A}\" staging line - "
            f"replace it with: \"{READONLY_REPLACEMENT_LINE}\""
        )
    # A read-only dispatch must never commit either.
    if READONLY_MARKER in prompt and STAGING_C in prompt:
        missing.append(
            f"READ-ONLY DISPATCH combined with the \"{STAGING_C}\" staging line - "
            f"a read-only dispatch must never commit; replace it with: \"{READONLY_REPLACEMENT_LINE}\""
        )
    return missing


def model_missing(tool_input: dict) -> bool:
    """True if `model` is absent/empty and this isn't a fork dispatch.

    A `subagent_type: "fork"` dispatch always inherits the parent model by
    design, so it legitimately has no `model` param - never flagged.
    """
    if tool_input.get("subagent_type") == "fork":
        return False
    return not (tool_input.get("model") or "").strip()


SCREENSHOT_LINE = (
    "If this dispatch captures screenshots, save them under `.for_bepy/screenshots/<id>/`, "
    "where `<id>` is the output of `~/.claude/tools/rename-session.ps1 -GetId`, run once "
    "(never a hand-picked folder name)."
)
# Used only when refs/builder-preamble.md cannot be read or parsed; still carries the
# three literals missing_markers() looks for (AUTO_BG_PHRASE, run_in_background, FORBIDDEN).
FALLBACK_BACKGROUND_PARAGRAPHS = (
    "The harness auto-backgrounds any command past 120 seconds whether you asked it to or not. "
    "When a command gets auto-backgrounded, read its log from disk, quote the tail, name the PID "
    "still running, and deliver your final report now. Do not start a `Monitor`. Do not end a "
    "turn on \"standing by\" or \"will report back\".\n\n"
    "Your final message is your entire return value. ALL commands run synchronously in the same "
    "tool call: `run_in_background` is FORBIDDEN in builder subagents, and so is `Monitor`. Any "
    "command that may exceed 120 seconds MUST pass an explicit `timeout` (up to 600000ms)."
)
BACKGROUND_PARAGRAPH_STARTS = (AUTO_BG_PHRASE, "Your final message is your entire return value")


def canonical_background_paragraphs() -> str:
    """The auto-background and final-message paragraphs of the fenced block in
    refs/builder-preamble.md, read at call time so the paste source stays the one
    place the wording lives. Falls back to FALLBACK_BACKGROUND_PARAGRAPHS."""
    try:
        text = (_HOOKS_DIR.parent / "refs" / "builder-preamble.md").read_text(encoding="utf-8")
        block = text.replace("\r\n", "\n").split("```")[1]
        found = [p.strip() for p in block.split("\n\n") if p.strip().startswith(BACKGROUND_PARAGRAPH_STARTS)]
        if len(found) == len(BACKGROUND_PARAGRAPH_STARTS):
            return "\n\n".join(found)
    except Exception:
        pass
    return FALLBACK_BACKGROUND_PARAGRAPHS


def fill_lines(tool_input: dict) -> list[str]:
    """The exact lines a dispatch is missing, ready to paste: the never-commit
    staging line, the canonical background paragraphs and a truthful
    screenshot-id instruction. Returned in a denial instead of applied through
    `updatedInput`: auto mode refuses any call a hook changed after it reviewed
    it (2026-12-02, 2026-12-07), so a rewrite cost a refusal plus a full retype.
    A READ-ONLY DISPATCH marker is never invented here: it also changes what the
    harness lets the subagent write."""
    prompt = tool_input.get("prompt", "") or ""
    adds = []
    if STAGING_A not in prompt and STAGING_B not in prompt and STAGING_C not in prompt:
        adds.append(READONLY_REPLACEMENT_LINE)
    has_bg_words = "run_in_background" in prompt and "FORBIDDEN" in prompt
    has_bg_paragraph = AUTO_BG_PHRASE in prompt or (PREAMBLE_FILE in prompt and READ_VERBATIM in prompt)
    if not (has_bg_words and has_bg_paragraph):
        adds.append(canonical_background_paragraphs())
    if READONLY_MARKER not in prompt and SCREENSHOT_MARKER not in prompt:
        adds.append(SCREENSHOT_LINE)
    return adds


def is_bare_readonly(tool_input: dict) -> bool:
    """A READ-ONLY DISPATCH with nothing to stage or commit passes unchanged:
    the declaration itself is the preamble, and a rewrite would make auto mode
    refuse the call. Still excluded: a staging/commit line (contradiction) and
    the `run_in_background ... FORBIDDEN` paraphrase without its paragraph, the
    2026-10-13 shape that parked a builder."""
    prompt = tool_input.get("prompt", "") or ""
    if READONLY_MARKER not in prompt or STAGING_A in prompt or STAGING_C in prompt:
        return False
    paraphrase = "run_in_background" in prompt and "FORBIDDEN" in prompt
    has_paragraph = AUTO_BG_PHRASE in prompt or (PREAMBLE_FILE in prompt and READ_VERBATIM in prompt)
    return not (paraphrase and not has_paragraph)


def force_utf8_stdio() -> None:
    """Hook stdio follows the Windows ANSI code page by default, which decoded a
    UTF-8 Croatian prompt as cp1250 mojibake (2026-12-07). The harness speaks UTF-8."""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass


def main() -> None:
    force_utf8_stdio()
    payload = read_payload()
    tool_name = payload.get("tool_name", "") or ""
    if tool_name not in DISPATCH_TOOLS:
        sys.exit(0)

    tool_input = payload.get("tool_input") or {}
    prompt = tool_input.get("prompt", "") or ""

    missing = missing_markers(prompt)
    if model_missing(tool_input):
        missing.append("model (must be passed explicitly, e.g. 'sonnet' - see CLAUDE.md's Subagent model section; exempt only for subagent_type: \"fork\")")
    if not missing:
        sys.exit(0)
    if is_bare_readonly(tool_input) and not model_missing(tool_input):
        sys.exit(0)

    reason = (
        "[dispatch-preamble-guard] Dispatch prompt is missing required preamble marker(s): "
        + "; ".join(missing)
        + ". Issue the Agent call again with these lines appended to the prompt "
        "(a READ-ONLY DISPATCH needs none of them):"
    )
    lines = fill_lines(tool_input)
    if lines:
        reason += "\n\n" + "\n\n".join(lines)
    if model_missing(tool_input):
        reason += "\n\nAlso pass model: 'sonnet'."
    deny(reason)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        sys.stderr.write(f"[dispatch-preamble-guard] hook error, failing open: {e}\n")
        sys.exit(0)
