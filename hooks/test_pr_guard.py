"""Self-test for pr-guard.py.

Run directly: python hooks/test_pr_guard.py
Exits 0 on all-pass, 1 on any failure, printing a PASS/FAIL line per case.

Covers gh_pr_action/cd_target's token-aware parsing, then drives the real
guard.main() with a monkeypatched read_payload against a temp MARKER_DIR -
no live gh, no subprocess, no network. pr_is_owned's own `gh pr view` call
is proven unreachable by monkeypatching `guard.shutil.which` to return None
(the function's own first early-return), and main()'s "edit, owned" path is
covered by monkeypatching guard.pr_is_owned itself rather than letting a
real one run. Deny-path assertions check only the exit code (2), never the
reworded bypass message (todo 463).
"""

import os
import sys
import tempfile
import types
from pathlib import Path

import _testlib

guard = _testlib.load_module(
    "guard", Path(__file__).resolve().parent / "pr-guard.py"
)

# --- gh_pr_action: token-aware, mutating action + target extraction ---

ACTION_CASES = [
    ("gh pr create --title x", ("create", None), "create with a flag right after, no target"),
    ("gh pr edit 123 --title y", ("edit", "123"), "edit with a numeric target"),
    ("gh pr view 123", ("view", "123"), "view is parsed too, just not mutating"),
    ("gh --repo owner/name pr create", ("create", None), "global --repo flag skipped"),
    ('echo "gh pr create"', None, "gh pr create only inside one quoted token"),
    ("gh issue create", None, "gh issue, not gh pr"),
    ("gh.exe pr create --title x", ("create", None), "gh.exe spelling is the same gh"),
    ('"C:\\Program Files\\GitHub CLI\\gh.exe" pr edit 7', ("edit", "7"), "a quoted full path to gh.exe"),
    ("gh pr comment 123 -b hi", ("comment", "123"), "comment is parsed, code-review's own path"),
    # Review finding 2026-11-07: posix shlex ate the backslashes of an unquoted Windows path.
    ("C:\\gh\\gh.exe pr create", ("create", None), "an unquoted Windows path to gh.exe"),
    ("& C:\\gh\\gh.exe pr edit 7", ("edit", "7"), "the call operator before an unquoted Windows gh path"),
    (".\\gh.exe pr create", ("create", None), "a relative .\\gh.exe"),
    ("gh \\\npr create", ("create", None), "a bash continuation between gh and pr"),
    ("gh `\r\npr edit 9", ("edit", "9"), "a PowerShell backtick continuation (CRLF)"),
    ("gh pr edit 5 --title x; gh pr create", ("create", None), "a create chained after an edit is the one reported"),
    ("gh pr edit 5 && gh pr create --fill", ("create", None), "an && create after an edit is the one reported"),
    ("gh pr create; echo hi", ("create", None), "a semicolon glued to the action ends the call, so the next word is no target"),
    ("gh pr create&&echo", ("create", None), "an && glued to the action"),
    ("cd x&&gh pr create", ("create", None), "an && glued before gh"),
    ("echo x;gh pr create", ("create", None), "a semicolon glued before gh"),
    ("gh pr view 5;gh pr create", ("create", None), "a create glued after a view"),
    ("gh pr edit 5;echo done", ("edit", "5"), "a glued semicolon ends the edit target"),
    ("gh pr view 'https://x/pull/1?a=1&b=2'", ("view", "https://x/pull/1?a=1&b=2"), "an ampersand inside quotes stays in the target"),
    ("gh pr -R o/r create", ("create", None), "-R after pr takes a value and is not the action"),
    ("(gh pr create)", ("create", None), "a subshell around gh pr create"),
    ("gh pr cre\\ate", ("create", None), "a backslash-escaped letter inside the action"),
    ("gh pr \\create", ("create", None), "a backslash before the action"),
    ("gh pr edit --title x 99", ("edit", "99"), "a PR number after flag-first edit options is the target"),
    ("gh pr edit --add-label bug 99", ("edit", "99"), "a PR number after a flag value is the target"),
    ("gh pr edit --milestone 3 99", ("edit", "99"), "a number-valued flag does not hide the real target"),
    ("gh pr edit --title x some-branch", ("edit", "some-branch"), "a branch name after flags is the target"),
    ("gh pr edit 99 -R other/repo", ("edit", "99"), "-R after the target is not the target"),
    ("gh pr edit --title x", ("edit", None), "a flag-only edit has no target (the current branch's PR)"),
    ("gh pr edit --title x https://github.com/o/r/pull/7", ("edit", "https://github.com/o/r/pull/7"), "a PR URL after flags is the target"),
    ("gh pr cre\\\nate", ("create", None), "a bash continuation inside the action joins the letters"),
    ("g\\\nh pr create", ("create", None), "a bash continuation inside the program name joins the letters"),
    ("g\\h pr create", ("create", None), "a backslash-escaped letter inside the program name"),
    ("gh pr view 1; gh pr create", ("create", None), "a mutating call after a read-only gh pr call is the one reported"),
    ("C:\\gh\\gh.exe issue list", None, "an unquoted Windows gh path with another command"),
]


def check_action(case) -> bool:
    command, expected, label = case
    got = guard.gh_pr_action(command)
    ok = got == expected
    print(f"{'PASS' if ok else 'FAIL'}: {label} (expected {expected}, got {got})")
    return ok


fails = _testlib.run_cases(ACTION_CASES, check_action)

# --- cd_target ---

CD_CASES = [
    ("cd /some/path && gh pr create", "/some/path", "leading cd is picked up"),
    ("gh pr create", None, "no cd at all"),
    ("cd C:\\repo\\sub && gh pr create", "C:\\repo\\sub", "a Windows cd target keeps its backslashes"),
]


def check_cd(case) -> bool:
    command, expected, label = case
    got = guard.cd_target(command)
    ok = got == expected
    print(f"{'PASS' if ok else 'FAIL'}: {label} (expected {expected}, got {got})")
    return ok


fails += _testlib.run_cases(CD_CASES, check_cd)

# --- pr_is_owned: proven to never reach a real subprocess ---

guard.shutil = types.SimpleNamespace(which=lambda name: None)
label = "pr_is_owned returns False with no gh binary found, no subprocess reached"
got = guard.pr_is_owned("123", "C:/repo", "gh pr edit 123")
if not _testlib.report(got is False, label):
    fails.append(label)

# --- main() end to end, temp marker dir only ---


def run_main(command: str) -> int:
    guard.read_payload = lambda: {"tool_input": {"command": command}, "cwd": "C:/repo"}
    try:
        guard.main()
        return 0
    except SystemExit as e:
        return e.code


with tempfile.TemporaryDirectory() as tmp:
    tmpdir = Path(tmp)
    guard.MARKER_DIR = tmpdir

    label = "gh pr view is read-only, never gated"
    got = run_main("gh pr view 123")
    if not _testlib.report(got == 0, f"{label} (got exit={got})"):
        fails.append(label)

    label = "gh pr comment is /code-review's own path, never gated here"
    got = run_main("gh pr comment 123 -b hi")
    if not _testlib.report(got == 0, f"{label} (got exit={got})"):
        fails.append(label)

    label = "gh pr create with no marker and no ownership stub is blocked"
    guard.pr_is_owned = lambda target, cwd, command, repo=None: False
    got = run_main("gh pr create --title x")
    if not _testlib.report(got == 2, f"{label} (got exit={got})"):
        fails.append(label)

    marker = tmpdir / ".pr-marker-abc"
    marker.touch()
    label = "a fresh .pr-marker is consumed and allows create"
    got = run_main("gh pr create --title x")
    if not _testlib.report(got == 0, f"{label} (got exit={got})"):
        fails.append(label)
    label = "the marker is deleted after being consumed"
    if not _testlib.report(not marker.exists(), label):
        fails.append(label)
    label = "the next create with the marker gone is blocked again"
    got = run_main("gh pr create --title x")
    if not _testlib.report(got == 2, f"{label} (got exit={got})"):
        fails.append(label)

    label = "edit is allowed with no marker when pr_is_owned (stubbed) says True"
    guard.pr_is_owned = lambda target, cwd, command, repo=None: True
    got = run_main("gh pr edit 123 --title y")
    if not _testlib.report(got == 0, f"{label} (got exit={got})"):
        fails.append(label)

    label = "edit is blocked with no marker when pr_is_owned (stubbed) says False"
    guard.pr_is_owned = lambda target, cwd, command, repo=None: False
    got = run_main("gh pr edit 123 --title y")
    if not _testlib.report(got == 2, f"{label} (got exit={got})"):
        fails.append(label)

    # Every edit target must be the dev's own, not only the first one.
    guard.pr_is_owned = lambda target, cwd, command, repo=None: target == "5"
    for command, expected, label in (
        ("gh pr edit 5; gh pr edit 99", 2, "a second edit target that is not owned blocks the call"),
        ("gh pr edit 99; gh pr edit 5", 2, "an unowned first edit target blocks the call"),
        ("gh pr edit 5 --title x && gh pr edit 99 --title y", 2, "an && chained unowned edit blocks the call"),
        ("gh pr edit 5 --title x; gh pr edit --title y 99", 2, "an unowned target placed after flags blocks the call"),
        ("gh pr edit --milestone 5 99", 2, "a number-valued flag naming an owned PR does not cover the real target"),
        ("gh pr edit --title x some-branch", 2, "an unowned branch-name target after flags blocks the call"),
        ("gh pr edit 5; gh pr edit 5", 0, "two edits of the same owned PR pass"),
        ("gh pr edit 5 --title y", 0, "a single owned edit still passes"),
    ):
        got = run_main(command)
        if not _testlib.report(got == expected, f"{label} (got exit={got})"):
            fails.append(label)

# The repo a command names reaches the ownership lookup: PR 99 of another repo is not
# PR 99 of the cwd's repo.
with tempfile.TemporaryDirectory() as tmp:
    guard.MARKER_DIR = Path(tmp)
    seen = []
    guard.pr_is_owned = lambda target, cwd, command, repo=None: seen.append((target, repo)) or True
    for command, expected, label in (
        ("gh pr edit 99 -R other/repo", [("99", "other/repo")], "-R after the target reaches the lookup"),
        ("gh pr edit 99 --repo=other/repo", [("99", "other/repo")], "--repo=value after the target reaches the lookup"),
        ("gh -R other/repo pr edit 99", [("99", "other/repo")], "-R before pr reaches the lookup"),
        ("gh pr edit 99 -Rother/repo", [("99", "other/repo")], "a glued -Rvalue after the target reaches the lookup"),
        ("gh -Rother/repo pr edit 99", [("99", "other/repo")], "a glued -Rvalue before pr reaches the lookup"),
        ("gh pr edit 99", [("99", None)], "no repo flag means the cwd's repo"),
        ("gh pr edit 99 --title x 2>&1", [("99", None)], "a 2>&1 redirect is not an edit target"),
        ("gh pr edit 99 2>/dev/null", [("99", None)], "a glued 2>file redirect is not an edit target"),
        ("gh pr edit 99 > out.txt", [("99", None)], "a bare > and its file are not edit targets"),
        ("gh pr edit 99 --body-file - < body.md", [("99", None)], "a bare < and its file are not edit targets"),
        ("gh pr edit 99 &>log.txt", [("99", None)], "a glued &>file redirect is not an edit target"),
    ):
        seen.clear()
        run_main(command)
        if not _testlib.report(seen == expected, f"{label} (got {seen})"):
            fails.append(label)

with tempfile.TemporaryDirectory() as tmp:
    tmpdir = Path(tmp)
    guard.MARKER_DIR = tmpdir
    guard.pr_is_owned = lambda target, cwd, command, repo=None: False

    saved_bypass = os.environ.pop(guard.OVERRIDE_ENV, None)
    os.environ[guard.OVERRIDE_ENV] = "1"
    try:
        label = "bypass env var allows a raw create with no marker at all"
        got = run_main("gh pr create --title x")
        if not _testlib.report(got == 0, f"{label} (got exit={got})"):
            fails.append(label)
    finally:
        os.environ.pop(guard.OVERRIDE_ENV, None)
        if saved_bypass is not None:
            os.environ[guard.OVERRIDE_ENV] = saved_bypass

sys.exit(_testlib.summarize(fails, style="count"))
