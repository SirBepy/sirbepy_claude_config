"""Self-test for _testing_floor_lib.py's check planning and process handling:
stack selection by edited file type, the repo-local override file, the shared
time budget, stale flag pruning, the tree kill on timeout, and timeouts never
counting as failures.

Background (2026-12-26 audit of claude_conductor): every detected stack ran
whatever was edited, so a .ts edit ran a 20 to 50 minute `cargo test --lib`
that always timed out; a timeout killed only cargo.exe and left rustc and the
test exe running; and 583 stale session flags had piled up.

Run directly: python hooks/test_testing_floor_lib.py
"""

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import time
from pathlib import Path

import _testlib

_HOOKS_DIR = Path(__file__).resolve().parent
lib = _testlib.load_module("testing_floor_lib_under_test", _HOOKS_DIR / "_testing_floor_lib.py")
_GUARD_PATH = _HOOKS_DIR / "testing-floor-guard.py"


def _checker(fails, prefix):
    def check(label, ok, detail=""):
        print(f"[{'PASS' if ok else 'FAIL'}] {prefix}: {label} -> {detail}")
        if not ok:
            fails.append(f"{prefix}: {label}")
    return check


def _no_bash():
    return None


def _is_cmd(argv, name):
    return bool(argv) and Path(str(argv[0])).stem.lower() == name


def _tauri_repo(root: Path, override=None) -> None:
    (root / "src-tauri" / "src" / "daemon" / "subchats" / "worktree").mkdir(parents=True)
    (root / "src-tauri" / "Cargo.toml").write_text('[package]\nname = "x"\n', encoding="utf-8")
    (root / "src-tauri" / "src" / "lib.rs").write_text("", encoding="utf-8")
    (root / "src-tauri" / "src" / "daemon" / "mod.rs").write_text("", encoding="utf-8")
    (root / "src-tauri" / "src" / "daemon" / "subchats" / "worktree" / "create.rs").write_text("", encoding="utf-8")
    (root / "src").mkdir()
    (root / "src" / "a.ts").write_text("export {};\n", encoding="utf-8")
    (root / "package.json").write_text(json.dumps({"scripts": {"test": "vitest run"}}), encoding="utf-8")
    if override is not None:
        (root / ".claude").mkdir()
        text = override if isinstance(override, str) else json.dumps(override)
        (root / ".claude" / "testing-floor.json").write_text(text, encoding="utf-8")


def stack_selection_checks() -> list:
    fails = []
    check = _checker(fails, "selection")
    with tempfile.TemporaryDirectory(prefix="testing-floor-select-") as tmp:
        root = Path(tmp)
        _tauri_repo(root)

        def calls_for(paths):
            runner = _testlib.RecordingRunner()
            ok, summary = lib.run_checks(root, runner=runner, paths=paths, resolve_bash=_no_bash)
            return ok, summary, runner.calls

        ok, _s, calls = calls_for(["src/a.ts"])
        check("a .ts edit runs only the node row, never cargo", ok and len(calls) == 1 and not _is_cmd(calls[0], "cargo"), calls)

        ok, _s, calls = calls_for(["src/styles/app.css"])
        check("a .css edit runs only the node row", ok and len(calls) == 1 and not _is_cmd(calls[0], "cargo"), calls)

        ok, _s, calls = calls_for([str(root / "src-tauri" / "src" / "lib.rs")])
        check("a .rs edit runs only the rust row", ok and len(calls) == 1 and _is_cmd(calls[0], "cargo"), calls)

        ok, _s, calls = calls_for(["src-tauri/src/lib.rs", "src/a.ts"])
        check("edits of both types run both rows", ok and len(calls) == 2 and sum(_is_cmd(c, "cargo") for c in calls) == 1, calls)

        ok, summary, calls = calls_for(["scripts/tool.sh"])
        check("a source type no stack owns (.sh) still runs every detected stack", ok and len(calls) == 2, (calls, summary))

        ok, summary, calls = calls_for(["docs/notes.md"])
        check("a non-source edit runs nothing and passes", ok and calls == [] and "nothing to verify" in summary, (calls, summary))

        ok, _s, calls = calls_for([])
        check("an empty edit list runs nothing", ok and calls == [], calls)

        ok, _s, calls = calls_for(None)
        check("no edit record at all keeps every detected stack", ok and len(calls) == 2, calls)

    for raw, expected in (
        ("src/a.TS", True),
        ("src/a.rs", False),
        ("C:\\repo\\src\\b.tsx", True),
        ("", False),
    ):
        got = lib.stack_edited("node", [raw])
        check(f"stack_edited('node', [{raw!r}])", got is expected, got)
    return fails


def rust_filter_checks() -> list:
    fails = []
    check = _checker(fails, "rust filters")
    with tempfile.TemporaryDirectory(prefix="testing-floor-rustf-") as tmp:
        root = Path(tmp)
        for paths, expected, label in (
            (["src-tauri/src/daemon/subchats/worktree/create.rs"], ["daemon::subchats::worktree::create"], "nested module"),
            (["src-tauri/src/daemon/mod.rs"], ["daemon"], "mod.rs folds into its directory"),
            (["src-tauri/src/lib.rs", "src-tauri/src/main.rs", "src-tauri/src/bin/cli.rs"], [], "crate roots and bins add no filter"),
            (["src-tauri/tests/export_types.rs", "src-tauri/build.rs"], [], "files outside src add no filter"),
            ([str(root / "src" / "a.rs"), "src/a.rs", "src\\b.rs"], ["a", "b"], "absolute, relative and backslash paths, deduped"),
            (["src/a.ts"], [], "non-rust files are ignored"),
        ):
            got = lib.rust_module_filters(root, paths)
            check(label, got == expected, got)
        # An ancestor folder named src above the repo must not shift the module path.
        nested_root = root / "src" / "repo"
        nested_root.mkdir(parents=True)
        got = lib.rust_module_filters(nested_root, [str(nested_root / "crate" / "src" / "net" / "tcp.rs")])
        check("a 'src' folder above the repo root is not the crate's src", got == ["net::tcp"], got)
        got = lib.rust_module_filters(nested_root, [str(root / "other" / "src" / "x.rs")])
        check("a path outside the repo root adds no filter", got == [], got)
    return fails


def override_checks() -> list:
    fails = []
    check = _checker(fails, "override")
    targeted = {
        "rust": [["cargo", "test", "--lib", "--manifest-path", "src-tauri/Cargo.toml", "--", "{rust_filters}"]],
        "node": [["pnpm", "run", "typecheck"], ["pnpm", "exec", "vitest", "related", "--run", "{files}"]],
    }

    def run(root, paths):
        runner = _testlib.RecordingRunner()
        ok, summary = lib.run_checks(root, runner=runner, paths=paths, resolve_bash=_no_bash)
        return ok, summary, [list(c) for c in runner.calls]

    with tempfile.TemporaryDirectory(prefix="testing-floor-override-") as tmp:
        root = Path(tmp)
        _tauri_repo(root, targeted)

        ok, _s, calls = run(root, [
            str(root / "src-tauri" / "src" / "daemon" / "subchats" / "worktree" / "create.rs"),
            "src-tauri/src/daemon/mod.rs",
            "src-tauri/src/lib.rs",
        ])
        want = ["test", "--lib", "--manifest-path", "src-tauri/Cargo.toml", "--", "daemon::subchats::worktree::create", "daemon"]
        check("the rust override runs with module filters from the edited files",
              ok and len(calls) == 1 and _is_cmd(calls[0], "cargo") and calls[0][1:] == want, calls)

        ok, _s, calls = run(root, ["src/a.ts", "src/gone.ts"])
        check("the node override runs each command, {files} lists existing edited files only",
              ok and [c[1:] for c in calls] == [["run", "typecheck"], ["exec", "vitest", "related", "--run", "src/a.ts"]]
              and all(_is_cmd(c, "pnpm") for c in calls), calls)

        ok, summary, calls = run(root, ["src-tauri/src/lib.rs"])
        check("a placeholder with nothing to expand skips the command, never runs it untargeted",
              ok and calls == [] and "nothing targeted" in summary, (calls, summary))

        ok, summary, calls = run(root, ["src/gone.ts"])
        check("a deleted-only edit still runs commands without placeholders",
              [c[1:] for c in calls] == [["run", "typecheck"]] and "nothing targeted" in summary, calls)

    for label, override, expect_builtin in (
        ("invalid JSON falls back to the built-in row", "{not json", True),
        ("a malformed command falls back to the built-in row", {"rust": [["cargo", 3]]}, True),
        ("a non-list stack entry falls back to the built-in row", {"rust": "cargo check"}, True),
        ("a non-overridable stack name is ignored", {"scripts repo": [["echo", "x"]]}, True),
    ):
        with tempfile.TemporaryDirectory(prefix="testing-floor-override-bad-") as tmp:
            root = Path(tmp)
            _tauri_repo(root, override)
            ok, _s, calls = run(root, ["src-tauri/src/lib.rs"])
            builtin = len(calls) == 1 and _is_cmd(calls[0], "cargo") and calls[0][1:3] == ["test", "--lib"] and "--manifest-path" in calls[0]
            check(label, builtin is expect_builtin, calls)

    with tempfile.TemporaryDirectory(prefix="testing-floor-override-empty-") as tmp:
        root = Path(tmp)
        _tauri_repo(root, {"node": []})
        ok, _s, calls = run(root, ["src/a.ts"])
        check("an empty command list turns the stack off", ok and calls == [], calls)

    with tempfile.TemporaryDirectory(prefix="testing-floor-override-only-") as tmp:
        root = Path(tmp)
        (root / ".claude").mkdir()
        (root / ".claude" / "testing-floor.json").write_text(json.dumps({"node": [["pnpm", "run", "lint"]]}), encoding="utf-8")
        (root / "x.ts").write_text("", encoding="utf-8")
        ok, _s, calls = run(root, ["x.ts"])
        check("an override stack runs even without built-in detection (no package.json)",
              len(calls) == 1 and calls[0][1:] == ["run", "lint"], calls)

    with tempfile.TemporaryDirectory(prefix="testing-floor-override-optout-") as tmp:
        root = Path(tmp)
        (root / ".claude").mkdir()
        (root / ".claude" / "testing-floor.json").write_text(json.dumps({"node": [["pnpm", "run", "typecheck"]]}), encoding="utf-8")
        (root / "package.json").write_text(json.dumps({"scripts": {"test": "node e2e.mjs"}, "testing-floor": "skip"}), encoding="utf-8")
        (root / "a.mjs").write_text("export const a = 1;\n", encoding="utf-8")
        ok, _s, calls = run(root, ["a.mjs"])
        check("the node override replaces the opted-out package's node --check row",
              len(calls) == 1 and calls[0][1:] == ["run", "typecheck"], calls)
    return fails


def budget_checks() -> list:
    fails = []
    check = _checker(fails, "budget")
    with tempfile.TemporaryDirectory(prefix="testing-floor-budget-") as tmp:
        root = Path(tmp)
        _tauri_repo(root, {"rust": [["cargo", "check"], ["cargo", "clippy"]]})
        timeouts = []

        def runner(argv, **kwargs):
            timeouts.append(kwargs.get("timeout"))
            return _testlib.FakeProc(0, "ok")

        ok, _s = lib.run_checks(root, timeout=300, runner=runner, paths=["src-tauri/src/lib.rs"], budget=100)
        check("each command's timeout is capped by the remaining budget", ok and len(timeouts) == 2 and all(t <= 100 for t in timeouts), timeouts)

        timeouts.clear()
        ok, summary = lib.run_checks(root, timeout=300, runner=runner, paths=["src-tauri/src/lib.rs"], budget=0)
        check("a spent budget runs nothing and reports not verified", ok and timeouts == [] and "not verified" in summary, (timeouts, summary))

    # A multi-command row (py_compile plus one self-test per edited hook)
    # shares the same budget, command by command.
    with tempfile.TemporaryDirectory(prefix="testing-floor-budget-row-") as tmp:
        root = Path(tmp)
        (root / "ci").mkdir()
        (root / "ci" / "run_all.py").write_text("", encoding="utf-8")
        (root / "hooks").mkdir()
        for name in ("a", "b", "c"):
            (root / "hooks" / f"{name}.py").write_text("x = 1\n", encoding="utf-8")
            (root / "hooks" / f"test_{name}.py").write_text("", encoding="utf-8")
        seen = []

        def slow_runner(argv, **kwargs):
            seen.append(kwargs.get("timeout"))
            time.sleep(1.2)
            return _testlib.FakeProc(0, "ok")

        ok, summary = lib.run_checks(root, timeout=300, runner=slow_runner,
                                     paths=["hooks/a.py", "hooks/b.py", "hooks/c.py"], budget=3)
        check("commands inside one row stop once the shared budget is spent",
              ok and len(seen) < 4 and all(t <= 3 for t in seen) and "budget is spent" in summary, (seen, summary[-200:]))

    check("the default budget leaves headroom under the 660 s hook timeout",
          lib.DEFAULT_BUDGET_SECONDS + 60 <= 660, lib.DEFAULT_BUDGET_SECONDS)
    return fails


def _pid_alive(pid: int) -> bool:
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        k32.WaitForSingleObject.restype = wintypes.DWORD
        k32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        k32.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = k32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return False
        try:
            return k32.WaitForSingleObject(handle, 0) == 0x102  # WAIT_TIMEOUT: still running
        finally:
            k32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _force_kill(pid: int) -> None:
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, timeout=15)
        else:
            os.kill(pid, 9)
    except Exception:
        pass


def _wait_dead(pid: int, seconds: float = 10.0) -> bool:
    deadline = time.time() + seconds
    while time.time() < deadline:
        if not _pid_alive(pid):
            return True
        time.sleep(0.2)
    return not _pid_alive(pid)


def _read_pid(path: Path, seconds: float = 15.0):
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            text = path.read_text(encoding="utf-8").strip()
            if text:
                return int(text)
        except (OSError, ValueError):
            pass
        time.sleep(0.1)
    return None


# The child writes its grandchild's pid and then waits (or exits at once with
# "exit"), so a test can tell whether the grandchild outlived the run.
_SPAWNER = textwrap.dedent("""
    import subprocess, sys, time
    grandchild = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(120)"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    with open(sys.argv[1], "w") as fh:
        fh.write(str(grandchild.pid))
    if len(sys.argv) > 2 and sys.argv[2] == "exit":
        sys.exit(0)
    time.sleep(120)
""").strip() + "\n"


def tree_kill_checks() -> list:
    fails = []
    check = _checker(fails, "tree kill")
    with tempfile.TemporaryDirectory(prefix="testing-floor-tree-") as tmp:
        tmp_path = Path(tmp)
        spawner = tmp_path / "spawner.py"
        spawner.write_text(_SPAWNER, encoding="utf-8")
        survivors = []
        try:
            # Through the real run_checks path with its default runner, the
            # way the Stop hook calls it.
            root = tmp_path / "repo"
            (root / ".claude").mkdir(parents=True)
            (root / "src").mkdir()
            (root / "src" / "x.rs").write_text("", encoding="utf-8")
            pid_file = tmp_path / "timeout.pid"
            (root / ".claude" / "testing-floor.json").write_text(
                json.dumps({"rust": [[sys.executable, str(spawner), str(pid_file)]]}), encoding="utf-8")
            started = time.time()
            ok, summary = lib.run_checks(root, timeout=4, paths=["src/x.rs"])
            elapsed = time.time() - started
            grandchild = _read_pid(pid_file, 1.0)
            if grandchild:
                survivors.append(grandchild)
            check("a timed-out check reports not verified and returns promptly",
                  ok and "timed out" in summary and elapsed < 40, (round(elapsed, 1), summary[:160]))
            check("a timed-out check leaves no grandchild running",
                  grandchild is not None and _wait_dead(grandchild), grandchild)

            # A grandchild left behind by a check that finished is an orphan too.
            pid_file2 = tmp_path / "exit.pid"
            proc = lib.run_tree([sys.executable, str(spawner), str(pid_file2), "exit"],
                                capture_output=True, text=True, timeout=60)
            grandchild2 = _read_pid(pid_file2, 1.0)
            if grandchild2:
                survivors.append(grandchild2)
            check("run_tree returns the finished child's exit code", proc.returncode == 0, proc.returncode)
            check("a grandchild that outlives a finished check is ended",
                  grandchild2 is not None and _wait_dead(grandchild2), grandchild2)

            # The harness kills the hook itself at its own timeout; the job
            # object is what takes the check's tree down with it.
            if os.name == "nt":
                pid_file3 = tmp_path / "hookkill.pid"
                driver = tmp_path / "driver.py"
                driver.write_text(textwrap.dedent(f"""
                    import sys
                    sys.path.insert(0, {str(_HOOKS_DIR)!r})
                    import _testlib
                    lib = _testlib.load_module("tfl", __import__("pathlib").Path({str(_HOOKS_DIR / "_testing_floor_lib.py")!r}))
                    lib.run_tree([sys.executable, {str(spawner)!r}, {str(pid_file3)!r}], capture_output=True, text=True, timeout=120)
                """).strip() + "\n", encoding="utf-8")
                hook = subprocess.Popen([sys.executable, str(driver)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
                grandchild3 = _read_pid(pid_file3, 20.0)
                if grandchild3:
                    survivors.append(grandchild3)
                hook.kill()
                hook.wait(timeout=15)
                err = hook.stderr.read().decode("utf-8", "replace") if hook.stderr else ""
                check("killing the hook process ends the check's whole tree",
                      grandchild3 is not None and _wait_dead(grandchild3), (grandchild3, err[-300:]))
            else:
                print("[SKIP] tree kill: hook-killed case relies on a Windows job object")
        finally:
            for pid in survivors:
                if _pid_alive(pid):
                    _force_kill(pid)
    return fails


def prune_checks() -> list:
    fails = []
    check = _checker(fails, "prune")
    with tempfile.TemporaryDirectory(prefix="testing-floor-prune-") as tmp:
        state_dir = Path(tmp) / "state"
        state_dir.mkdir()
        now = time.time()
        old = now - lib.STALE_STATE_MAX_AGE_SECONDS - 60
        for name, mtime in (("old-a", old), ("old-b", old), ("fresh", now), ("mine", old)):
            path = state_dir / name
            path.write_text("{}", encoding="utf-8")
            os.utime(path, (mtime, mtime))
        removed = lib.prune_stale_state(state_dir, keep="mine", now=now)
        left = sorted(p.name for p in state_dir.iterdir())
        check("stale flags go, a fresh one and the current session's stay", removed == 2 and left == ["fresh", "mine"], (removed, left))
        check("a missing state dir is a no-op", lib.prune_stale_state(Path(tmp) / "nope") == 0)

        # The real hook entry point prunes on every Stop, even with no flag of its own.
        stale = state_dir / "old-c"
        stale.write_text("{}", encoding="utf-8")
        os.utime(stale, (old, old))
        env = dict(os.environ, TESTING_FLOOR_STATE_DIR=str(state_dir))
        proc = subprocess.run([sys.executable, str(_GUARD_PATH)], input=json.dumps({"session_id": "other"}),
                              capture_output=True, text=True, env=env, timeout=60)
        check("the Stop hook prunes stale flags and still exits 0", proc.returncode == 0 and not stale.exists(),
              (proc.returncode, stale.exists(), proc.stderr[-200:]))
    return fails


def timeout_never_blocks_checks() -> list:
    """A timed-out check says nothing about the edit. Counting one as a
    failure blocked sub turns 254 times in 4 days (audit, 2026-12-26); the
    scripts-repo row was the one row that still did."""
    fails = []
    check = _checker(fails, "timeout")
    guard = _testlib.load_module("testing_floor_guard_for_timeout", _GUARD_PATH)

    def hangs(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, kwargs.get("timeout") or 300)

    with tempfile.TemporaryDirectory(prefix="testing-floor-timeout-") as tmp:
        root = Path(tmp)
        _tauri_repo(root)
        (root / "ci").mkdir()
        (root / "ci" / "run_all.py").write_text("", encoding="utf-8")
        (root / "hooks").mkdir()
        (root / "hooks" / "x.py").write_text("x = 1\n", encoding="utf-8")
        (root / "pubspec.yaml").write_text("flutter:\n", encoding="utf-8")
        paths = ["hooks/x.py", "src-tauri/src/lib.rs", "src/a.ts", "lib/main.dart"]

        ok, summary = lib.run_checks(root, runner=hangs, paths=paths, resolve_bash=_no_bash)
        check("timeouts in every row (scripts repo, rust, node, flutter) pass as not verified",
              ok is True and summary.count("not verified") >= 4, summary[:300])

        ok, summary = lib.run_scripts_repo_check(root, 300, hangs, ["hooks/x.py"])
        check("a timed-out scripts-repo command is not verified, not failed", ok is True and "not verified" in summary, summary)

        state_dir = root / "state"
        state_dir.mkdir()
        flag = state_dir / "s1"
        flag.write_text(json.dumps({"attempts": 0, "root": str(root), "paths": paths}), encoding="utf-8")
        got = guard.evaluate(
            {"session_id": "s1"}, state_dir=state_dir, skip_flag_path=root / "no-skip", cap=3,
            run_checks_fn=lambda r, **kw: lib.run_checks(r, runner=hangs, paths=kw.get("paths"), resolve_bash=_no_bash),
            env={}, running_agents_fn=lambda _p: set(), status_fn=lambda _p: None,
            closed_fn=lambda _p: False, dont_test_fn=lambda _p: False,
        )
        check("the Stop hook lets a turn whose checks all timed out end, spending no attempt",
              got is None and not flag.exists(), got)
    return fails


def _guarded(fn):
    def _run():
        try:
            return fn()
        except Exception as e:
            print(f"[FAIL] {fn.__name__} raised: {e!r}")
            return [fn.__name__]
    return _run


def run() -> int:
    fails = (
        _guarded(stack_selection_checks)()
        + _guarded(rust_filter_checks)()
        + _guarded(override_checks)()
        + _guarded(budget_checks)()
        + _guarded(tree_kill_checks)()
        + _guarded(prune_checks)()
        + _guarded(timeout_never_blocks_checks)()
    )
    return _testlib.summarize(fails)


if __name__ == "__main__":
    sys.exit(run())
