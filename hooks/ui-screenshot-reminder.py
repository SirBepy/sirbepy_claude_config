"""Stop hook (todo 326): remind Claude to show Joe a screenshot after a turn
that touched UI-ish files. Global, per CLAUDE.md's "UI & visual changes"
section - Joe wants this applied everywhere, not copied per-repo (2026-08-16,
supersedes todo 326's original zng-app/zng-biller scope).

Todo 821 (2026-08-31): the original design fired at most once per session
(a marker file suppressed every later call, session-wide, forever). Replaced
with a stateless compare: fire whenever the newest UI-ish changed file is
newer than the newest screenshot under .for_bepy/screenshots/, so a
screenshot taken then followed by further unshot UI edits fires again
instead of staying quiet for the rest of the session.

Todo 487 (2026-09-01): "changed files" used to mean the whole working tree's
`git diff`/untracked set, so any pre-existing dirty UI file (a peer session's
edit, or leftover dirt from an earlier turn) fired the reminder on a turn
that never touched it, including read-only turns. Attribution now comes from
the transcript's own tool_use blocks since the last real user message (the
same boundary em-dash-guard.py uses), so only files THIS turn's own
Edit/Write/MultiEdit/NotebookEdit calls touched can trigger it. The repo used
for the screenshot-freshness scan is resolved from the edited file's own git
root, not payload["cwd"] (which follows the last Bash cwd and can drift to a
different repo than the one actually edited).

A PNG on disk is not proof Joe saw it (a `test:view` harness once wrote 29
frames he never saw), so the mtime compare is only the cheap first gate: the
turn must also show a frame after its last UI edit (shown_after_last_ui_edit).

Non-blocking by design: any internal error must exit 0 silently (see the
bottom try/except), same as em-dash-guard. A missed reminder is fine; a
wedged Stop event is not.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

_HOOKS_DIR = Path(__file__).resolve().parent
if str(_HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(_HOOKS_DIR))

try:
    import _hookboot  # retries a shared module another session is mid-way through writing
    from _hooklib import git_repo_root, read_payload, iter_turn_tool_uses
except Exception as e:
    sys.stderr.write(f"[ui-screenshot-reminder] FATAL: cannot import _hooklib ({e}); failing open.\n")
    sys.exit(0)

SCREENSHOTS_DIRNAME = Path(".for_bepy") / "screenshots"

UI_EXTENSIONS = {".tsx", ".jsx", ".vue", ".svelte", ".css", ".scss", ".dart"}
UI_DIR_SEGMENTS = {"ui", "components", "widgets", "screens", "pages"}

REMINDER_TEXT = (
    "[ui-screenshot-reminder] This turn touched UI-ish files. Per CLAUDE.md's "
    "\"UI & visual changes\" rule: bring the app up via /supervised-run, give "
    "Joe the URL, and capture a screenshot through an isolated Claude-launched "
    "browser via SendUserFile, or /preview's image branch if this session has "
    "no SendUserFile - never raw window automation against Joe's own windows. "
    "Save it under .for_bepy/screenshots/<id>/, where <id> is the "
    "output of ~/.claude/tools/rename-session.ps1 -GetId. Skip this "
    "only if the change is pure logic/backend/config with no visual surface."
)


def is_ui_path(path: str) -> bool:
    normalized = path.replace("\\", "/")
    if Path(normalized).suffix.lower() in UI_EXTENSIONS:
        return True
    return any(part.lower() in UI_DIR_SEGMENTS for part in normalized.split("/"))


EDIT_TOOL_SUFFIXES = {"Edit", "Write", "MultiEdit", "NotebookEdit"}


def turn_edited_paths(transcript_path: str) -> list[str]:
    """File paths this turn's own Edit/Write/MultiEdit/NotebookEdit tool
    calls touched, read from the transcript instead of `git status` - the
    todo 487 fix: tree-wide dirt (a peer session's file, or a leftover dirty
    file from an earlier turn) can no longer be attributed to this turn.
    """
    if not transcript_path:
        return []
    paths: list[str] = []
    for name, tool_input in iter_turn_tool_uses(transcript_path):
        suffix = name.rsplit("__", 1)[-1] if "__" in name else name
        if suffix not in EDIT_TOOL_SUFFIXES:
            continue
        p = tool_input.get("file_path") or tool_input.get("notebook_path")
        if isinstance(p, str) and p:
            paths.append(p)
    return paths


SHOW_TOOL_SUFFIXES = {"show_preview", "SendUserFile"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}


def is_show_call(name: str, tool_input: dict) -> bool:
    """A tool call that puts an image in front of Joe: a preview push, a file
    send, or a Read of an image under a screenshots folder (the chat renders a
    Read image inline). Reading an arbitrary image elsewhere shows nothing of
    the change, so it does not count."""
    suffix = name.rsplit("__", 1)[-1] if "__" in name else name
    if suffix in SHOW_TOOL_SUFFIXES:
        return True
    if suffix != "Read":
        return False
    p = (tool_input.get("file_path") or "").replace("\\", "/")
    return Path(p).suffix.lower() in IMAGE_EXTENSIONS and "/.for_bepy/screenshots/" in p


def shown_after_last_ui_edit(transcript_path: str) -> bool:
    """True when this turn shows Joe a frame AFTER its last UI edit, judged by
    transcript order: a PNG a test harness wrote to disk was never seen, and a
    frame shown before a later edit no longer covers it."""
    if not transcript_path:
        return False
    last_ui = last_show = -1
    for i, (name, tool_input) in enumerate(iter_turn_tool_uses(transcript_path)):
        suffix = name.rsplit("__", 1)[-1] if "__" in name else name
        p = tool_input.get("file_path") or tool_input.get("notebook_path")
        if suffix in EDIT_TOOL_SUFFIXES and isinstance(p, str) and is_ui_path(p):
            last_ui = i
        if is_show_call(name, tool_input):
            last_show = i
    return last_show > last_ui


def newest_mtime(paths: list[Path]) -> float | None:
    """Newest mtime among `paths`, skipping any that no longer exist
    (deleted/renamed since the git listing was taken). None if all missing.
    """
    newest: float | None = None
    for p in paths:
        try:
            mtime = p.stat().st_mtime
        except OSError:
            continue
        if newest is None or mtime > newest:
            newest = mtime
    return newest


def newest_path(paths: list[Path]) -> Path | None:
    """The path with the newest mtime among `paths`, same skip semantics as
    newest_mtime. Used to pick which file's repo to scan for screenshots, so
    that repo matches the file actually driving ui_mtime.
    """
    newest_p: Path | None = None
    newest_m: float | None = None
    for p in paths:
        try:
            mtime = p.stat().st_mtime
        except OSError:
            continue
        if newest_m is None or mtime > newest_m:
            newest_m = mtime
            newest_p = p
    return newest_p


def newest_screenshot_mtime(cwd: str) -> float | None:
    """Newest .png mtime anywhere under `cwd`/.for_bepy/screenshots/, across
    every session subfolder - the hook has no reliable way to resolve its
    own session's screenshot-folder id, so it scans the whole tree rather
    than guessing one folder.
    """
    base = Path(cwd or ".") / SCREENSHOTS_DIRNAME
    if not base.is_dir():
        return None
    try:
        return newest_mtime(list(base.rglob("*.png")))
    except OSError:
        return None


def main() -> None:
    payload = read_payload()

    session_id = payload.get("session_id") or ""
    if not session_id:
        sys.exit(0)

    transcript_path = payload.get("transcript_path") or ""
    edited = turn_edited_paths(transcript_path)
    ui_files = [Path(p) for p in edited if is_ui_path(p)]
    ui_mtime = newest_mtime(ui_files)
    if ui_mtime is None:
        sys.exit(0)

    newest_ui_file = newest_path(ui_files)
    repo_root = git_repo_root(newest_ui_file.parent) or payload.get("cwd") or "."
    screenshot_mtime = newest_screenshot_mtime(repo_root)
    if screenshot_mtime is not None and screenshot_mtime >= ui_mtime and shown_after_last_ui_edit(transcript_path):
        sys.exit(0)

    print(json.dumps({"decision": "block", "reason": REMINDER_TEXT}))
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        sys.stderr.write(f"[ui-screenshot-reminder] hook error, failing open: {e}\n")
        sys.exit(0)
