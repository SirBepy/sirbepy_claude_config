"""Self-test for tools/red-check.ps1 (todos pc-1376, pc-1352, pc-1369).

Run directly: python3 tools/test_red_check.py
Exits 0 on all-pass, 1 on any failure, printing a PASS/FAIL line per case.

Drives the real script through pwsh (or powershell.exe) against throwaway git repos built
under tempfile. RED_CHECK_SCRIPT points the suite at another copy of the script, which is how
each case is proven red against the pre-fix version.

Not covered on macOS: the Windows junction branch (New-Item -ItemType Junction and the
safe-remove-worktree.ps1 teardown) only runs on Windows, where the reparse-point hazard is
real. The symlink branch exercises the same "target survives teardown" contract here.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "hooks"))

import _testlib  # noqa: E402

SCRIPT = Path(os.environ.get("RED_CHECK_SCRIPT", str(ROOT / "tools" / "red-check.ps1")))
SHELL = (shutil.which("pwsh") or str(Path.home() / ".local" / "bin" / "pwsh")
         if os.name != "nt" else shutil.which("pwsh") or "powershell.exe")
TIMEOUT = 120
PY = sys.executable

# macOS TMPDIR is a /var -> /private/var symlink; git reports the real path, and the script
# compares against it.
tempfile.tempdir = str(Path(tempfile.gettempdir()).resolve())

fails = []


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True,
                   timeout=TIMEOUT)


def make_repo(base: Path) -> Path:
    repo = base / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "user.name", "t")
    git(repo, "config", "commit.gpgsign", "false")
    (repo / "fix.py").write_text("VALUE = 1\n")
    (repo / "README.md").write_text("x\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "init")
    (repo / "fix.py").write_text("VALUE = 2\n")  # the uncommitted fix
    return repo


def red_check(repo: Path, test_command: str, *extra: str, fix: str = "fix.py"):
    cmd = [SHELL, "-NoProfile", "-NonInteractive", "-File", str(SCRIPT),
           "-FixPaths", fix, "-TestCommand", test_command, *extra]
    return subprocess.run(cmd, cwd=str(repo), capture_output=True, text=True, timeout=TIMEOUT)


def py(code: str) -> str:
    # Single-quoted PowerShell string around a python -c program; no single quotes inside.
    return f"& '{PY}' -c '{code}'"


def check(ok: bool, label: str) -> None:
    if not _testlib.report(ok, label):
        fails.append(label)


def worktrees_left(repo: Path) -> int:
    out = subprocess.run(["git", "-C", str(repo), "worktree", "list", "--porcelain"],
                         capture_output=True, text=True).stdout
    return out.count("worktree ") - 1


def case_untracked_dir_is_copied(base: Path):
    # pc-1376: a wholly untracked directory used to be copied as an empty folder.
    repo = make_repo(base)
    d = repo / "newtests" / "deep"
    d.mkdir(parents=True)
    (d / "test_new.py").write_text(
        "import sys\nfrom pathlib import Path\n"
        "sys.path.insert(0, str(Path(__file__).resolve().parents[2]))\n"
        "import fix\nassert fix.VALUE == 2, 'pre-fix value'\n")
    r = red_check(repo, f"& '{PY}' newtests/deep/test_new.py")
    out = r.stdout + r.stderr
    check(r.returncode == 0 and "RED confirmed" in out and "pre-fix value" in out,
          "untracked test directory reaches the pre-fix worktree and goes red on the assertion")
    check(worktrees_left(repo) == 0, "temp worktree is removed after the run")


def case_missing_file_is_inconclusive(base: Path):
    # pc-1376/pc-1352: a test path that does not exist is a setup failure, never RED.
    repo = make_repo(base)
    r = red_check(repo, py("import sys; print(\"Failed to load nope_test.dart: Does not exist\"); sys.exit(1)"))
    out = r.stdout + r.stderr
    check(r.returncode == 2 and "INCONCLUSIVE" in out and "RED confirmed" not in out,
          "'Failed to load ... Does not exist' is INCONCLUSIVE, not RED")


def case_cargo_dependency_failure(base: Path):
    # pc-1352: cargo exit 101 before any test ran.
    repo = make_repo(base)
    r = red_check(repo, py("import sys; print(\"error: failed to get `x` as a dependency\"); sys.exit(101)"))
    out = r.stdout + r.stderr
    check(r.returncode == 2 and "INCONCLUSIVE" in out and "failed to get" in out
          and "RED confirmed" not in out,
          "cargo dependency failure is INCONCLUSIVE and the cargo error stays visible")
    r = red_check(repo, py("import sys; print(\"error: could not compile `x`\"); sys.exit(101)"))
    check(r.returncode == 2 and "INCONCLUSIVE" in r.stdout,
          "exit 101 with no `test result:` line is INCONCLUSIVE")


def case_real_failures_stay_red(base: Path):
    repo = make_repo(base)
    r = red_check(repo, py("import sys; print(\"thread panicked: assertion left == right\"); "
                           "print(\"test result: FAILED. 0 passed; 1 failed\"); sys.exit(101)"))
    out = r.stdout + r.stderr
    check(r.returncode == 0 and "RED confirmed" in out and "assertion left == right" in out,
          "a cargo failure WITH a `test result:` line is RED and shows the panic message")
    r = red_check(repo, py("import sys; print(\"error[E0425]: cannot find function\"); sys.exit(101)"))
    check(r.returncode == 0 and "RED confirmed" in r.stdout,
          "a rustc error[E...] (test cannot compile pre-fix) is a legitimate RED")
    r = red_check(repo, py("import fix; assert fix.VALUE == 2"))
    check(r.returncode == 0 and "RED confirmed" in r.stdout, "plain assertion failure is RED")


def case_innocent_phrases_stay_red(base: Path):
    # Reviewer finding: cargo prints "running 0 tests" for every target without tests, and a
    # test may print "not found" in its own output; neither makes a real failure inconclusive.
    repo = make_repo(base)
    r = red_check(repo, py("import sys; print(\"running 0 tests\"); print(\"running 1 test\"); "
                           "print(\"Status: not found\"); print(\"test result: FAILED. 0 passed; 1 failed\"); "
                           "sys.exit(101)"))
    check(r.returncode == 0 and "RED confirmed" in r.stdout,
          "'running 0 tests' and 'Status: not found' beside a real failure stay RED")
    r = red_check(repo, py("import sys; print(\"collected 1 item / 1 deselected / 0 selected\"); sys.exit(5)"))
    check(r.returncode == 2 and "INCONCLUSIVE" in r.stdout, "a pytest -k filter that selects nothing is INCONCLUSIVE")
    r = red_check(repo, py("import sys; print(\"sh: 1: foo: not found\"); sys.exit(127)"))
    check(r.returncode == 2 and "INCONCLUSIVE" in r.stdout, "a shell 'not found' line is INCONCLUSIVE")


def case_replaced_link_does_not_leak_worktree(base: Path):
    # Reviewer finding: a test that swaps our link for a real directory must not abort the
    # teardown and leave the temp worktree behind.
    repo = make_repo(base)
    (repo / ".gitignore").write_text("node_modules/\n")
    git(repo, "add", ".gitignore")
    git(repo, "commit", "-q", "-m", "ignore")
    (repo / "fix.py").write_text("VALUE = 5\n")
    (repo / "node_modules").mkdir()
    (repo / "node_modules" / "keep.txt").write_text("keep\n")
    cmd = py("import os,sys; os.remove(\"node_modules\"); os.mkdir(\"node_modules\"); "
             "open(\"node_modules/own.txt\",\"w\").write(\"x\"); sys.exit(1)")
    r = red_check(repo, cmd, "-LinkNodeModules", ".")
    check(r.returncode == 0 and worktrees_left(repo) == 0
          and (repo / "node_modules" / "keep.txt").exists(),
          "a link replaced by a real directory still tears down and the live copy survives")


def case_passing_test_is_refused(base: Path):
    repo = make_repo(base)
    r = red_check(repo, py("pass"))
    check(r.returncode == 1 and "PASSED against pre-fix code" in (r.stdout + r.stderr),
          "a test that passes pre-fix is refused (exit 1)")


def case_missing_command_is_inconclusive(base: Path):
    # pc-1369 second trap: a bogus command (cmd-style `&` chain lands here too).
    repo = make_repo(base)
    r = red_check(repo, "definitely-not-a-command-xyz --run")
    check(r.returncode == 2 and "INCONCLUSIVE" in r.stdout,
          "a command that does not exist is INCONCLUSIVE")


def case_comma_joined_fixpaths(base: Path):
    # pc-1352: `powershell -File` collapses an array into one comma-joined string.
    repo = make_repo(base)
    (repo / "README.md").write_text("changed\n")
    r = red_check(repo, py("import fix; assert fix.VALUE == 2"), fix="fix.py,README.md")
    check(r.returncode == 0 and "RED confirmed" in r.stdout,
          "comma-joined -FixPaths splits back into paths")


def case_link_target_survives(base: Path):
    # pc-1369: a link the test command leaves behind must not make teardown touch its target.
    repo = make_repo(base)
    target = base / "shared_nm"
    (target / ".bin").mkdir(parents=True)
    marker = target / ".bin" / "marker.txt"
    marker.write_text("keep\n")
    cmd = py(f"import os,sys; os.symlink(\"{target}\", \"node_modules\"); "
             "assert os.path.exists(\"node_modules/.bin/marker.txt\"); sys.exit(1)")
    r = red_check(repo, cmd)
    check(marker.exists() and (target / ".bin").is_dir(),
          "a link left inside the worktree by the test command leaves its target untouched")
    check(r.returncode == 0 and "RED confirmed" in r.stdout and worktrees_left(repo) == 0,
          "run still finishes RED and the worktree is gone")


def case_link_node_modules_param(base: Path):
    # pc-1369: one parameter links node_modules; the script unlinks it before teardown.
    repo = make_repo(base)
    (repo / ".gitignore").write_text("node_modules/\n")
    git(repo, "add", ".gitignore")
    git(repo, "commit", "-q", "-m", "ignore")
    (repo / "fix.py").write_text("VALUE = 4\n")
    nm = repo / "frontend2" / "node_modules" / ".bin"
    nm.mkdir(parents=True)
    marker = nm / "vitest"
    marker.write_text("bin\n")
    cmd = py("import os,sys; assert os.path.exists(\"frontend2/node_modules/.bin/vitest\"); "
             "print(\"linked ok\"); sys.exit(1)")
    r = red_check(repo, cmd, "-LinkNodeModules", "frontend2")
    check(r.returncode == 0 and "linked ok" in r.stdout and marker.read_text() == "bin\n",
          "-LinkNodeModules exposes node_modules to the test and the live copy survives")
    r = red_check(repo, cmd, "-Junction", f"frontend2/node_modules=frontend2/node_modules")
    check(r.returncode == 0 and "linked ok" in r.stdout and marker.exists(),
          "generic -Junction rel=target works the same")


def case_bootstrap_copies_ignored_input(base: Path):
    # pc-1352: gitignored build inputs are copied into the worktree on request.
    repo = make_repo(base)
    (repo / ".gitignore").write_text("dist/\n")
    git(repo, "add", ".gitignore")
    git(repo, "commit", "-q", "-m", "ignore")
    (repo / "fix.py").write_text("VALUE = 3\n")
    (repo / "dist").mkdir()
    (repo / "dist" / "bundle.js").write_text("x\n")
    cmd = py("import os,sys; assert os.path.exists(\"dist/bundle.js\"); print(\"dist ok\"); sys.exit(1)")
    r = red_check(repo, cmd, "-Bootstrap", "dist")
    check(r.returncode == 0 and "dist ok" in r.stdout, "-Bootstrap copies a gitignored directory")


CASES = [case_untracked_dir_is_copied, case_missing_file_is_inconclusive,
         case_cargo_dependency_failure, case_real_failures_stay_red,
         case_innocent_phrases_stay_red, case_replaced_link_does_not_leak_worktree,
         case_passing_test_is_refused, case_missing_command_is_inconclusive,
         case_comma_joined_fixpaths, case_link_target_survives,
         case_link_node_modules_param, case_bootstrap_copies_ignored_input]


def main() -> int:
    if not Path(SHELL).exists() and not shutil.which(SHELL):
        print(f"SKIP: no PowerShell found ({SHELL})")
        return 0
    for case in CASES:
        with tempfile.TemporaryDirectory() as td:
            try:
                case(Path(td))
            except Exception as exc:  # noqa: BLE001 - a crashed case is a failed case
                check(False, f"{case.__name__} crashed: {exc!r}")
    return _testlib.summarize(fails)


if __name__ == "__main__":
    sys.exit(main())
