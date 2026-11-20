"""Self-test for skills/auto-do-todos/build-dispatch.ps1.

Run directly: python tools/test_build_dispatch.py
Exits 0 on all-pass, 1 on any failure, printing a PASS/FAIL line per case.

Drives the real script via powershell.exe and asserts the three literal
markers hooks/dispatch-preamble-guard.py checks survive both output shapes
(-Compact and full), both staging-line variants (-SharedIndex or not), and
the ~/.claude working-dir branch. The composer never injects a commit
procedure: the builder stages or leaves unstaged and the orchestrator commits.

Never imports dispatch-preamble-guard.py directly - the markers are pure
literal substrings (see that hook's own STAGING_A/STAGING_B/SCREENSHOT_MARKER
constants), duplicating them here as plain strings is the actual contract a
composed prompt has to satisfy.
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "auto-do-todos" / "build-dispatch.ps1"
TIMEOUT_SECONDS = 60

STAGING_A = "Stage your changes but do NOT commit"
STAGING_B = "Leave all changes unstaged"
SCREENSHOT_MARKER = ".for_bepy/screenshots/"

fails = []


def run_script(*extra: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-File", str(SCRIPT), *extra],
        capture_output=True, text=True, timeout=TIMEOUT_SECONDS,
    )


def assert_markers_present(stdout: str, label: str) -> bool:
    missing = []
    if STAGING_A not in stdout and STAGING_B not in stdout:
        missing.append("staging line")
    if "run_in_background" not in stdout or "FORBIDDEN" not in stdout:
        missing.append("run_in_background/FORBIDDEN")
    if SCREENSHOT_MARKER not in stdout and "READ-ONLY DISPATCH" not in stdout:
        missing.append("screenshot-id marker")
    ok = not missing
    print(f"{'PASS' if ok else 'FAIL'}: {label}" + ("" if ok else f" (missing: {', '.join(missing)})"))
    if not ok:
        fails.append(label)
    return ok


def check(cond: bool, label: str) -> None:
    print(f"{'PASS' if cond else 'FAIL'}: {label}")
    if not cond:
        fails.append(label)


def main() -> int:
    # Case 1: -NoCommitBlock, no -CommitMessage/-ExpectedBranch at all - the
    # shape /auto-do-todos would use. Must succeed and must
    # carry all three guard markers from the preamble alone.
    r1 = run_script(
        "-Owned", "foo/bar.ts",
        "-OffLimits", "everything else in the repo",
        "-Task", "do the thing",
        "-Compact",
    )
    check(r1.returncode == 0, f"Compact exits 0 (stderr: {r1.stderr[:300]})")
    assert_markers_present(r1.stdout, "Compact carries all three guard markers")
    check(
        "COMMITTING IS PART OF YOUR JOB" not in r1.stdout,
        "Compact never injects a commit procedure",
    )
    check(STAGING_A in r1.stdout, "Compact defaults to the stage-don't-commit variant")

    # Case 2: -NoCommitBlock -SharedIndex selects the other documented
    # <STAGING_LINE> variant from refs/builder-preamble.md's own table.
    r2 = run_script(
        "-Owned", "foo/bar.ts",
        "-OffLimits", "everything else in the repo",
        "-Task", "do the thing",
        "-SharedIndex",
        "-Compact",
    )
    check(r2.returncode == 0, f"SharedIndex exits 0 (stderr: {r2.stderr[:300]})")
    check(STAGING_B in r2.stdout, "SharedIndex selects the leave-unstaged variant")

    # Case 3: -NoCommitBlock in the full (non-Compact) shape too.
    r3 = run_script(
        "-Owned", "foo/bar.ts",
        "-OffLimits", "everything else in the repo",
        "-Task", "do the thing",
    )
    check(r3.returncode == 0, f"full shape exits 0 (stderr: {r3.stderr[:300]})")
    assert_markers_present(r3.stdout, "full shape carries all three guard markers")
    check(
        "COMMITTING IS PART OF YOUR JOB" not in r3.stdout,
        "full shape never injects a commit procedure",
    )
    check("<WORKTREE_LINE>" not in r3.stdout,
          "full shape fills or drops every placeholder (no literal <WORKTREE_LINE>)")
    check("WORKTREE_LINE -> DELETE" in r1.stdout,
          "Compact shape tells the builder to drop the WORKTREE_LINE placeholder")

    # Case 4: the removed commit-block parameters are rejected loudly, never
    # silently ignored (a caller still passing them expects a commit procedure).
    for flag, value in (("-CommitMessage", "FIX: x"), ("-ExpectedBranch", "master"), ("-NoCommitBlock", None)):
        extra = [flag] + ([value] if value is not None else [])
        r4 = run_script(
            "-Owned", "foo/bar.ts",
            "-OffLimits", "everything else in the repo",
            "-Task", "do the thing",
            *extra,
        )
        check(r4.returncode != 0, f"removed parameter {flag} is rejected")

    # Case 6: -WorkingDir = the ~/.claude repo root ($inClaudeDir). The
    # WORKTREE_LINE removal re-joins lines with CRLF, and the GLOBAL_EDIT_BAN
    # removal after it must still match its line; otherwise the literal
    # placeholder ships in the builder prompt.
    r6 = run_script(
        "-Owned", "foo/bar.ts",
        "-OffLimits", "everything else in the repo",
        "-Task", "do the thing",
        "-WorkingDir", str(ROOT),
    )
    check(r6.returncode == 0, f"claude-dir WorkingDir exits 0 (stderr: {r6.stderr[:300]})")
    check("<GLOBAL_EDIT_BAN>" not in r6.stdout,
          "claude-dir WorkingDir drops the GLOBAL_EDIT_BAN line (no literal placeholder)")
    check("<WORKTREE_LINE>" not in r6.stdout,
          "claude-dir WorkingDir drops the WORKTREE_LINE line (no literal placeholder)")

    print()
    if fails:
        print(f"FAIL: {len(fails)} case(s) failed: {fails}")
        return 1
    print("OK: all build-dispatch.ps1 cases passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
