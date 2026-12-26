"""Shared scaffold for the PreToolUse guard hooks (commit/pr/shell-content-
write/package-manager/flutter-workdir guards).

Holds what two or more guards share: payload I/O, deny/ask output, session
markers and transcript helpers. The shell-command parser lives in _shellparse.py
and is re-exported from here, so guards keep importing it from this module. `deny()` takes an
optional suffix so shell-content-write-guard's extra "use Write instead" tail
is representable without duplicating the function.

Callers import this via a loud try/except (see any guard's top few lines):
a broken/missing _hooklib must block hard, not let every guard go quiet.
Each caller first does `import _hookboot`, which retries a half-written
_hooklib once after a short sleep (a session mid-edit clears well inside it).

dev-backend-guard.py's matcher (`^(Bash|PowerShell)$`) is broad: a broken
symbol here blocks every Bash/PowerShell call in every session (todo 850).
There is NO in-session escape: the Write/Edit guards (secret-write-guard.py
and others) fail closed on the same import, so a genuinely broken file blocks
Bash, PowerShell, Write and Edit together. Repair it from a terminal outside
Claude Code (`git -C ~/.claude checkout -- hooks/_hooklib.py`), and write this
file in ONE Write call so no reader ever sees it half-finished.
"""

# Defers annotation evaluation so `str | None` annotations import on Python 3.9 (all macOS ships).
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

from _shellparse import (  # noqa: F401  (re-exported: guards import these from _hooklib)
    HEREDOC_BODY_RE, HERESTRING_BODY_RE, NON_BASH_SHELL_NAMES, QUOTED_HEREDOC_BODY_RE,
    SHELL_WRAPPER_NAMES, basename, build_executor_regex, command_word, flatten_tokens,
    join_bash_continuations, join_line_continuations, nested_command_bodies, shell_word_variants,
    split_command_segments, split_gate_segments, split_gate_segments_deep, split_shell_words,
    strip_quotes, substitution_bodies, tokenize_segment, with_wrapper_bodies,
    without_display_segments, wrapper_command_bodies,
)

# Shared across all six guards; verified byte-identical before the move (todo 380).
FRESHNESS_SECONDS = 120
OUTBOUND_MARKER_GLOB = ".outbound-marker*"

# Shared by every guard that resolves a git root (todo 874: was three
# separate GIT_TIMEOUT_SECONDS=10 constants and two repo_root() copies).
GIT_TIMEOUT_SECONDS = 10

# Git global flags that consume a separate following token. Every guard that
# walks past `git <flags> <subcommand>` imports this one set: a flag missing
# from a copy lets `git --attr-source HEAD -C <other> ...` hide the `-C`.
GIT_VALUE_FLAGS = frozenset({
    "-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path",
    "--config-env", "--super-prefix", "--attr-source",
})

# Per-platform claim-bearing field names (todo 381). A write to one of these fields
# asserts something about the code; a state move or self-assign does not, so it stays
# ungated. Kept as its own mapping, never merged into the freshness constants above -
# each guard derives its own matcher (dict-key check or regex) from its own tuple here.
CLAIM_FIELDS = {
    "shortcut": ("name", "description", "text"),
    "linear": ("title", "description"),
}


def read_payload() -> dict:
    """Read stdin, strip a leading BOM, parse as JSON.

    Raises on genuinely malformed input - never substitutes a silent
    default, so a parse failure surfaces through the caller's own
    fail-open/fail-loud handling instead of vanishing here.
    """
    raw = sys.stdin.read()
    return json.loads(raw.lstrip("﻿") or "{}")


def deny(reason: str, suffix: str = "") -> None:
    sys.stderr.write(reason + suffix + "\n")
    sys.exit(2)


def allow_with_warning(reason: str) -> None:
    """Advisory PreToolUse 'allow' decision carrying `reason`: JSON on
    stdout, exit 0. The tool call proceeds either way - unlike ask()/deny(),
    this only surfaces `reason` to the transcript.
    """
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "permissionDecisionReason": reason,
        }
    }))
    sys.exit(0)


def ask(reason: str) -> None:
    """Emit an advisory PreToolUse 'ask' decision: JSON on stdout, exit 0.

    Not exit 2 - that is deny()'s hard-block path. The harness only reads
    permissionDecision:"ask" from stdout when the process exits 0.
    """
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": reason,
        }
    }))
    sys.exit(0)


def is_agent_call(payload: dict) -> bool:
    """True when this hook call came from a dispatched agent, not the
    top-level orchestrator session. `agent_id` is present in the payload if,
    and only if, the call comes from a dispatched agent (probed 2026-09-10,
    re-verified 2026-09-11)."""
    return bool(payload.get("agent_id"))


def is_program(tok: str, name: str) -> bool:
    """True when `tok` launches the program `name`, however it is spelled:
    `git`, `git.exe`, or a full path to either. `name` is lowercase."""
    return basename(tok).removesuffix(".exe") == name


# Chars that legitimately precede a new command/statement. A regex match is
# only treated as a real invocation when it sits right after one of these
# (or at the very start), so a keyword inside a quoted string or prose never
# counts. Was byte-identical in cargo-test-pipe-guard.py/shell-content-write-guard.py.
COMMAND_START_RE = re.compile(r"(?:^|[|;&(){\n])\s*$")


def is_command_position(text: str, idx: int) -> bool:
    return bool(COMMAND_START_RE.search(text[:idx]))


def tokenize_command(command: str) -> list[str]:
    """Shell-tokenize a whole command (todo 893). posix=False keeps Windows
    backslash paths intact; quotes are stripped manually since posix=False
    otherwise leaves them attached. For dev-server-guard/package-manager-
    guard, both already documented as failing open on any hook error: an
    unbalanced-quote ValueError falls back to a naive whitespace split
    rather than an empty list, so pattern matching still gets a shot.
    """
    try:
        return [strip_quotes(t) for t in shlex.split(command, posix=False)]
    except ValueError:
        return command.split()


_MSYS_DRIVE_RE = re.compile(r"^/([A-Za-z])(/.*)?$")


def normalize_msys_path(path) -> str:
    """Git Bash spells a drive path `/c/Users/x`; native Windows Python and git
    read that as a `c` folder at the root of the current drive, which does not exist. Rewrites
    it to `C:/Users/x` on Windows so a `cd /c/...` in a Bash-tool command
    resolves to the repo it really targets. Any other path is returned as is."""
    path = str(path)
    m = _MSYS_DRIVE_RE.match(path) if os.name == "nt" else None
    return f"{m.group(1).upper()}:{m.group(2) or '/'}" if m else path


def git_repo_root(path) -> str | None:
    """Git toplevel containing `path`, or None if `path` doesn't exist,
    isn't inside a repo, or git fails/times out. Shared resolver (todo 874)
    so a timeout bump or a failure-mode fix lands once for every caller.
    A Git Bash `/c/...` drive path is accepted (see normalize_msys_path).
    """
    path = normalize_msys_path(path)
    if not path or not os.path.isdir(path):
        return None
    try:
        proc = subprocess.run(
            ["git", "-C", path, "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout.strip() or None


def git_common_dir(path) -> str | None:
    """Absolute git common dir (the MAIN checkout's `.git`) containing
    `path`, or None if `path` doesn't exist, isn't inside a repo, or git
    fails/times out. In a linked worktree this resolves to the main
    checkout's `.git`, distinct from the worktree's own `--git-dir`
    (`<main>/.git/worktrees/<name>`); in the main checkout itself it is the
    same directory `git_repo_root` resolves to, one level deeper. Verified
    empirically (2026-09-10): a linked worktree prints an absolute path
    here, the main checkout prints a bare relative `.git`, so the relative
    case is joined onto `path` before resolving. Used to tell a session's
    own linked worktree apart from an unrelated repo without matching on
    directory names (todo 966).
    """
    path = normalize_msys_path(path)
    if not path or not os.path.isdir(path):
        return None
    try:
        proc = subprocess.run(
            ["git", "-C", path, "rev-parse", "--git-common-dir"],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    out = proc.stdout.strip()
    if not out:
        return None
    common = Path(out)
    if not common.is_absolute():
        common = Path(path) / common
    try:
        return str(common.resolve())
    except OSError:
        return str(common)


def oldest_fresh_marker(
    marker_dir: Path,
    glob_pattern: str,
    freshness_seconds: int,
    exclude_prefix: str | None = None,
) -> Path | None:
    """Oldest marker in `marker_dir` matching `glob_pattern` still within
    the freshness window, or None. Oldest-first so a session that's been
    waiting longest gets consumed first, leaving newer (likely concurrent-
    session) markers alone. `exclude_prefix` skips names like a session
    marker prefix that must never be consumed here.
    """
    now = time.time()
    candidates = []
    for path in marker_dir.glob(glob_pattern):
        if exclude_prefix and path.name.startswith(exclude_prefix):
            continue
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if now - mtime <= freshness_seconds:
            candidates.append((mtime, path))
    if not candidates:
        return None
    candidates.sort(key=lambda pair: pair[0])
    return candidates[0][1]


def consume_fresh_marker(
    marker_dir: Path,
    glob_pattern: str,
    freshness_seconds: int,
    exclude_prefix: str | None = None,
) -> bool:
    """Find the oldest fresh marker and delete it. Returns True (allow) if one
    existed, False (fall through to deny) otherwise.

    The unlink's OSError is swallowed on purpose: a concurrent session may
    have already consumed the same marker file, and losing that race is not
    an error, it just means this call falls through to the deny path below.
    """
    marker = oldest_fresh_marker(marker_dir, glob_pattern, freshness_seconds, exclude_prefix)
    if marker is None:
        return False
    try:
        marker.unlink()
    except OSError:
        pass
    return True


def is_tool_result_entry(entry: dict) -> bool:
    """A tool_result is wrapped in a `type: user` entry in this transcript
    format, distinguishable from a real human prompt only by content shape:
    its `message.content` is a list of blocks carrying `type: tool_result`."""
    if entry.get("type") != "user":
        return False
    content = (entry.get("message", {}) or {}).get("content")
    if not isinstance(content, list):
        return False
    return any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content)


def _entry_text(entry: dict) -> str:
    """Flatten a transcript entry's `message.content` to plain text,
    whether it is a bare string or a list of blocks (text blocks only -
    tool_result/tool_use blocks carry no `text` key and are skipped)."""
    content = (entry.get("message", {}) or {}).get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"
        )
    return ""


# Prefixes marking a `type: user` transcript entry the harness injected
# mid-turn rather than a human/queued prompt: a cross-session subagent
# hand-back relay or a background-task completion notification. Neither
# starts a new human turn, so a turn-boundary scan must look past one rather
# than treating it as "this turn" starting here (todo 1081 - a send_message
# made before one of these arrived was getting hidden, falsely tripping the
# silent-turn counter in send-message-stop-guard.py even though the turn DID
# send). `<agent-message from="...">` is the same hand-back marker
# hooks/_outbound_verify_transcript.py's AGENT_MESSAGE_RE already parses,
# confirmed against a real transcript (session 6a91451f, lines 392 and 603).
# Two prefixes stay boundaries on purpose. "Stop hook feedback:" does:
# Stop hooks that never check stop_hook_active (ui-screenshot-reminder.py)
# rely on it closing the window, or an edit before it re-blocks every Stop,
# and a stale send_message before it must not keep re-triggering the
# send-message guard's content checks. The `[daemon-meta]` peer-relay prefix
# does too: the Stop guard's relay exemption (todo 410/1032) depends on a
# relay-only turn counting as its own turn.
_INJECTED_USER_ENTRY_RE = re.compile(
    r"^(?:Another Claude session sent a message:\s*<agent-message\b"
    r"|<task-notification>)"
)


def is_injected_user_entry(entry: dict) -> bool:
    """True if a `type: user` entry is a harness-injected mid-turn
    notification (see _INJECTED_USER_ENTRY_RE) rather than a real human or
    queued prompt. Checked alongside `is_tool_result_entry` wherever a turn
    boundary is scanned - neither alone covers both non-boundary shapes."""
    if entry.get("type") != "user":
        return False
    return bool(_INJECTED_USER_ENTRY_RE.match(_entry_text(entry).lstrip()))


def iter_turn_tool_calls(transcript_path: str):
    """Yield (name, input, is_error) for tool_use blocks in assistant entries
    after the most recent REAL user entry (not a tool_result, not a
    harness-injected mid-turn notification), an approximation of "this turn".

    is_error is True when the matching tool_result (paired by tool_use_id)
    carries `is_error: true`, False when it carries a result without it, and
    None when the transcript holds no result for the call yet (a call still
    in flight, or a transcript flushed before its result). Callers that let a
    call's mere presence switch a gate off should treat only True as "did not
    take effect".
    """
    path = Path(transcript_path)
    if not path.exists():
        return
    entries = []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    last_user_idx = -1
    for i, e in enumerate(entries):
        if e.get("type") == "user" and not is_tool_result_entry(e) and not is_injected_user_entry(e):
            last_user_idx = i
    turn = entries[last_user_idx + 1:]
    errored = {}
    for e in turn:
        if e.get("type") != "user":
            continue
        content = (e.get("message", {}) or {}).get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if isinstance(block, dict) and block.get("type") == "tool_result" and block.get("tool_use_id"):
                errored[block["tool_use_id"]] = bool(block.get("is_error"))
    for e in turn:
        if e.get("type") != "assistant":
            continue
        content = (e.get("message", {}) or {}).get("content", []) or []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                yield block.get("name") or "", (block.get("input") or {}), errored.get(block.get("id"))


def iter_turn_tool_uses(transcript_path: str):
    """Yield (name, input) for this turn's tool_use blocks; see
    iter_turn_tool_calls for the turn scoping."""
    for name, tool_input, _is_error in iter_turn_tool_calls(transcript_path):
        yield name, tool_input


# Programs that take a heredoc as text (a commit message, a PR body, a printed block) and run none of it.
# An allow-list: any other receiver (an interpreter, `tee` writing a script, a wrapper) keeps its body.
_INERT_HEREDOC_RECEIVERS = {"cat", "git", "gh"}


def without_inert_heredoc_bodies(command: str) -> str:
    """`command` with the body and closing tag of each heredoc removed that only an inert receiver
    reads (`git commit -F - <<EOF`, `$(cat <<'EOF'` in a commit message), so a line of it that names
    a script is prose. A body stays when the receiver is not one of those, or when the opener line
    goes on to pipe or redirect (`cat <<EOF | bash`, `cat <<EOF > s.sh`: a script run now or later)."""
    out, cursor = [], 0
    for m in HEREDOC_BODY_RE.finditer(command):
        first_line = m.group(0).split("\n", 1)[0]
        before = command[command.rfind("\n", 0, m.start()) + 1:m.start()]
        after = first_line[first_line.index("<<") + 2:]
        words = re.split(r"\$\(|`|[;&|(]", before)[-1].split()
        while words and re.match(r"\w+=", words[0]):
            words.pop(0)
        receiver = basename(words[0]).removesuffix(".exe").lower() if words else ""
        if receiver not in _INERT_HEREDOC_RECEIVERS or re.search(r"[|>&;`]|\$\(", after):
            continue
        # An unquoted tag lets the shell expand `$(...)` and backticks in the body, which RUN there.
        if not re.search(r"<<-?\s*['\"\\]", first_line) and re.search(r"\$\(|`", m.group(0)[len(first_line):]):
            continue
        out.append(command[cursor:m.start()] + first_line)
        cursor = m.end()
    return "".join(out) + command[cursor:]


# Keep this the LAST statement. _hookboot treats a module without it as a file
# another session is still writing (empty, or cut at a statement boundary, both
# of which import cleanly) and retries instead of letting a hook's
# `from _hooklib import ...` fail on a missing name.
_HOOKLIB_COMPLETE = True
