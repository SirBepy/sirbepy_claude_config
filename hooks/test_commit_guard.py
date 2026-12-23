"""Self-test for commit-guard.py.

Run directly: python hooks/test_commit_guard.py
Exits 0 on all-pass, 1 on any failure, printing a PASS/FAIL line per case.

Covers is_git_commit_invocation's token-aware detection, then drives the
real guard.main() with a monkeypatched read_payload against a temp
MARKER_DIR/SESSION_MARKER_DIR - no subprocess, no live git, no network.
Per done/335's notes, marker-consume logic itself lives in
_hooklib.consume_fresh_marker and is exercised through the guard's own
constants (MARKER_GLOB, exclude_prefix) rather than re-testing _hooklib
directly. Deny-path assertions check only the exit code (2), never the
reworded bypass message (todo 463), so this suite stays decoupled from
prose.
"""

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import _testlib

guard = _testlib.load_module(
    "guard", Path(__file__).resolve().parent / "commit-guard.py"
)

# --- is_git_commit_invocation: token-aware, not a string search ---

INVOCATION_CASES = [
    ("git commit -m 'fix'", True, "plain git commit"),
    ("git commit-graph write", False, "commit-graph is not commit"),
    ("git -C C:/repo commit -m 'x'", True, "git -C <path> commit, value flag skipped"),
    ("git commit --message 'a big commit here'", True, "commit text inside message is fine"),
    ("echo \"git commit\"", False, "git commit only inside a quoted string, one token"),
    ("npm run build && git commit -m 'x'", True, "chained after an unrelated command"),
    ("git status", False, "unrelated git subcommand"),
    ("git --grep=\"commit\" log", False, "commit only inside a flag value"),
    # Review findings 2026-11-07: posix shlex ate the backslashes of an unquoted Windows
    # path, so the program no longer read as git, and a continuation split the call.
    ("C:\\Git\\git.exe commit -m x", True, "an unquoted Windows path to git.exe"),
    ("& C:\\Git\\git.exe commit -m x", True, "the call operator before an unquoted Windows path"),
    ("C:\\Git\\cmd\\git commit -m x", True, "an unquoted Windows path to git with no extension"),
    (".\\git.exe commit -m x", True, "a relative .\\git.exe"),
    ("git \\\ncommit -m x", True, "a bash continuation between git and commit (LF)"),
    ("git \\\r\ncommit -m x", True, "a bash continuation between git and commit (CRLF)"),
    ("git -C . \\\n  commit -m x", True, "a continuation after -C <path> before commit"),
    ("git -c a=b \\\ncommit -m x", True, "a continuation after -c <kv> before commit"),
    ("git `\ncommit -m x", True, "a PowerShell backtick continuation between git and commit"),
    ("git --config-env a=b commit -m x", True, "--config-env takes a separate value"),
    ("git --super-prefix x commit -m x", True, "--super-prefix takes a separate value"),
    ("git --attr-source HEAD commit -m x", True, "--attr-source takes a separate value"),
    # A terminator glued to the subcommand stays inside the shlex word; a subshell opener too.
    ("git commit; echo hi", True, "a semicolon glued to commit"),
    ("git commit&&echo hi", True, "an && glued to commit"),
    ("git commit|cat", True, "a pipe glued to commit"),
    ("git -C . commit;", True, "a glued semicolon after -C <path> commit"),
    ("(git commit -m x)", True, "a subshell around git commit"),
    ("$(git commit -m x)", True, "a command substitution around git commit"),
    ("echo `git commit -m x`", True, "a backtick substitution around git commit"),
    ("git commit-graph write;", False, "commit-graph with a glued semicolon is still not a commit"),
    # A terminator glued BEFORE the program word keeps `x;git` as one shlex word.
    ("echo x;git commit -m x", True, "a semicolon glued before git"),
    ("cd x&&git commit -m x", True, "an && glued before git"),
    ("git status;git commit -m x", True, "a semicolon between two git calls with no spaces"),
    ("true&git commit -m x", True, "a background & glued before git"),
    ("echo a|git commit -m x", True, "a pipe glued before git"),
    ("ls;(git commit -m x)", True, "a subshell after a glued semicolon"),
    ("git status;git log", False, "two read-only git calls with a glued semicolon"),
    ("git log --grep='a;b'", False, "a semicolon inside quotes is not a statement end"),
    ("echo \\'&&git commit -m x", True, "an escaped quote does not open a quote that hides a glued &&"),
    ("echo \\\";git commit -m x", True, "an escaped double quote does not hide a glued semicolon"),
    ("cd C:\\repo\\;git commit -m x", True, "a PowerShell path ending in a backslash before a glued semicolon"),
    ("cd C:\\repo\\|git commit -m x", True, "a PowerShell path ending in a backslash before a glued pipe"),
    ("`git commit`", True, "a backtick substitution closed right after the subcommand"),
    ("x=`git commit -m x`", True, "an assignment from a backtick substitution"),
    # Bash drops a backslash before an ordinary letter, so these are still `git commit`.
    ("g\\it commit -m x", True, "a backslash-escaped letter inside the program name"),
    ("git comm\\it -m x", True, "a backslash-escaped letter inside the subcommand"),
    ("git \\commit -m x", True, "a backslash before the subcommand"),
    ("gi\\\nt commit -m x", True, "a bash continuation inside the program name joins the letters"),
    ("git comm\\\r\nit -m x", True, "a bash continuation (CRLF) inside the subcommand joins the letters"),
    ("C:\\Git\\git.exe status", False, "an unquoted Windows git path with a read-only subcommand"),
    ("echo 'C:\\Git\\git.exe commit'", False, "a quoted path with commit inside one token is not a call"),
]


def check_invocation(case) -> bool:
    command, expected, label = case
    got = guard.is_git_commit_invocation(command)
    ok = got == expected
    print(f"{'PASS' if ok else 'FAIL'}: {label} (expected {expected}, got {got})")
    return ok


fails = _testlib.run_cases(INVOCATION_CASES, check_invocation)

# --- is_commit_landing_invocation: also catches the commit-tree + update-ref
# path split-hunks.py's own design note (todo 1085) flags as a bypass: a raw
# shell command landing a commit this way must gate the same as `git commit`.

LANDING_CASES = [
    (
        "git commit-tree deadbeef -p HEAD -m 'x' && git update-ref refs/heads/master new old",
        True,
        "commit-tree + update-ref to a branch ref lands a commit, must gate",
    ),
    # An unbalanced quote inside a heredoc / here-string body or a lone message used to make
    # shlex raise, which this guard read as "not a commit" and let through.
    ("git commit -F - <<'EOF'\nit's done\nEOF", True, "quoted heredoc whose body holds an apostrophe"),
    ("git commit -F - <<EOF\ndon't\nEOF", True, "bare heredoc whose body holds an apostrophe"),
    ("git commit -m @'\ndon't do it\n'@ -- a.py", True, "PowerShell here-string whose body holds an apostrophe"),
    ("git commit -m it's", True, "a message with a lone apostrophe still gates"),
    ("cd repo && git commit -m \"it's", True, "an unterminated quote after git commit still gates"),
    ("echo it's about git commit", False, "an unparseable command that only mentions git commit stays ungated"),
    ("git.exe commit -m x", True, "git.exe spelling is the same git"),
    ('"C:/Program Files/Git/cmd/git.exe" commit -m x', True, "a quoted full path to git.exe"),
    ("git.exe commit -m it's", True, "git.exe with a lone apostrophe, found by the regex fallback"),
    ('git -C "C:/a b" commit -m it\'s', True, "a quoted -C path with a space, found by the regex fallback"),
    ('git -c "user.name=a b" commit -m it\'s', True, "a quoted -c value with a space, found by the regex fallback"),
    ("FOO=1 git commit -m it's", True, "an env-var prefix before git, found by the regex fallback"),
    ("$env:A='1'; git commit -m it's", True, "an assignment ended by ; is a statement, not a prefix of git"),
    ("export X=y; git commit -m it's", True, "export X=y; then git commit"),
    ("\"C:/Program Files/Git/cmd/git.exe\" commit -m it's", True, "a quoted spaced git.exe path in the regex fallback"),
    ("git -c user.name=\"A B\" commit -m it's", True, "a -c key=\"a b\" value in the regex fallback"),
    ("FOO=\"a b\" git commit -m it's", True, "an env value holding a space in the regex fallback"),
    ("git --git-dir x commit -m it's", True, "a space-separated --git-dir value in the regex fallback"),
    ("env FOO=1 git commit -m it's", True, "env wrapper in the regex fallback"),
    ("echo it's done; /usr/bin/git commit -m x", True, "an earlier unbalanced quote must not hide a path-prefixed git"),
    ("echo it's done && C:/Git/cmd/git.exe commit -m x", True, "an earlier apostrophe before a Windows git.exe path"),
    ("echo it's; ./git commit -m x", True, "a relative ./git after an apostrophe"),
    ("\"git\" commit -m it's", True, "a double-quoted bare git in the regex fallback"),
    ("echo it's; & 'git' commit -m x", True, "a single-quoted bare git after the call operator"),
    ("echo 5\" tall; /usr/bin/git commit -m x", True, "an earlier stray double quote before a path-prefixed git"),
    ("sudo git commit -m it's", True, "sudo wrapper in the regex fallback"),
    ("git commit-tree deadbeef -p HEAD -m 'x'", True, "commit-tree alone still creates a commit object"),
    ("git update-ref refs/heads/feature new old", True, "update-ref straight to a branch ref"),
    ("git update-ref HEAD new old", True, "update-ref straight to HEAD"),
    ("git commit -m 'x'", True, "plain git commit still matches via this entrypoint too"),
    ("git update-ref --stdin", False, "update-ref --stdin reads refs from input, no branch positional here"),
    ("git update-ref refs/notes/commits new old", False, "update-ref to a non-branch ref is unrelated"),
    ("git log", False, "unrelated read-only git subcommand"),
    ("git update-ref -d refs/heads/old-branch", True, "deleting a branch ref still mutates history pointers"),
    (
        "git update-ref refs/notes/x a && git update-ref refs/heads/master b",
        True,
        "a branch-moving update-ref chained after a notes one still lands a commit",
    ),
    (
        "git update-ref refs/notes/x a && git update-ref refs/notes/y b",
        False,
        "two chained non-branch update-refs stay ungated",
    ),
    # Review findings 2026-11-07: the regex fallback (an unbalanced quote earlier in the
    # command makes shlex fail) missed wrappers, keywords and a few git spellings.
    ("git commit-tree abc;git update-ref HEAD abc", True, "commit-tree and update-ref glued by a semicolon"),
    ("cd x&&git update-ref refs/heads/main abc", True, "a branch update-ref glued after &&"),
    ("echo it's; env -i git commit -m x", True, "env -i wrapper in the regex fallback"),
    ("echo it's; env -u X git commit -m x", True, "env -u X wrapper in the regex fallback"),
    ("echo it's; xargs git commit -m x", True, "xargs wrapper in the regex fallback"),
    ("echo it's; if true; then git commit -m x; fi", True, "then-keyword in the regex fallback"),
    ("echo it's; ! git commit -m x", True, "negation in the regex fallback"),
    ("echo it's; `git commit -m x`", True, "backtick substitution in the regex fallback"),
    ("echo it's; x=a\\ b git commit -m x", True, "an assignment whose value holds an escaped space"),
    ("echo it's; git update-ref -m r HEAD abc", True, "update-ref -m <reason> before HEAD in the regex fallback"),
    ("echo it's; git --config-env a=b commit -m x", True, "--config-env value in the regex fallback"),
    ("echo it's; git --super-prefix x commit -m x", True, "--super-prefix value in the regex fallback"),
    ("echo it's; git \\\ncommit -m x", True, "a continuation in the regex fallback"),
    ("echo it's; gi\\\nt commit -m x", True, "a bash continuation inside the program name in the regex fallback"),
    ("echo it's; C:\\Git\\git.exe commit -m x", True, "a Windows path after an apostrophe"),
    ("echo it's about env git commit", False, "prose that mentions env git commit stays ungated"),
    ("echo it's; echo then git commit", False, "prose after echo that mentions then git commit stays ungated"),
    ("echo it's; git update-ref -m r refs/notes/x abc", False, "update-ref -m <reason> to a notes ref stays ungated"),
    ("C:\\Git\\git.exe commit-tree deadbeef -p HEAD -m x", True, "an unquoted Windows git.exe path with commit-tree"),
]


def check_landing(case) -> bool:
    command, expected, label = case
    got = guard.is_commit_landing_invocation(command)
    ok = got == expected
    print(f"{'PASS' if ok else 'FAIL'}: {label} (expected {expected}, got {got})")
    return ok


fails += _testlib.run_cases(LANDING_CASES, check_landing)

# --- extract_commit_pathspec: `--` pathspec resolution, chain-operator aware ---

PATHSPEC_CASES = [
    ("git commit -m 'x' -- a.py b.py", ["a.py", "b.py"], "plain pathspec after --"),
    ("git commit -m 'x'", None, "no -- separator means no resolvable pathspec"),
    (
        "bash gate.sh a.py ; git commit -m 'x' -- a.py",
        ["a.py"],
        "pathspec resolves from the commit's own -- , ignoring what precedes it",
    ),
    (
        "bash gate.sh a.py && git commit -m 'x' -- a.py",
        ["a.py"],
        "same resolution for the && form",
    ),
    (
        "git commit -m 'x' -- a.py && echo done",
        ["a.py"],
        "a chain operator after the pathspec stops the scan, not swallowed as a path",
    ),
    (
        "git commit -m @'\ndon't\n'@ -- a.py b.py",
        ["a.py", "b.py"],
        "the pathspec still resolves when a here-string body had to be masked to tokenize",
    ),
    # A redirection after the pathspec is not a path: the prefilter re-check ran on `2>` and exited 2.
    ("git commit -m x -- a.py 2>&1", ["a.py"], "a 2>&1 after the pathspec is not a path"),
    ("git commit -m x -- a.py > out.txt", ["a.py"], "a > redirect and its target are not paths"),
    ("git commit -m x -- a.py >out.txt", ["a.py"], "a glued >out.txt is not a path"),
    ("git commit -m x -- a.py 2>/dev/null", ["a.py"], "a glued 2>/dev/null is not a path"),
    ("git commit -m x -- a.py >> log.txt", ["a.py"], "a >> redirect is not a path"),
    ("git commit -m x -- a.py < in.txt", ["a.py"], "a < redirect is not a path"),
    # A path after a redirect is still committed by git, so it must still be prefilter-checked.
    ("git commit -m x -- a.py > out.txt b.py", ["a.py", "b.py"], "a path after a > redirect and its target is kept"),
    ("git commit -m x -- a.py >out.txt b.py", ["a.py", "b.py"], "a path after a glued >out.txt is kept"),
    ("git commit -m x -- a.py 2>&1 b.py", ["a.py", "b.py"], "a path after 2>&1 is kept"),
    ("git commit -m x -- a.py >&out.txt b.py", ["a.py", "b.py"], "a >&file redirect and its target are skipped"),
    ("git commit -m x -- a.py <<EOF b.py", ["a.py", "b.py"], "a heredoc operator and its tag are skipped"),
    ("git commit -m x -- >out b.py", ["b.py"], "a redirect before the first path is skipped"),
    ("git commit -m x -- a.py >&2 b.py && echo done", ["a.py", "b.py"], "a >&2 redirect is skipped and the chain operator still stops"),
]


def check_pathspec(case) -> bool:
    command, expected, label = case
    tokens = guard._tokenize(command)
    got = guard.extract_commit_pathspec(tokens)
    ok = got == expected
    print(f"{'PASS' if ok else 'FAIL'}: {label} (expected {expected}, got {got})")
    return ok


fails += _testlib.run_cases(PATHSPEC_CASES, check_pathspec)

# --- main() end to end, temp marker dirs only ---


def run_main(command: str, session_id: str = "", cwd: str = "", agent_id: str = "") -> int:
    payload = {"tool_input": {"command": command}, "session_id": session_id, "cwd": cwd}
    if agent_id:
        payload["agent_id"] = agent_id
    guard.read_payload = lambda: payload
    try:
        guard.main()
        return 0
    except SystemExit as e:
        return e.code


with tempfile.TemporaryDirectory() as tmp:
    tmpdir = Path(tmp)
    guard.MARKER_DIR = tmpdir
    guard.SESSION_MARKER_DIR = tmpdir / ".session-markers"
    guard.SESSION_MARKER_DIR.mkdir(parents=True)

    label = "raw git commit with no marker at all is blocked"
    got = run_main("git commit -m 'x'", session_id="sess-1")
    if not _testlib.report(got == 2, f"{label} (got exit={got})"):
        fails.append(label)

    for shape, command in (
        ("a bare heredoc message with an apostrophe", "git commit -F - <<'EOF'\nit's done\nEOF"),
        ("a PowerShell here-string message with an apostrophe", "git commit -m @'\ndon't\n'@ -- a.py"),
    ):
        label = f"raw git commit with {shape} and no marker is blocked"
        got = run_main(command, session_id="sess-1")
        if not _testlib.report(got == 2, f"{label} (got exit={got})"):
            fails.append(label)

    label = "a non-commit command needs no marker"
    got = run_main("git status", session_id="sess-1")
    if not _testlib.report(got == 0, f"{label} (got exit={got})"):
        fails.append(label)

    label = "a raw commit-tree + update-ref landing with no marker is blocked (todo 1085)"
    got = run_main(
        "git commit-tree deadbeef -p HEAD -m 'x' && git update-ref refs/heads/master new old",
        session_id="sess-1b",
    )
    if not _testlib.report(got == 2, f"{label} (got exit={got})"):
        fails.append(label)

    label = "a read-only update-ref to a non-branch ref needs no marker"
    got = run_main("git update-ref refs/notes/commits new old", session_id="sess-1c")
    if not _testlib.report(got == 0, f"{label} (got exit={got})"):
        fails.append(label)

    # Legacy per-commit marker: consumed on use.
    legacy_marker = tmpdir / ".commit-marker-abc123"
    legacy_marker.touch()
    label = "a fresh legacy .commit-marker is consumed and allows"
    got = run_main("git commit -m 'x'", session_id="sess-2")
    if not _testlib.report(got == 0, f"{label} (got exit={got})"):
        fails.append(label)
    label = "the legacy marker is deleted after being consumed"
    if not _testlib.report(not legacy_marker.exists(), label):
        fails.append(label)
    label = "the same session's next raw commit is blocked again, marker gone"
    got = run_main("git commit -m 'y'", session_id="sess-2")
    if not _testlib.report(got == 2, f"{label} (got exit={got})"):
        fails.append(label)

    # Session marker: never consumed, checked by exact session id.
    session_id = "sess-3"
    session_marker = guard.session_marker_path(session_id)
    session_marker.touch()
    label = "a session marker allows a commit for its exact session id"
    got = run_main("git commit -m 'x'", session_id=session_id)
    if not _testlib.report(got == 0, f"{label} (got exit={got})"):
        fails.append(label)
    label = "the session marker is NOT consumed, unlike the legacy one"
    if not _testlib.report(session_marker.exists(), label):
        fails.append(label)
    label = "a different session id does not see another session's marker"
    got = run_main("git commit -m 'x'", session_id="sess-4")
    if not _testlib.report(got == 2, f"{label} (got exit={got})"):
        fails.append(label)

    label = "a marked session's commit-tree + update-ref landing is allowed (split-hunks.py's own route stays unblocked)"
    got = run_main(
        "git commit-tree deadbeef -p HEAD -m 'x' && git update-ref refs/heads/master new old",
        session_id=session_id,
    )
    if not _testlib.report(got == 0, f"{label} (got exit={got})"):
        fails.append(label)

    # Legacy session marker fallback (pre todo-341 split location).
    legacy_session_id = "sess-5"
    legacy_session_marker = guard.legacy_session_marker_path(legacy_session_id)
    legacy_session_marker.touch()
    label = "a legacy-location session marker still allows its exact session"
    got = run_main("git commit -m 'x'", session_id=legacy_session_id)
    if not _testlib.report(got == 0, f"{label} (got exit={got})"):
        fails.append(label)

    # The legacy session marker's own filename must never satisfy the
    # legacy per-commit glob (exclude_prefix), or a live session marker
    # could be silently eaten by a stray raw commit from another session.
    label = "consume_fresh_marker excludes the legacy session-marker prefix"
    excluded = guard.consume_fresh_marker(
        tmpdir,
        guard.MARKER_GLOB,
        guard.FRESHNESS_SECONDS,
        exclude_prefix=guard.LEGACY_SESSION_MARKER_PREFIX,
    )
    if not _testlib.report(excluded is False, label):
        fails.append(label)

# --- a dispatched subagent must not commit on its parent's session marker -
# only a sanctioned per-commit marker can.

with tempfile.TemporaryDirectory() as tmp:
    tmpdir = Path(tmp)
    guard.MARKER_DIR = tmpdir
    guard.SESSION_MARKER_DIR = tmpdir / ".session-markers"
    guard.SESSION_MARKER_DIR.mkdir(parents=True)

    parent_session_id = "sess-parent-1148"
    guard.session_marker_path(parent_session_id).touch()

    label = "todo 1148: agent_id payload authorized only by the parent's session marker is denied"
    got = run_main("git commit -m 'x'", session_id=parent_session_id, agent_id="a1234abcd")
    if not _testlib.report(got == 2, f"{label} (got exit={got})"):
        fails.append(label)

    label = "todo 1148: a sanctioned per-commit marker still allows an agent_id payload"
    mega_marker = tmpdir / ".commit-marker-mega1"
    mega_marker.touch()
    got = run_main("git commit -m 'x'", session_id=parent_session_id, agent_id="a1234abcd")
    if not _testlib.report(got == 0, f"{label} (got exit={got})"):
        fails.append(label)
    label = "todo 1148: the per-commit marker is consumed same as the non-agent legacy path"
    if not _testlib.report(not mega_marker.exists(), label):
        fails.append(label)

    label = "todo 1148: a main-session payload (no agent_id) with its own marker is still allowed"
    got = run_main("git commit -m 'x'", session_id=parent_session_id)
    if not _testlib.report(got == 0, f"{label} (got exit={got})"):
        fails.append(label)

with tempfile.TemporaryDirectory() as tmp:
    tmpdir = Path(tmp)
    guard.MARKER_DIR = tmpdir
    guard.SESSION_MARKER_DIR = tmpdir / ".session-markers"
    guard.SESSION_MARKER_DIR.mkdir(parents=True)

    saved_bypass = os.environ.pop(guard.OVERRIDE_ENV, None)
    os.environ[guard.OVERRIDE_ENV] = "1"
    try:
        label = "bypass env var allows a raw commit with no marker at all"
        got = run_main("git commit -m 'x'", session_id="sess-6")
        if not _testlib.report(got == 0, f"{label} (got exit={got})"):
            fails.append(label)
    finally:
        os.environ.pop(guard.OVERRIDE_ENV, None)
        if saved_bypass is not None:
            os.environ[guard.OVERRIDE_ENV] = saved_bypass

# --- prefilter re-check: a real repo, a real gate run, todo 844 ---
# A marker-authorized commit chaining the gate with `;` must still block on a
# failing gate: the hook re-runs the gate itself, not the shell's exit status.

with tempfile.TemporaryDirectory() as tmp:
    repo = Path(tmp)
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
    (repo / "README.md").write_text("x\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, check=True)

    # An em dash trips em-dash.sh.
    # Written as an escape, never a literal: em-dash.sh's exempt marker only covers
    # .claude/todos/, so a literal one would make this file uncommittable.
    (repo / "noisy.py").write_text(
        "print('a \u2014 b')\n", encoding="utf-8"
    )
    (repo / "clean.py").write_text("print('ok')\n", encoding="utf-8")

    guard.MARKER_DIR = repo
    guard.SESSION_MARKER_DIR = repo / ".session-markers"
    guard.SESSION_MARKER_DIR.mkdir(parents=True)
    guard.session_marker_path("sess-gate").touch()

    label = "a `;`-chained commit is blocked when its own pathspec fails the gate"
    got = run_main(
        "bash prefilter-gate.sh noisy.py ; git commit -m 'x' -- noisy.py",
        session_id="sess-gate",
        cwd=str(repo),
    )
    if not _testlib.report(got == 2, f"{label} (got exit={got})"):
        fails.append(label)

    label = "a `;`-chained commit still lands when its own pathspec passes the gate"
    got = run_main(
        "bash prefilter-gate.sh clean.py ; git commit -m 'x' -- clean.py",
        session_id="sess-gate",
        cwd=str(repo),
    )
    if not _testlib.report(got == 0, f"{label} (got exit={got})"):
        fails.append(label)

    label = "the prescribed `&&` form still commits with no extra friction"
    got = run_main(
        "bash prefilter-gate.sh clean.py && git commit -m 'x' -- clean.py",
        session_id="sess-gate",
        cwd=str(repo),
    )
    if not _testlib.report(got == 0, f"{label} (got exit={got})"):
        fails.append(label)

    label = "a pathspec-less commit is not force-checked (fails open, decided: accepted gap, todo 868)"
    got = run_main("git commit -m 'x'", session_id="sess-gate", cwd=str(repo))
    if not _testlib.report(got == 0, f"{label} (got exit={got})"):
        fails.append(label)

# --- todo 917: an expired legacy marker is pruned on the next commit attempt ---
# even one that itself gets denied, since pruning happens before the
# allow/deny decision, not conditional on it.

with tempfile.TemporaryDirectory() as tmp:
    tmpdir = Path(tmp)
    guard.MARKER_DIR = tmpdir
    guard.SESSION_MARKER_DIR = tmpdir / ".session-markers"
    guard.SESSION_MARKER_DIR.mkdir(parents=True)

    expired_marker = tmpdir / ".commit-marker-long-dead"
    expired_marker.touch()
    old = time.time() - guard.FRESHNESS_SECONDS - 30
    os.utime(expired_marker, (old, old))

    label = "a commit attempt (even a denied one) prunes an already-expired legacy marker"
    got = run_main("git commit -m 'x'", session_id="sess-prune")
    pruned_ok = not expired_marker.exists()
    if not _testlib.report(got == 2 and pruned_ok, f"{label} (deny exit={got}, pruned={pruned_ok})"):
        fails.append(label)

# --- AI attribution: refused even from a session that holds a marker ---

with tempfile.TemporaryDirectory() as tmp:
    tmpdir = Path(tmp)
    guard.MARKER_DIR = tmpdir
    guard.SESSION_MARKER_DIR = tmpdir / ".session-markers"
    guard.SESSION_MARKER_DIR.mkdir(parents=True)
    (guard.SESSION_MARKER_DIR / "sess-attr").touch()

    for label, command, expect in (
        ("a Co-Authored-By: Claude trailer is refused",
         "git commit -m 'X' -m 'Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>'", 2),
        ("a trailer inside one multi-line -m is refused",
         "git commit -m 'X\n\nco-authored-by: Someone <a@anthropic.com>'", 2),
        ("a --message= Generated with Claude Code line is refused",
         "git commit --message='X Generated with [Claude Code](https://claude.com)'", 2),
        ("a trailer in the bundled -am form is refused",
         "git commit -am 'Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>'", 2),
        ("a trailer attached to a bundled -amVALUE is refused",
         "git commit '-amCo-Authored-By: Claude <noreply@anthropic.com>'", 2),
        ("a human Co-Authored-By is allowed",
         "git commit -m 'X' -m 'Co-Authored-By: Jane Doe <jane@example.com>'", 0),
        ("a subject that only mentions Claude in prose is allowed",
         "git commit -m 'FIX: Player Claude listener'", 0),
        ("a trailer in a here-string whose body holds an apostrophe is refused",
         "git commit -m @'\nfix it's thing\n\nCo-Authored-By: Claude Sonnet <noreply@anthropic.com>\n'@ -- a.py", 2),
        ("a trailer in a heredoc whose body holds an apostrophe is refused",
         "git commit -F - <<'EOF'\nfix it's thing\n\nCo-Authored-By: Claude <noreply@anthropic.com>\nEOF", 2),
        ("a trailer in a command shlex cannot parse is refused",
         "git commit -m it's -m 'Co-Authored-By: Claude <noreply@anthropic.com>'", 2),
        ("a trailer after an escaped newline in a printf pipe is refused",
         "printf 'x\\n\\nCo-Authored-By: Claude <noreply@anthropic.com>' | git commit -F -", 2),
        ("a PowerShell backtick-n trailer is refused",
         'git commit -m "x`n`nCo-Authored-By: Claude <noreply@anthropic.com>"', 2),
        ("a quoted Claude name in a heredoc trailer is refused",
         "git commit -F - <<'EOF'\nsubject\n\nCo-Authored-By: \"Claude\" <noreply@anthropic.com>\nEOF", 2),
        ("a rule being discussed in a subject is allowed",
         "git commit -m \"FIX: reject Co-Authored-By: Claude trailers\"", 0),
        # Review findings 2026-11-07: git accepts `=` in a trailer and --trailer carries one.
        ("a --trailer with = between token and value is refused",
         'git commit -m x --trailer "Co-Authored-By=Claude <a@b>"', 2),
        ("a --trailer=Token:Value attached form is refused",
         "git commit -m x --trailer=Co-Authored-By:Claude", 2),
        ("a --trailer with a human co-author is allowed",
         'git commit -m x --trailer "Co-Authored-By: Jane Doe <jane@example.com>"', 0),
        ("a subject that only discusses the Generated-with footer is allowed",
         'git commit -m "FIX: drop the Generated with Claude Code footer"', 0),
        ("a subject that quotes the footer without its link is allowed",
         'git commit -m "FIX: strip the Generated with [Claude Code] line from PR bodies"', 0),
        ("a footer line opening a body paragraph is refused",
         "git commit -m 'X' -m 'Generated with Claude Code'", 2),
        ("the emoji footer with its link is refused",
         "git commit -m 'X' -m '\U0001F916 Generated with [Claude Code](https://claude.com/claude-code)'", 2),
    ):
        got = run_main(command, session_id="sess-attr")
        if not _testlib.report(got == expect, f"{label} (got exit={got}, want {expect})"):
            fails.append(label)

    (tmpdir / "msg-ai.txt").write_text("X\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n", encoding="utf-8")
    (tmpdir / "msg-ok.txt").write_text("FIX: Player Claude listener\n", encoding="utf-8")
    for label, command, expect in (
        ("a trailer read from -F <file> is refused", "git commit -F msg-ai.txt", 2),
        ("a trailer read from --file=<file> is refused", "git commit --file=msg-ai.txt", 2),
        ("a clean -F <file> is allowed", "git commit -F msg-ok.txt", 0),
        ("a missing -F file is left to git", "git commit -F nope.txt", 0),
    ):
        got = run_main(command, session_id="sess-attr", cwd=str(tmpdir))
        if not _testlib.report(got == expect, f"{label} (got exit={got}, want {expect})"):
            fails.append(label)

sys.exit(_testlib.summarize(fails, style="count"))
