"""Self-test for testing-floor-guard.py and its evaluate() core (todo 427).

Two layers, matching this repo's established convention (see
test_ui_screenshot_reminder.py / test_agent_todo_write_guard.py):

1. In-process unit tests calling `evaluate()` directly with injected
   dependencies (tmp state dir, tmp skip-flag path, a fake run_checks_fn) -
   covers escape hatch, activation gate, subagent exclusion, and the retry
   cap without ever touching a real subprocess or this repo's real state.
2. Subprocess integration tests of the real hook entry point, using the
   TESTING_FLOOR_* env-var injection points _testing_floor_lib.py defines,
   including one true "deliberately-broken project" case and one true
   "genuinely passing project" case that exercise the REAL detect_stack +
   subprocess path (a tiny fake ci/run_all.py, not a stubbed result) - the
   todo's own instruction that a gate only tested on the happy path is
   untested.

Nothing here depends on this checkout's real hooks/.testing-floor-pending/,
hooks/.testing-floor-skip, or ci/run_all.py.

Run directly: python hooks/test_testing_floor_guard.py
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

import _testlib

_HOOKS_DIR = Path(__file__).resolve().parent
_HOOK_PATH = _HOOKS_DIR / "testing-floor-guard.py"
guard = _testlib.load_module("testing_floor_guard", _HOOK_PATH)

AGENT_PAYLOAD = {"session_id": "s1", "agent_id": "aaaeae68dcacc2c9d", "agent_type": "general-purpose"}
ORCHESTRATOR_PAYLOAD = {"session_id": "s1"}


def fake_run_checks(result):
    """Builds a run_checks_fn stub: result is True (pass), False (fail), or
    the string "raise" (fault injection for the fail-open path). Accepts
    **kwargs so it tolerates evaluate()'s `paths=` forwarding (todo 427
    defect 1) without every call site needing to know about it."""
    def _fn(root, **kwargs):
        if result == "raise":
            raise RuntimeError("stubbed failure")
        return (result, "stubbed summary")
    return _fn


def unit_checks() -> list:
    fails = []

    def case(label, payload, state_dir, skip_flag_path, cap, run_checks_fn, expect_block):
        got = guard.evaluate(
            payload,
            state_dir=state_dir,
            skip_flag_path=skip_flag_path,
            cap=cap,
            run_checks_fn=run_checks_fn,
            env={},
        )
        ok = (got is not None) == expect_block
        print(f"[{'PASS' if ok else 'FAIL'}] unit: {label} -> {got!r}")
        if not ok:
            fails.append(label)
        return got

    with tempfile.TemporaryDirectory(prefix="testing-floor-guard-unit-") as tmp:
        tmp_path = Path(tmp)

        # Subagent exclusion: never blocks, regardless of state on disk.
        case(
            "subagent call never blocks even with a pending flag",
            AGENT_PAYLOAD,
            tmp_path / "state-a", tmp_path / "skip-a", 3,
            fake_run_checks(False),
            expect_block=False,
        )

        # Activation gate: no flag file for this session -> no-op regardless
        # of what run_checks_fn would have said.
        case(
            "no pending flag -> no-op even though checks would fail",
            ORCHESTRATOR_PAYLOAD,
            tmp_path / "state-b", tmp_path / "skip-b", 3,
            fake_run_checks(False),
            expect_block=False,
        )

        # Missing session_id -> no-op.
        case(
            "missing session_id -> no-op",
            {},
            tmp_path / "state-c", tmp_path / "skip-c", 3,
            fake_run_checks(False),
            expect_block=False,
        )

        # Pending flag + failing checks -> blocks, and attempts increments.
        state_dir_d = tmp_path / "state-d"
        flag_d = state_dir_d / "s1"
        state_dir_d.mkdir(parents=True)
        flag_d.write_text(json.dumps({"attempts": 0, "root": "."}), encoding="utf-8")
        result_d = case(
            "pending flag + failing checks -> blocks",
            ORCHESTRATOR_PAYLOAD,
            state_dir_d, tmp_path / "skip-d", 3,
            fake_run_checks(False),
            expect_block=True,
        )
        ok = result_d is not None and result_d.get("decision") == "block" and "1/3" in result_d.get("reason", "")
        print(f"[{'PASS' if ok else 'FAIL'}] unit: block reason names attempt 1/3 -> {result_d!r}")
        if not ok:
            fails.append("block reason names attempt count")
        # One considered answer, not a repeat of the turn's status call and message.
        reason_d = (result_d or {}).get("reason", "")
        ok = "do not repeat" in reason_d.lower() and "report_turn_status" in reason_d and "chat message" in reason_d
        print(f"[{'PASS' if ok else 'FAIL'}] unit: block reason tells the model not to repeat its status call and message -> {reason_d[:200]!r}")
        if not ok:
            fails.append("block reason says not to repeat status call and message")
        ok = "one" in reason_d.lower() and "does not apply" in reason_d
        print(f"[{'PASS' if ok else 'FAIL'}] unit: block reason names the single action that satisfies it -> {reason_d[:200]!r}")
        if not ok:
            fails.append("block reason names the single satisfying action")
        state_after_d = json.loads(flag_d.read_text(encoding="utf-8"))
        ok = state_after_d.get("attempts") == 1
        print(f"[{'PASS' if ok else 'FAIL'}] unit: attempts persisted as 1 after first block -> {state_after_d!r}")
        if not ok:
            fails.append("attempts persisted after first block")

        # Pending flag + passing checks -> allows AND clears the flag file.
        state_dir_e = tmp_path / "state-e"
        flag_e = state_dir_e / "s1"
        state_dir_e.mkdir(parents=True)
        flag_e.write_text(json.dumps({"attempts": 2, "root": "."}), encoding="utf-8")
        case(
            "pending flag + passing checks -> allows",
            ORCHESTRATOR_PAYLOAD,
            state_dir_e, tmp_path / "skip-e", 3,
            fake_run_checks(True),
            expect_block=False,
        )
        ok = not flag_e.exists()
        print(f"[{'PASS' if ok else 'FAIL'}] unit: passing checks clear the flag file -> exists={flag_e.exists()}")
        if not ok:
            fails.append("passing checks clear the flag")

        # Escape hatch via env: blocks would otherwise fire, env wins.
        state_dir_f = tmp_path / "state-f"
        flag_f = state_dir_f / "s1"
        state_dir_f.mkdir(parents=True)
        flag_f.write_text(json.dumps({"attempts": 0, "root": "."}), encoding="utf-8")
        got_f = guard.evaluate(
            ORCHESTRATOR_PAYLOAD,
            state_dir=state_dir_f, skip_flag_path=tmp_path / "skip-f", cap=3,
            run_checks_fn=fake_run_checks(False),
            env={"CLAUDE_TESTING_FLOOR_SKIP": "1"},
        )
        ok = got_f is None
        print(f"[{'PASS' if ok else 'FAIL'}] unit: escape-hatch env var overrides a failing check -> {got_f!r}")
        if not ok:
            fails.append("escape hatch env var wins")

        # Escape hatch via flag file: same, no env needed.
        state_dir_g = tmp_path / "state-g"
        flag_g = state_dir_g / "s1"
        state_dir_g.mkdir(parents=True)
        flag_g.write_text(json.dumps({"attempts": 0, "root": "."}), encoding="utf-8")
        skip_path_g = tmp_path / "skip-g"
        skip_path_g.write_text("x", encoding="utf-8")
        got_g = guard.evaluate(
            ORCHESTRATOR_PAYLOAD,
            state_dir=state_dir_g, skip_flag_path=skip_path_g, cap=3,
            run_checks_fn=fake_run_checks(False),
            env={},
        )
        ok = got_g is None
        print(f"[{'PASS' if ok else 'FAIL'}] unit: escape-hatch flag FILE overrides a failing check -> {got_g!r}")
        if not ok:
            fails.append("escape hatch flag file wins")

        # Retry cap: attempts already AT cap -> releases without even
        # calling run_checks_fn (proven by a stub that would raise if called).
        state_dir_h = tmp_path / "state-h"
        flag_h = state_dir_h / "s1"
        state_dir_h.mkdir(parents=True)
        flag_h.write_text(json.dumps({"attempts": 3, "root": "."}), encoding="utf-8")

        def must_not_be_called(root):
            raise AssertionError("run_checks_fn must not be called once the cap is already spent")

        got_h = guard.evaluate(
            ORCHESTRATOR_PAYLOAD,
            state_dir=state_dir_h, skip_flag_path=tmp_path / "skip-h", cap=3,
            run_checks_fn=must_not_be_called,
            env={},
        )
        ok = got_h is None and not flag_h.exists()
        print(f"[{'PASS' if ok else 'FAIL'}] unit: attempts already at cap releases without rerunning checks -> {got_h!r} exists={flag_h.exists()}")
        if not ok:
            fails.append("cap releases without rerunning")

        # Loop-bound simulation: repeatedly failing checks with NO further
        # edits (attempts counter never reset) must stop blocking exactly at
        # the cap - "a deliberately unfixable failure terminates at the cap
        # instead of looping" (todo's own acceptance line).
        state_dir_i = tmp_path / "state-i"
        flag_i = state_dir_i / "s1"
        state_dir_i.mkdir(parents=True)
        flag_i.write_text(json.dumps({"attempts": 0, "root": "."}), encoding="utf-8")
        cap_i = 3
        blocked_count = 0
        for round_num in range(1, 10):
            got_i = guard.evaluate(
                ORCHESTRATOR_PAYLOAD,
                state_dir=state_dir_i, skip_flag_path=tmp_path / "skip-i", cap=cap_i,
                run_checks_fn=fake_run_checks(False),
                env={},
            )
            if got_i is not None:
                blocked_count += 1
            elif round_num > 1:
                break  # released - loop is over
        ok = blocked_count == cap_i
        print(f"[{'PASS' if ok else 'FAIL'}] unit: a permanently-failing project blocks exactly {cap_i} times then releases -> blocked {blocked_count} times")
        if not ok:
            fails.append("permanently-failing project stops at cap")

        # Fail-open: run_checks_fn raises -> evaluate() must propagate (not
        # swallow) so main()'s own top-level try/except is what fails open -
        # proven separately below via the real subprocess entry point, this
        # unit case just documents evaluate() does NOT itself catch it.
        state_dir_j = tmp_path / "state-j"
        flag_j = state_dir_j / "s1"
        state_dir_j.mkdir(parents=True)
        flag_j.write_text(json.dumps({"attempts": 0, "root": "."}), encoding="utf-8")
        raised = False
        try:
            guard.evaluate(
                ORCHESTRATOR_PAYLOAD,
                state_dir=state_dir_j, skip_flag_path=tmp_path / "skip-j", cap=3,
                run_checks_fn=fake_run_checks("raise"),
                env={},
            )
        except RuntimeError:
            raised = True
        print(f"[{'PASS' if raised else 'FAIL'}] unit: evaluate() propagates a run_checks_fn exception (main() is the fail-open boundary) -> raised={raised}")
        if not raised:
            fails.append("evaluate propagates run_checks_fn exception")

    return fails


def run_hook(payload: dict, extra_env: dict) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.update(extra_env)
    return subprocess.run(
        [sys.executable, str(_HOOK_PATH)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env=env,
    )


def subprocess_checks() -> list:
    fails = []
    with tempfile.TemporaryDirectory(prefix="testing-floor-guard-subprocess-") as tmp:
        tmp_path = Path(tmp)

        # Stubbed pass via TESTING_FLOOR_FAKE_CHECK: pending flag, real
        # subprocess entry point, no real project on disk.
        state_dir = tmp_path / "state-pass"
        session_id = "sess-pass"
        flag_path = state_dir / session_id
        state_dir.mkdir(parents=True)
        flag_path.write_text(json.dumps({"attempts": 0, "root": "."}), encoding="utf-8")
        proc = run_hook(
            {"session_id": session_id},
            {"TESTING_FLOOR_STATE_DIR": str(state_dir), "TESTING_FLOOR_FAKE_CHECK": "pass"},
        )
        ok = proc.returncode == 0 and proc.stdout.strip() == "" and not flag_path.exists()
        print(f"[{'PASS' if ok else 'FAIL'}] subprocess: stubbed pass allows and clears flag -> exit={proc.returncode} stdout={proc.stdout.strip()!r}")
        if not ok:
            fails.append("subprocess stubbed pass")

        # Stubbed fail -> blocks with structured JSON on stdout.
        state_dir2 = tmp_path / "state-fail"
        session_id2 = "sess-fail"
        flag_path2 = state_dir2 / session_id2
        state_dir2.mkdir(parents=True)
        flag_path2.write_text(json.dumps({"attempts": 0, "root": "."}), encoding="utf-8")
        proc2 = run_hook(
            {"session_id": session_id2},
            {"TESTING_FLOOR_STATE_DIR": str(state_dir2), "TESTING_FLOOR_FAKE_CHECK": "fail"},
        )
        ok2 = proc2.returncode == 0 and '"decision": "block"' in proc2.stdout and flag_path2.exists()
        print(f"[{'PASS' if ok2 else 'FAIL'}] subprocess: stubbed fail blocks via decision:block JSON -> exit={proc2.returncode} stdout={proc2.stdout.strip()!r}")
        if not ok2:
            fails.append("subprocess stubbed fail")

        # Fault injection (run_checks itself raises) -> hook still exits 0
        # (main()'s top-level try/except is the real fail-open boundary).
        state_dir3 = tmp_path / "state-raise"
        session_id3 = "sess-raise"
        flag_path3 = state_dir3 / session_id3
        state_dir3.mkdir(parents=True)
        flag_path3.write_text(json.dumps({"attempts": 0, "root": "."}), encoding="utf-8")
        proc3 = run_hook(
            {"session_id": session_id3},
            {"TESTING_FLOOR_STATE_DIR": str(state_dir3), "TESTING_FLOOR_FAKE_CHECK": "raise"},
        )
        ok3 = proc3.returncode == 0
        print(f"[{'PASS' if ok3 else 'FAIL'}] subprocess: run_checks raising still exits 0 (fail-open) -> exit={proc3.returncode} stderr={proc3.stderr.strip()!r}")
        if not ok3:
            fails.append("subprocess fail-open on raise")

        # Malformed stdin -> exits 0.
        proc4 = subprocess.run(
            [sys.executable, str(_HOOK_PATH)],
            input="not valid json {{{",
            capture_output=True,
            text=True,
        )
        ok4 = proc4.returncode == 0
        print(f"[{'PASS' if ok4 else 'FAIL'}] subprocess: malformed stdin still exits 0 -> exit={proc4.returncode} stderr={proc4.stderr.strip()!r}")
        if not ok4:
            fails.append("subprocess malformed stdin")

        # Subagent payload -> allows even with a failing stub and a pending flag.
        state_dir5 = tmp_path / "state-agent"
        session_id5 = "s1"
        flag_path5 = state_dir5 / session_id5
        state_dir5.mkdir(parents=True)
        flag_path5.write_text(json.dumps({"attempts": 0, "root": "."}), encoding="utf-8")
        proc5 = run_hook(
            {**AGENT_PAYLOAD, "session_id": session_id5},
            {"TESTING_FLOOR_STATE_DIR": str(state_dir5), "TESTING_FLOOR_FAKE_CHECK": "fail"},
        )
        ok5 = proc5.returncode == 0 and proc5.stdout.strip() == ""
        print(f"[{'PASS' if ok5 else 'FAIL'}] subprocess: subagent payload never blocks even on a failing stub -> exit={proc5.returncode} stdout={proc5.stdout.strip()!r}")
        if not ok5:
            fails.append("subprocess subagent never blocks")

    return fails


def real_detection_checks() -> list:
    """Exercises the REAL detect_stack + subprocess path (no
    TESTING_FLOOR_FAKE_CHECK stub) against a scripts-repo project - the
    todo's own instruction that the gate must be proven against a
    deliberately-broken case, not just a stubbed one.

    Rewritten for todo 427 defect 1: every `ci/run_all.py` here is a marker
    file only, deliberately made to FAIL if it were ever executed
    ("SHOULD NEVER RUN" + exit 1) - the real verdict must come from the
    targeted py_compile/self-test commands built from `paths`, never from
    running the full suite. A case with no "paths" key at all (an old
    state file predating this fix) must still pass even with that
    always-fails marker present, proving there is no fallback to the full
    suite.
    """
    fails = []
    with tempfile.TemporaryDirectory(prefix="testing-floor-guard-real-") as tmp:
        tmp_path = Path(tmp)

        def make_root(name: str) -> Path:
            root = tmp_path / name
            (root / "ci").mkdir(parents=True)
            (root / "ci" / "run_all.py").write_text(
                textwrap.dedent("""
                    import sys
                    print("SHOULD NEVER RUN: the full suite must never execute from this hook")
                    sys.exit(1)
                """).strip() + "\n",
                encoding="utf-8",
            )
            (root / "hooks").mkdir()
            return root

        # A deliberately-broken edited file: real py_compile on a syntax
        # error genuinely fails.
        broken_root = make_root("broken-project")
        bad_py = broken_root / "hooks" / "bad.py"
        bad_py.write_text("def f(:\n", encoding="utf-8")
        state_dir_broken = tmp_path / "state-broken"
        session_broken = "sess-broken"
        flag_broken = state_dir_broken / session_broken
        state_dir_broken.mkdir(parents=True)
        flag_broken.write_text(
            json.dumps({"attempts": 0, "root": str(broken_root), "paths": [str(bad_py)]}),
            encoding="utf-8",
        )
        proc = run_hook({"session_id": session_broken}, {"TESTING_FLOOR_STATE_DIR": str(state_dir_broken)})
        ok = (
            proc.returncode == 0
            and '"decision": "block"' in proc.stdout
            and "py_compile" in proc.stdout
            and "SHOULD NEVER RUN" not in proc.stdout
        )
        print(f"[{'PASS' if ok else 'FAIL'}] real-detection: a real py_compile syntax error blocks the turn, full suite never runs -> exit={proc.returncode} stdout={proc.stdout.strip()!r}")
        if not ok:
            fails.append("real detection: py_compile failure blocks, full suite never runs")

        # A genuinely valid edited file: real py_compile succeeds.
        passing_root = make_root("passing-project")
        good_py = passing_root / "hooks" / "good.py"
        good_py.write_text("x = 1\n", encoding="utf-8")
        state_dir_pass = tmp_path / "state-real-pass"
        session_pass = "sess-real-pass"
        flag_pass = state_dir_pass / session_pass
        state_dir_pass.mkdir(parents=True)
        flag_pass.write_text(
            json.dumps({"attempts": 0, "root": str(passing_root), "paths": [str(good_py)]}),
            encoding="utf-8",
        )
        proc2 = run_hook({"session_id": session_pass}, {"TESTING_FLOOR_STATE_DIR": str(state_dir_pass)})
        ok2 = proc2.returncode == 0 and proc2.stdout.strip() == "" and not flag_pass.exists()
        print(f"[{'PASS' if ok2 else 'FAIL'}] real-detection: a valid edited .py allows the turn and clears the flag, full suite never runs -> exit={proc2.returncode} stdout={proc2.stdout.strip()!r}")
        if not ok2:
            fails.append("real detection: passing py_compile case allows")

        # An old state file with no "paths" key at all (predates this fix):
        # the scripts-repo row has nothing targeted, so it passes even
        # though its ci/run_all.py marker would fail if it ever ran.
        nopaths_root = make_root("nopaths-project")
        state_dir_nopaths = tmp_path / "state-nopaths"
        session_nopaths = "sess-nopaths"
        flag_nopaths = state_dir_nopaths / session_nopaths
        state_dir_nopaths.mkdir(parents=True)
        flag_nopaths.write_text(json.dumps({"attempts": 0, "root": str(nopaths_root)}), encoding="utf-8")
        proc3 = run_hook({"session_id": session_nopaths}, {"TESTING_FLOOR_STATE_DIR": str(state_dir_nopaths)})
        ok3 = proc3.returncode == 0 and proc3.stdout.strip() == "" and not flag_nopaths.exists()
        print(f"[{'PASS' if ok3 else 'FAIL'}] real-detection: old state file with no \"paths\" key passes, never falls back to the full suite -> exit={proc3.returncode} stdout={proc3.stdout.strip()!r}")
        if not ok3:
            fails.append("real detection: no-paths state falls back to pass, not the full suite")

    return fails


def dual_stack_checks() -> list:
    """Regression for todo 427 Notes item 4: `detect_stack()` returned a
    single `(label, argv)` tuple and stopped at the first marker-file hit
    in a fixed priority order, so a dual-stack repo (the exact Tauri shape
    `skills/test/SKILL.md` names: Cargo.toml + package.json) only ever got
    ONE stack's checks run, though the module docstring claimed parity with
    that SKILL.md's "run every row it matches" rule. Reproduced with a
    scratch dir holding both markers and a fake `runner` that returns a
    DIFFERENT, distinguishable result per stack (rust passes, node fails),
    so the test can tell whether both actually ran or only one did.
    """
    fails = []
    lib = _testlib.load_module("testing_floor_lib", _HOOKS_DIR / "_testing_floor_lib.py")

    with tempfile.TemporaryDirectory(prefix="testing-floor-dual-stack-") as tmp:
        root = Path(tmp)
        (root / "Cargo.toml").write_text('[package]\nname = "x"\n', encoding="utf-8")
        # A real scripts.test entry - an empty/placeholder one would (correctly)
        # be excluded by the node-row check below, which would defeat this
        # test's actual purpose of proving BOTH stacks get checked.
        (root / "package.json").write_text(json.dumps({"scripts": {"test": "vitest run"}}), encoding="utf-8")

        stacks = lib.detect_stack(root)
        labels = [label for label, _argv in stacks]
        ok = set(labels) == {"rust", "node"}
        print(f"[{'PASS' if ok else 'FAIL'}] lib: detect_stack names BOTH rust and node for a Cargo.toml+package.json repo -> {stacks!r}")
        if not ok:
            fails.append("detect_stack returns both matches for a dual-stack repo")

        def fake_runner(argv, **kwargs):
            # rust passes, node fails - distinguishable per-stack outcomes
            # so a joined summary/ok that ignored one stack is detectable.
            if Path(argv[0]).stem.lower() == "cargo":
                return _testlib.FakeProc(0, "RUST-MARKER: cargo test passed")
            return _testlib.FakeProc(1, "NODE-MARKER: npm test failed")

        ok_all, summary = lib.run_checks(root, runner=fake_runner)
        names_both = "rust" in summary and "node" in summary
        markers_both = "RUST-MARKER" in summary and "NODE-MARKER" in summary
        ok = (ok_all is False) and names_both and markers_both
        print(f"[{'PASS' if ok else 'FAIL'}] lib: run_checks aggregates both stacks (ok=False, summary names both) -> ok={ok_all!r} summary={summary!r}")
        if not ok:
            fails.append("run_checks aggregates dual-stack results and names both")

    return fails


def scripts_repo_targeting_checks() -> list:
    """Regression for todo 427 defect 1: the scripts-repo row used to run
    the whole `ci/run_all.py` suite (all 46 `hooks/test_*.py` files,
    roughly 10 minutes - far past DEFAULT_TIMEOUT_SECONDS) on every turn
    that edited a hook `.py` file, which would time out and block every
    such turn. Reproduced with an injectable runner that RECORDS every
    argv it's called with, so the test can assert exactly which commands
    ran - py_compile + the one matched self-test, never `ci/run_all.py`.
    """
    fails = []
    lib = _testlib.load_module("testing_floor_lib_for_scripts_repo_test", _HOOKS_DIR / "_testing_floor_lib.py")

    with tempfile.TemporaryDirectory(prefix="testing-floor-scripts-repo-") as tmp:
        root = Path(tmp)
        (root / "ci").mkdir()
        (root / "ci" / "run_all.py").write_text("import sys; sys.exit(1)\n", encoding="utf-8")
        (root / "hooks").mkdir()
        (root / "hooks" / "foo-bar.py").write_text("x = 1\n", encoding="utf-8")
        (root / "hooks" / "test_foo_bar.py").write_text("print('ran')\n", encoding="utf-8")

        recorder = _testlib.RecordingRunner()
        calls, fake_runner = recorder.calls, recorder

        ok_all, summary = lib.run_checks(root, runner=fake_runner, paths=["hooks/foo-bar.py"])
        expected = [
            [sys.executable, "-m", "py_compile", str(root / "hooks" / "foo-bar.py")],
            [sys.executable, str(root / "hooks" / "test_foo_bar.py")],
        ]
        ok = ok_all is True and calls == expected
        print(f"[{'PASS' if ok else 'FAIL'}] scripts-repo targeting: runs exactly py_compile + matched self-test, never ci/run_all.py -> calls={calls!r}")
        if not ok:
            fails.append("scripts-repo targeting: exact argv, no full suite")

        # No paths at all -> nothing targeted, passes, never calls the runner.
        def must_not_be_called(argv, **kwargs):
            raise AssertionError("runner must not be called when no paths are recorded")

        ok_empty, summary_empty = lib.run_checks(root, runner=must_not_be_called, paths=None)
        ok2 = ok_empty is True and "nothing targeted" in summary_empty
        print(f"[{'PASS' if ok2 else 'FAIL'}] scripts-repo targeting: no paths -> passes without running anything -> {summary_empty!r}")
        if not ok2:
            fails.append("scripts-repo targeting: no paths passes without running")

        # hooks/_hooklib.py has no test_hooklib.py pair -> py_compile only.
        recorder2 = _testlib.RecordingRunner()
        calls2, fake_runner2 = recorder2.calls, recorder2

        (root / "hooks" / "_hooklib.py").write_text("y = 2\n", encoding="utf-8")
        ok_all2, _summary2 = lib.run_checks(root, runner=fake_runner2, paths=["hooks/_hooklib.py"])
        ok3 = ok_all2 is True and calls2 == [[sys.executable, "-m", "py_compile", str(root / "hooks" / "_hooklib.py")]]
        print(f"[{'PASS' if ok3 else 'FAIL'}] scripts-repo targeting: a hook with no test pair runs py_compile only -> calls={calls2!r}")
        if not ok3:
            fails.append("scripts-repo targeting: no-pair hook is py_compile only")

    return fails


def node_test_script_checks() -> list:
    """Regression for todo 427 defect 2: the node row used to fire on bare
    `package.json` existence, so `npm test` would exit 1 ("Missing script:
    test") for a project that genuinely has no tests. Fixed to read
    `scripts.test` and treat npm's own default placeholder
    (`echo "Error: no test specified" && exit 1`) as no test script too.
    """
    fails = []
    lib = _testlib.load_module("testing_floor_lib_for_node_test_script", _HOOKS_DIR / "_testing_floor_lib.py")

    cases = [
        ({}, False, "no scripts key at all"),
        ({"scripts": {}}, False, "empty scripts object"),
        ({"scripts": {"test": ""}}, False, "empty test script string"),
        ({"scripts": {"test": 'echo "Error: no test specified" && exit 1'}}, False, "npm default placeholder"),
        ({"scripts": {"test": "vitest run"}}, True, "a real test script"),
    ]
    for pkg, expect_node, label in cases:
        with tempfile.TemporaryDirectory(prefix="testing-floor-node-script-") as tmp:
            root = Path(tmp)
            (root / "package.json").write_text(json.dumps(pkg), encoding="utf-8")
            stacks = lib.detect_stack(root)
            got_node = any(stack_label == "node" for stack_label, _argv in stacks)
            ok = got_node == expect_node
            print(f"[{'PASS' if ok else 'FAIL'}] node scripts.test: {label} -> node row present={got_node} (expected {expect_node})")
            if not ok:
                fails.append(f"node scripts.test: {label}")

    return fails


def node_opt_out_checks() -> list:
    """A package with a server-backed `npm test` (mc_plugins_tag's e2e/ bot
    suite) must not run as a per-turn fast check, but a syntax error in an
    edited .mjs there must still fail the floor."""
    fails = []
    lib = _testlib.load_module("testing_floor_lib_for_node_opt_out", _HOOKS_DIR / "_testing_floor_lib.py")
    real_test = {"scripts": {"test": "node run-all.mjs"}}

    def labels(root):
        return [label for label, _argv in lib.detect_stack(root)]

    def check(name, ok):
        print(f"[{'PASS' if ok else 'FAIL'}] node opt-out: {name}")
        if not ok:
            fails.append(f"node opt-out: {name}")

    with tempfile.TemporaryDirectory(prefix="testing-floor-optout-") as tmp:
        root = Path(tmp)
        (root / "package.json").write_text(json.dumps({**real_test, "testing-floor": "skip"}), encoding="utf-8")
        got = labels(root)
        check(f"marker skips the node row and falls back to the syntax row -> {got!r}", got == ["node syntax"])

    with tempfile.TemporaryDirectory(prefix="testing-floor-optout-") as tmp:
        e2e = Path(tmp) / "e2e"
        e2e.mkdir()
        (e2e / "package.json").write_text(json.dumps(real_test), encoding="utf-8")
        got = labels(e2e)
        check(f"a package in a directory named e2e is skipped without a marker -> {got!r}", got == ["node syntax"])

    # Negative: any other marker value, and an ordinary directory, still run npm test.
    for pkg, dirname, label in [
        ({**real_test, "testing-floor": "run"}, "app", "a marker value other than skip"),
        ({**real_test, "testing-floor": True}, "app", "a non-string marker"),
        (real_test, "app", "no marker in an ordinary directory"),
        (real_test, "e2e-helpers", "a directory merely starting with e2e"),
    ]:
        with tempfile.TemporaryDirectory(prefix="testing-floor-optout-") as tmp:
            root = Path(tmp) / dirname
            root.mkdir()
            (root / "package.json").write_text(json.dumps(pkg), encoding="utf-8")
            got = labels(root)
            check(f"{label} keeps the node row -> {got!r}", got == ["node"])

    with tempfile.TemporaryDirectory(prefix="testing-floor-optout-") as tmp:
        root = Path(tmp)
        (root / "package.json").write_text(json.dumps({**real_test, "testing-floor": "skip"}), encoding="utf-8")
        (root / "good.mjs").write_text("export const a = 1;\n", encoding="utf-8")
        (root / "bad.mjs").write_text("export const = ;\n", encoding="utf-8")
        (root / "notes.md").write_text("not js\n", encoding="utf-8")

        calls = []

        def recording_runner(argv, **kwargs):
            calls.append(list(argv))
            return type("P", (), {"returncode": 0, "stdout": "", "stderr": ""})()

        ok, summary = lib.run_checks(root, runner=recording_runner, paths=["good.mjs", "notes.md", "gone.mjs", "node_modules/x/y.js"])
        only_node_check = len(calls) == 1 and calls[0][:2] == ["node", "--check"] and calls[0][2].endswith("good.mjs")
        check(f"edited existing JS gets one node --check and npm test never runs -> calls={calls!r}", ok and only_node_check)

        calls.clear()
        ok, summary = lib.run_checks(root, runner=recording_runner, paths=["notes.md"])
        check(f"no edited JS means nothing runs and the turn passes -> calls={calls!r}", ok and calls == [])

        calls.clear()
        ok, summary = lib.run_checks(root, runner=recording_runner, paths=[])
        check("an empty path list passes without running anything", ok and calls == [])

        if shutil.which("node"):
            ok, summary = lib.run_checks(root, paths=["good.mjs"])
            check(f"real node accepts a valid edited .mjs -> {summary[-80:]!r}", ok)
            ok, summary = lib.run_checks(root, paths=["good.mjs", "bad.mjs"])
            check(f"real node still fails a syntax error in an edited .mjs -> ok={ok}", (not ok) and "bad.mjs" in summary)
        else:
            print("[SKIP] node opt-out: node not on PATH, real syntax-error case not run")

    return fails


def _write_transcript(path: Path, entries: list) -> None:
    path.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")


def _tool_call(tool_use_id: str, name: str, result_text: str) -> list:
    return [
        {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": tool_use_id, "name": name, "input": {"prompt": "x"}},
        ]}},
        {"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": tool_use_id, "content": [{"type": "text", "text": result_text}]},
        ]}},
    ]


def _agent_launch(tool_use_id: str, result_text: str) -> list:
    return _tool_call(tool_use_id, "Agent", result_text)


def _notification(*agent_ids: str) -> dict:
    ids = "".join(f"<task-id>{a}</task-id>\n" for a in agent_ids)
    text = f"<task-notification>\n{ids}<tool-use-id>toolu_X</tool-use-id>\n<status>completed</status>\n</task-notification>"
    # The real transcript shape: the harness writes it as a queue-operation entry.
    return {"type": "queue-operation", "operation": "enqueue", "content": text}


def background_agent_checks() -> list:
    """A turn that ends while this session's own background builders are
    still editing must not run the floor over their half-written output:
    the gate defers (allows the turn, keeps the flag) until they report."""
    fails = []
    lib = _testlib.load_module("testing_floor_lib_for_bg_test", _HOOKS_DIR / "_testing_floor_lib.py")
    launched = "Async agent launched successfully.\nagentId: a1f00 (internal ID)\nThe agent is working in the background."
    resumed = json.dumps({"success": True, "resumedAgentId": "a1f00"})

    def check(label, ok, detail):
        print(f"[{'PASS' if ok else 'FAIL'}] background agents: {label} -> {detail}")
        if not ok:
            fails.append(f"background agents: {label}")

    with tempfile.TemporaryDirectory(prefix="testing-floor-bg-") as tmp:
        tmp_path = Path(tmp)
        running_t = tmp_path / "running.jsonl"
        _write_transcript(running_t, _agent_launch("toolu_A", launched))
        done_t = tmp_path / "done.jsonl"
        _write_transcript(done_t, _agent_launch("toolu_A", launched) + [_notification("a1f00")])
        fg_t = tmp_path / "foreground.jsonl"
        _write_transcript(fg_t, _agent_launch("toolu_B", "Builder report: all green."))
        resumed_t = tmp_path / "resumed.jsonl"
        _write_transcript(
            resumed_t,
            _agent_launch("toolu_A", launched) + [_notification("a1f00", "a2bad")]
            + _tool_call("toolu_S", "SendMessage", resumed),
        )
        quoted_t = tmp_path / "quoted.jsonl"
        _write_transcript(
            quoted_t,
            _agent_launch("toolu_A", launched) + [_notification("a1f00")]
            + _tool_call("toolu_Q", "Bash", launched),
        )

        got = lib.running_background_agents(str(running_t))
        check("unreported async launch counts as running", got == {"a1f00"}, got)
        got = lib.running_background_agents(str(done_t))
        check("a task-notification for it means finished", got == set(), got)
        got = lib.running_background_agents(str(resumed_t))
        check("a SendMessage resume after its notification counts as running again", got == {"a1f00"}, got)
        got = lib.running_background_agents(str(quoted_t))
        check("a Bash output quoting the launch text does not count", got == set(), got)
        got = lib.running_background_agents(str(fg_t))
        check("a foreground agent never counts", got == set(), got)
        got = lib.running_background_agents(str(tmp_path / "missing.jsonl"))
        check("an unreadable transcript counts as none running", got == set(), got)

        state_dir = tmp_path / "state"
        for label, transcript, expect_block in (
            ("running builder defers a failing check", running_t, False),
            ("finished builder lets a failing check block", done_t, True),
        ):
            state_dir.mkdir(exist_ok=True)
            flag = state_dir / "s1"
            flag.write_text(json.dumps({"attempts": 0, "root": tmp, "paths": []}), encoding="utf-8")
            got = guard.evaluate(
                {"session_id": "s1", "transcript_path": str(transcript)},
                state_dir=state_dir,
                skip_flag_path=tmp_path / "no-skip",
                cap=3,
                run_checks_fn=fake_run_checks(False),
                env={},
            )
            check(label, (got is not None) == expect_block, got)
            if not expect_block:
                check("deferral keeps the flag for the next turn", flag.is_file(), flag.is_file())
    return fails


def _status_entries(*statuses, user_text="iterate the design") -> list:
    """A turn: one real user entry, then one report_turn_status call per
    status in order (the shape iter_turn_tool_uses reads)."""
    entries = [{"type": "user", "message": {"content": user_text}}]
    for i, status in enumerate(statuses):
        entries.append({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": f"toolu_S{i}",
             "name": "mcp__cc_conductor__report_turn_status", "input": {"status": status}},
        ]}})
    return entries


def question_status_checks() -> list:
    """A turn that ends on report_turn_status "question" waits on the dev's
    answer, so the gate lets it through without running checks or spending a
    retry attempt, and keeps the flag so the next non-question turn checks."""
    fails = []

    def check(label, ok, detail):
        print(f"[{'PASS' if ok else 'FAIL'}] question status: {label} -> {detail}")
        if not ok:
            fails.append(f"question status: {label}")

    def fresh_flag(tmp_path, name):
        state_dir = tmp_path / name
        state_dir.mkdir(exist_ok=True)
        flag = state_dir / "s1"
        flag.write_text(json.dumps({"attempts": 0, "root": str(tmp_path), "paths": []}), encoding="utf-8")
        return state_dir, flag

    def evaluate(tmp_path, state_dir, transcript, run_fn, **extra):
        payload = {"session_id": "s1"}
        if transcript is not None:
            payload["transcript_path"] = str(transcript)
        return guard.evaluate(
            payload, state_dir=state_dir, skip_flag_path=tmp_path / "no-skip",
            cap=3, run_checks_fn=run_fn, env={}, **extra,
        )

    with tempfile.TemporaryDirectory(prefix="testing-floor-question-") as tmp:
        tmp_path = Path(tmp)
        ran = []

        def spying_failing_checks(root, **kwargs):
            ran.append(root)
            return (False, "stubbed summary")

        cases = {
            "question": _status_entries("question"),
            "done": _status_entries("done"),
            "done then question": _status_entries("done", "question"),
            "question then done": _status_entries("question", "done"),
            "no status": _status_entries(),
            "uppercase question": _status_entries(" Question "),
        }
        paths = {}
        for name, entries in cases.items():
            paths[name] = tmp_path / (name.replace(" ", "_") + ".jsonl")
            _write_transcript(paths[name], entries)

        for name, expect_block in (
            ("question", False),
            ("done", True),
            ("done then question", False),
            ("question then done", True),
            ("no status", True),
            ("uppercase question", False),
        ):
            state_dir, flag = fresh_flag(tmp_path, "s-" + name.replace(" ", "_"))
            ran.clear()
            got = evaluate(tmp_path, state_dir, paths[name], spying_failing_checks)
            check(f"transcript {name!r} blocks={expect_block}", (got is not None) == expect_block, got)
            if not expect_block:
                check(f"{name!r}: checks were not run", ran == [], ran)
                attempts = json.loads(flag.read_text(encoding="utf-8")).get("attempts")
                check(f"{name!r}: no retry attempt spent", attempts == 0, attempts)
                check(f"{name!r}: flag kept for the next turn", flag.is_file(), flag.is_file())

        # A question from an EARLIER turn does not exempt this turn: only
        # statuses after the latest real user entry count.
        stale = tmp_path / "stale.jsonl"
        _write_transcript(stale, _status_entries("question") + [
            {"type": "user", "message": {"content": "looks good, wire it up"}},
        ])
        state_dir, _ = fresh_flag(tmp_path, "s-stale")
        got = evaluate(tmp_path, state_dir, stale, fake_run_checks(False))
        check("a question from a previous turn does not exempt this one", got is not None, got)

        # Garbage and missing transcripts behave exactly as before: checks run.
        garbage = tmp_path / "garbage.jsonl"
        garbage.write_bytes(b"\xff\xfe not json at all\n{{{\n")
        for label, transcript in (("garbage", garbage), ("missing", tmp_path / "nope.jsonl"), ("absent", None)):
            state_dir, _ = fresh_flag(tmp_path, "s-" + label)
            got = evaluate(tmp_path, state_dir, transcript, fake_run_checks(False))
            check(f"{label} transcript still blocks like before", got is not None, got)

        # The status reader raising must fail open to the old behaviour.
        def boom(_path):
            raise RuntimeError("stubbed status failure")

        state_dir, _ = fresh_flag(tmp_path, "s-boom")
        got = evaluate(tmp_path, state_dir, paths["question"], fake_run_checks(False), status_fn=boom)
        check("a raising status_fn falls back to running the checks", got is not None, got)

        # Seam: status_fn alone decides, no transcript needed.
        state_dir, _ = fresh_flag(tmp_path, "s-seam")
        got = evaluate(tmp_path, state_dir, paths["done"], fake_run_checks(False), status_fn=lambda _p: "question")
        check("status_fn=question allows the turn", got is None, got)

        # The skip-flag/env escape hatches and the pass path are untouched.
        state_dir, flag = fresh_flag(tmp_path, "s-pass")
        got = evaluate(tmp_path, state_dir, paths["done"], fake_run_checks(True))
        check("passing checks still clear the flag on a done turn", got is None and not flag.exists(), got)
    return fails


def launcher_resolution_checks() -> list:
    """Windows ships npm/pnpm/yarn as .cmd shims; subprocess without a
    shell cannot launch a bare `npm`, so the check silently never ran."""
    fails = []
    lib = _testlib.load_module("testing_floor_lib_for_launcher_test", _HOOKS_DIR / "_testing_floor_lib.py")
    for label, which, expect in (
        ("a .cmd shim on PATH replaces the bare name", lambda n: r"C:\nodejs\npm.cmd", [r"C:\nodejs\npm.cmd", "test"]),
        ("nothing on PATH leaves argv as is", lambda n: None, ["npm", "test"]),
    ):
        got = lib.resolve_launcher(["npm", "test"], which=which)
        ok = got == expect
        print(f"[{'PASS' if ok else 'FAIL'}] launcher: {label} -> {got!r}")
        if not ok:
            fails.append(f"launcher: {label}")
    return fails


def git_bash_launcher_checks() -> list:
    """Todo 1139: the node row's package-manager command must run through
    Git for Windows' bash.exe, never a bare `bash` off PATH (this machine
    also has WSL's bash, which would run the wrong filesystem/toolchain),
    and must fall back to the plain cmd.exe launcher when no bash resolves.
    """
    fails = []
    lib = _testlib.load_module("testing_floor_lib_for_git_bash_test", _HOOKS_DIR / "_testing_floor_lib.py")

    with tempfile.TemporaryDirectory(prefix="testing-floor-gitbash-") as tmp:
        tmp_path = Path(tmp)
        real_bash = tmp_path / "bin" / "bash.exe"
        real_bash.parent.mkdir(parents=True)
        real_bash.write_text("", encoding="utf-8")
        git_cmd_dir = tmp_path / "cmd"
        git_cmd_dir.mkdir()
        git_exe_in_cmd = git_cmd_dir / "git.exe"
        git_exe_in_cmd.write_text("", encoding="utf-8")
        git_exe_in_bin = real_bash.parent / "git.exe"
        git_exe_in_bin.write_text("", encoding="utf-8")

        # git.exe resolves to <root>/cmd/git.exe (the common PATH shape) ->
        # bash.exe is found as the sibling of cmd's PARENT's bin dir.
        got = lib.resolve_git_bash(which=lambda n: str(git_exe_in_cmd) if n == "git" else None)
        ok = got is not None and os.path.samefile(got, real_bash)
        print(f"[{'PASS' if ok else 'FAIL'}] git-bash: resolves via git.exe in a sibling cmd/ dir -> {got!r}")
        if not ok:
            fails.append("git-bash: resolve via sibling cmd/ dir")

        # git.exe resolves directly inside bin/ (bash.exe's own directory).
        got2 = lib.resolve_git_bash(which=lambda n: str(git_exe_in_bin) if n == "git" else None)
        ok2 = got2 is not None and os.path.samefile(got2, real_bash)
        print(f"[{'PASS' if ok2 else 'FAIL'}] git-bash: resolves via git.exe in the same bin/ dir -> {got2!r}")
        if not ok2:
            fails.append("git-bash: resolve via same bin/ dir")

        # `which("bash")` must never even be consulted - this machine's own
        # bare "bash" is WSL's, and resolving it would run the check against
        # the wrong filesystem/toolchain entirely.
        which_calls = []

        def which_tracks(n):
            which_calls.append(n)
            if n == "bash":
                return r"C:\Windows\System32\bash.exe"  # WSL's launcher stub
            return None

        lib.resolve_git_bash(which=which_tracks)
        ok3 = "bash" not in which_calls
        print(f"[{'PASS' if ok3 else 'FAIL'}] git-bash: never consults which(\"bash\") -> calls={which_calls!r}")
        if not ok3:
            fails.append("git-bash: never consults which(bash)")

        # Env override (test-only injection point, mirrors the other *_ENV vars).
        other_bash = tmp_path / "other-bash.exe"
        other_bash.write_text("", encoding="utf-8")
        os.environ["TESTING_FLOOR_BASH_EXE"] = str(other_bash)
        try:
            got4 = lib.resolve_git_bash(which=lambda n: None)
        finally:
            del os.environ["TESTING_FLOOR_BASH_EXE"]
        ok4 = got4 == str(other_bash)
        print(f"[{'PASS' if ok4 else 'FAIL'}] git-bash: env override wins -> {got4!r}")
        if not ok4:
            fails.append("git-bash: env override wins")

        # bash_launch_argv shape: a login shell running the joined, quoted command.
        argv = lib.bash_launch_argv(["pnpm", "test"], str(real_bash))
        ok5 = argv == [str(real_bash), "-lc", "pnpm test"]
        print(f"[{'PASS' if ok5 else 'FAIL'}] git-bash: bash_launch_argv builds `bash -lc \"pnpm test\"` -> {argv!r}")
        if not ok5:
            fails.append("git-bash: bash_launch_argv shape")

        # run_stack_check's node row prefers the resolved bash launcher...
        recording_runner = _testlib.RecordingRunner()
        calls = recording_runner.calls

        ok_result, _summary = lib.run_stack_check(
            "node", ["pnpm", "test"], tmp_path, 300, recording_runner,
            resolve_bash=lambda: str(real_bash),
        )
        ok6 = ok_result is True and calls == [[str(real_bash), "-lc", "pnpm test"]]
        print(f"[{'PASS' if ok6 else 'FAIL'}] git-bash: run_stack_check's node row launches via the resolved bash -> calls={calls!r}")
        if not ok6:
            fails.append("git-bash: run_stack_check prefers resolved bash for node")

        # ...and falls back to the plain (cmd.exe) launcher when no bash
        # resolves. A nonsense command name so this check doesn't depend on
        # whether a real "pnpm" happens to resolve via shutil.which on
        # whatever machine runs this suite.
        recording_runner2 = _testlib.RecordingRunner()
        calls2 = recording_runner2.calls

        ok_result2, _summary2 = lib.run_stack_check(
            "node", ["totally-fake-pm-xyz", "test"], tmp_path, 300, recording_runner2,
            resolve_bash=lambda: None,
        )
        ok7 = ok_result2 is True and calls2 == [["totally-fake-pm-xyz", "test"]]
        print(f"[{'PASS' if ok7 else 'FAIL'}] git-bash: run_stack_check falls back to the plain launcher when no bash resolves -> calls={calls2!r}")
        if not ok7:
            fails.append("git-bash: run_stack_check falls back without bash")

        # A non-node row (rust) must never consult resolve_bash at all.
        def must_not_be_called():
            raise AssertionError("resolve_bash must not be called for a non-node row")

        ok_result3, _summary3 = lib.run_stack_check(
            "rust", ["cargo", "test"], tmp_path, 300, recording_runner2,
            resolve_bash=must_not_be_called,
        )
        print("[PASS] git-bash: a non-node row never consults resolve_bash")

    return fails


def infra_failure_checks() -> list:
    """A check that cannot launch or cannot finish says nothing about the
    edit, and blocking on it held peer sessions for up to 3 x 300s (cueline
    2026-10-08: a pnpm shim cmd.exe cannot run, and a rust build contended
    by a concurrent builder)."""
    fails = []
    lib = _testlib.load_module("testing_floor_lib_for_infra_test", _HOOKS_DIR / "_testing_floor_lib.py")

    def unlaunchable(argv, **kwargs):
        return _testlib.FakeProc(1, stderr="'\"C:\\pnpm\\..\\node_modules\\pnpm\\pnpm\"' is not recognized as an internal or external command,")

    def hangs(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, 300)

    def real_failure(argv, **kwargs):
        return _testlib.FakeProc(1, stdout="FAIL src/a.test.ts")

    def bash_cannot_find_pm(argv, **kwargs):
        return _testlib.FakeProc(127, stderr="bash: line 1: pnpm: command not found")

    # A suite whose own test shells out to a missing tool prints the same
    # phrase but exits 1, and that is a real failure of the edit under test.
    def failure_mentioning_command_not_found(argv, **kwargs):
        return _testlib.FakeProc(1, stdout="FAIL src/a.test.ts\nError: sh: ffprobe: command not found")

    with tempfile.TemporaryDirectory(prefix="testing-floor-infra-") as tmp:
        for label, runner, expect_ok in (
            ("a shim cmd.exe cannot launch is not verified, not failed", unlaunchable, True),
            ("a timed-out check is not verified, not failed", hangs, True),
            ("a real test failure still fails", real_failure, False),
            ("bash reporting the package manager missing (exit 127) is not verified", bash_cannot_find_pm, True),
            ("a failing suite that merely prints 'command not found' still fails", failure_mentioning_command_not_found, False),
        ):
            ok, summary = lib.run_stack_check("node", ["npm", "test"], Path(tmp), 300, runner)
            good = ok == expect_ok
            print(f"[{'PASS' if good else 'FAIL'}] infra: {label} -> ok={ok} {summary[:120]!r}")
            if not good:
                fails.append(f"infra: {label}")
    return fails


def node_sweep_ownership_checks() -> list:
    """The node orphan sweep killed every vitest/turbo/tinypool on the machine
    (cueline 2026-10-08: a backgrounded vitest died mid-suite with exit -1).
    It may only kill processes that appeared during its own check AND name the
    check root. Real node canaries stand in for vitest: their command line
    carries the matched words as inert extra arguments."""
    import shutil
    import time

    fails = []
    lib = _testlib.load_module("testing_floor_lib_for_sweep_test", _HOOKS_DIR / "_testing_floor_lib.py")
    node = shutil.which("node")
    if not node:
        print("[SKIP] sweep: node not on PATH")
        return fails

    def check(label, good):
        print(f"[{'PASS' if good else 'FAIL'}] sweep: {label}")
        if not good:
            fails.append(f"sweep: {label}")

    def spawn(*extra):
        return subprocess.Popen(
            [node, "-e", "setTimeout(()=>{},60000)", *extra],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )

    def alive(p):
        return p.poll() is None

    def wait_listed(pids, timeout=15.0):
        # Win32_Process can lag a freshly spawned process by a moment.
        deadline = time.time() + timeout
        while time.time() < deadline:
            seen = lib.list_node_runner_processes() or {}
            if all(pid in seen for pid in pids):
                return seen
            time.sleep(0.3)
        return lib.list_node_runner_processes() or {}

    with tempfile.TemporaryDirectory(prefix="testing-floor-sweep-") as tmp:
        root = Path(tmp)
        procs = []
        try:
            old_same_root = spawn("vitest-canary", "tinypool-canary", str(root / "node_modules" / "vitest"))
            old_other_root = spawn("vitest-canary", "C:\\elsewhere\\node_modules\\vitest")
            procs += [old_same_root, old_other_root]
            wait_listed([old_same_root.pid, old_other_root.pid])
            before = lib.list_node_runner_processes()
            check("snapshot lists the pre-existing canaries",
                  before is not None and old_same_root.pid in before and old_other_root.pid in before)

            # Spawned after the snapshot: one names the root (the check's own
            # child), one names another repo (a peer session's fresh run).
            new_same_root = spawn("vitest-canary", str(root / "node_modules" / "tinypool"))
            new_other_root = spawn("vitest-canary", "C:\\elsewhere\\node_modules\\vitest")
            procs += [new_same_root, new_other_root]
            wait_listed([new_same_root.pid, new_other_root.pid])

            lib.sweep_node_orphans(before=before, root=root)
            for _ in range(30):
                if not alive(new_same_root):
                    break
                time.sleep(0.2)

            check("a process that predates the check survives, even naming the root", alive(old_same_root))
            check("a pre-existing process for another repo survives", alive(old_other_root))
            check("a new process naming another repo survives", alive(new_other_root))
            check("a new process naming the check root is cleaned up", not alive(new_same_root))

            # Fail-safe: without a snapshot or root, ownership is unprovable.
            survivor = spawn("vitest-canary", str(root / "node_modules" / "vitest"))
            procs.append(survivor)
            wait_listed([survivor.pid])
            lib.sweep_node_orphans(before=None, root=root)
            lib.sweep_node_orphans(before=before, root=None)
            time.sleep(0.5)
            check("no snapshot or no root kills nothing", alive(survivor))
        finally:
            for p in procs:
                if p.poll() is None:
                    p.kill()
                p.wait()

    # Seam-level negatives: must never raise, and an unavailable listing kills nothing.
    killed = []
    lib.sweep_node_orphans(before={}, root=Path("."), lister=lambda: None, killer=killed.append)
    check("a failed process listing kills nothing", killed == [])

    # A relative or filesystem root must not match unrelated command lines.
    peers = {7: "node C:/elsewhere/node_modules/vitest/vitest.mjs run", 8: "node /usr/lib/tinypool.js"}
    killed = []
    lib.sweep_node_orphans(before={}, root=Path("."), lister=lambda: peers, killer=killed.append)
    check("a relative '.' root kills no unrelated process", killed == [])
    lib.sweep_node_orphans(before={}, root="", lister=lambda: peers, killer=killed.append)
    check("an empty root kills no unrelated process", killed == [])
    lib.sweep_node_orphans(before={}, root=Path(Path.cwd().anchor), lister=lambda: peers, killer=killed.append)
    check("a filesystem root kills nothing", killed == [])
    owned = {9: f"node {Path.cwd().as_posix()}/node_modules/vitest/vitest.mjs run"}
    lib.sweep_node_orphans(before={}, root=Path("."), lister=lambda: owned, killer=killed.append)
    check("a relative root still cleans a process naming the resolved cwd", killed == [9])
    killed = []

    def boom():
        raise OSError("listing exploded")
    try:
        lib.sweep_node_orphans(before={}, root=Path("."), lister=boom, killer=killed.append)
        check("a raising lister never propagates", True)
    except Exception:
        check("a raising lister never propagates", False)
    return fails


def close_session_checks() -> list:
    """A turn that already called close_session has no later turn in which to
    fix anything, and the host only ends the session when the turn completes,
    so a blocked Stop leaves a chat open that was reported closed (seen
    2026-11-04)."""
    fails = []

    def check(label, ok, detail):
        print(f"[{'PASS' if ok else 'FAIL'}] close_session: {label} -> {detail}")
        if not ok:
            fails.append(f"close_session: {label}")

    def entries_with(*tool_names, user_text="close it"):
        entries = [{"type": "user", "message": {"content": user_text}}]
        for i, name in enumerate(tool_names):
            entries.append({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": f"toolu_C{i}", "name": name, "input": {}},
            ]}})
        return entries

    with tempfile.TemporaryDirectory(prefix="testing-floor-close-") as tmp:
        tmp_path = Path(tmp)
        ran = []

        def spying_failing_checks(root, **kwargs):
            ran.append(root)
            return (False, "stubbed summary")

        def run_case(name, entries, **extra):
            state_dir = tmp_path / ("s-" + name.replace(" ", "_"))
            state_dir.mkdir(exist_ok=True)
            flag = state_dir / "s1"
            flag.write_text(json.dumps({"attempts": 0, "root": tmp, "paths": []}), encoding="utf-8")
            transcript = tmp_path / (name.replace(" ", "_") + ".jsonl")
            _write_transcript(transcript, entries)
            ran.clear()
            got = guard.evaluate(
                {"session_id": "s1", "transcript_path": str(transcript)},
                state_dir=state_dir, skip_flag_path=tmp_path / "no-skip",
                cap=3, run_checks_fn=spying_failing_checks, env={}, **extra,
            )
            return got, flag

        got, flag = run_case("closed", entries_with("mcp__cc_conductor__close_session"))
        check("a turn that called close_session is never blocked", got is None, got)
        check("closed: checks were not run", ran == [], ran)
        attempts = json.loads(flag.read_text(encoding="utf-8")).get("attempts") if flag.is_file() else None
        check("closed: no retry attempt spent", attempts == 0, attempts)

        got, _ = run_case("closed after status", entries_with(
            "mcp__cc_conductor__report_turn_status", "mcp__cc_conductor__close_session"))
        check("close_session among other calls still exempts", got is None, got)

        got, _ = run_case("not closed", entries_with("Edit", "mcp__cc_conductor__report_turn_status"))
        check("a turn without close_session still blocks on a red check", got is not None, got)

        got, _ = run_case("lookalike", entries_with("mcp__cc_conductor__close_session_note", "close_sessions"))
        check("a differently named tool does not exempt", got is not None, got)

        # An earlier turn's close_session does not exempt a later turn.
        stale = entries_with("mcp__cc_conductor__close_session") + [
            {"type": "user", "message": {"content": "actually keep going"}},
        ]
        got, _ = run_case("stale", stale)
        check("a close_session from a previous turn does not exempt this one", got is not None, got)

        def boom(_path):
            raise RuntimeError("stubbed close reader failure")

        got, _ = run_case("boom", entries_with("mcp__cc_conductor__close_session"), closed_fn=boom)
        check("a raising close reader falls back to running the checks", got is not None, got)

        def with_result(is_error):
            entries = entries_with("mcp__cc_conductor__close_session")
            result = {"type": "tool_result", "tool_use_id": "toolu_C0", "content": [{"type": "text", "text": "refused"}]}
            if is_error is not None:
                result["is_error"] = is_error
            return entries + [{"type": "user", "message": {"content": [result]}}]

        got, _ = run_case("errored", with_result(True))
        check("a close_session call that returned an error does not exempt the gate", got is not None, got)
        got, _ = run_case("succeeded", with_result(False))
        check("a close_session call that returned ok still exempts", got is None, got)
        got, _ = run_case("unmarked", with_result(None))
        check("a close_session result without is_error still exempts", got is None, got)
        # Retry: the first close errored, a second one succeeded.
        retried = entries_with("mcp__cc_conductor__close_session", "mcp__cc_conductor__close_session")
        retried += [{"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "toolu_C0", "is_error": True, "content": "refused"},
            {"type": "tool_result", "tool_use_id": "toolu_C1", "content": "closed"},
        ]}}]
        got, _ = run_case("retried", retried)
        check("an errored close followed by a successful one exempts", got is None, got)

        # A Conductor sub ends its job with finish_subchat, not close_session.
        got, flag = run_case("finished", entries_with("mcp__cc_conductor__finish_subchat"))
        check("a turn that called finish_subchat is never blocked", got is None, got)
        check("finished: checks were not run", ran == [], ran)
        finished_refused = entries_with("mcp__cc_conductor__finish_subchat") + [{"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "toolu_C0", "is_error": True, "content": "refused"},
        ]}}]
        got, _ = run_case("finish refused", finished_refused)
        check("a finish_subchat call that returned an error does not exempt the gate", got is not None, got)
        got, _ = run_case("finish lookalike", entries_with("mcp__cc_conductor__finish_subchat_draft"))
        check("a differently named finish tool does not exempt", got is not None, got)
    return fails


def environment_failure_checks() -> list:
    """A check that dies from the machine (full disk, a build script's access
    violation) says nothing about the edit, so it is reported as not verified
    instead of a block. A real compile error still fails."""
    fails = []
    lib = _testlib.load_module("testing_floor_lib_for_env_test", _HOOKS_DIR / "_testing_floor_lib.py")

    cases = (
        ("disk full (os error 112)", _testlib.FakeProc(101, stderr="error: failed to write\nThere is not enough space on the disk. (os error 112)"), True),
        ("disk full phrase alone", _testlib.FakeProc(101, stderr="No space left on device"), True),
        ("build script access violation", _testlib.FakeProc(101, stderr="process didn't exit successfully: build-script-build (exit code: 0xc0000005, STATUS_ACCESS_VIOLATION)"), True),
        ("a real compile error", _testlib.FakeProc(101, stderr="error[E0308]: mismatched types\n --> src/main.rs:3:5"), False),
        ("compile error text mentioning nothing environmental", _testlib.FakeProc(1, stdout="FAIL src/a.test.ts"), False),
        # A failing test that prints or asserts on a marker is a real failure, not a dead machine.
        ("vitest FAIL line plus echoed marker", _testlib.FakeProc(1, stdout="FAIL src/disk.test.ts > full\nAssertionError: expected 'no space left on device'"), False),
        ("cargo test FAILED line plus echoed os error 112", _testlib.FakeProc(101, stdout="test disk::full ... FAILED\nstdout: os error 112"), False),
        ("cargo ok summary (0 failed) plus a later disk-full death", _testlib.FakeProc(101, stdout="test result: ok. 12 passed; 0 failed; 0 ignored", stderr="No space left on device"), True),
        ("pytest summary plus echoed marker", _testlib.FakeProc(1, stdout="E   OSError: no space left on device\n1 failed, 3 passed in 0.2s"), False),
        ("compile error code plus echoed marker", _testlib.FakeProc(101, stderr="error[E0308]: mismatched types\nnote: 0xc0000005 in a doc string"), False),
        ("marker in a test body, node:test not ok line", _testlib.FakeProc(1, stdout="not ok 1 - handles ENOSPC\n  message: 'no space left on device'"), False),
    )
    with tempfile.TemporaryDirectory(prefix="testing-floor-env-") as tmp:
        for label, proc, expect_ok in cases:
            ok, summary = lib.run_stack_check("rust", ["cargo", "check"], Path(tmp), 300, lambda argv, _p=proc, **kw: _p)
            good = ok == expect_ok
            print(f"[{'PASS' if good else 'FAIL'}] environment: {label} -> ok={ok} {summary[:100]!r}")
            if not good:
                fails.append(f"environment: {label}")
            if expect_ok and good and "not verified" not in summary:
                print(f"[FAIL] environment: {label}: summary does not say 'not verified' -> {summary[:100]!r}")
                fails.append(f"environment: {label}: summary wording")
        # An environment failure on a passing run is irrelevant: exit 0 stays a pass.
        ok, _ = lib.run_stack_check("rust", ["cargo", "check"], Path(tmp), 300, lambda argv, **kw: _testlib.FakeProc(0, stdout="Finished"))
        print(f"[{'PASS' if ok else 'FAIL'}] environment: exit 0 still passes -> ok={ok}")
        if not ok:
            fails.append("environment: exit 0 still passes")
    return fails


def flutter_verdict_checks() -> list:
    """`fvm flutter test` exits 0 even on a failing run (2026-08-13), so the
    verdict comes from stdout. A green run whose output lacks the exact
    'All tests passed!' line was reported as 'flutter check failed (exit 0)'
    (seen 2026-10-13); only a real failure marker may fail the row."""
    fails = []
    lib = _testlib.load_module("testing_floor_lib_for_flutter_test", _HOOKS_DIR / "_testing_floor_lib.py")

    cases = (
        ("green run", _testlib.FakeProc(0, stdout="00:02 +93: All tests passed!\n"), True),
        ("green run with skips", _testlib.FakeProc(0, stdout="00:02 +93 ~2: All tests passed!\n"), True),
        ("exit 0 with a failure summary", _testlib.FakeProc(0, stdout="00:03 +90 -3: Some tests failed.\n"), False),
        ("exit 0 with a failing counter and no summary", _testlib.FakeProc(0, stdout="00:03 +90 -3: test/a_test.dart: x [E]\n"), False),
        ("exit 1", _testlib.FakeProc(1, stdout="00:03 +90 -3: Some tests failed.\n"), False),
        ("a printed '+3 -1' inside test output is not a failure counter", _testlib.FakeProc(0, stdout="debug: delta +3 -1\n00:02 +93: All tests passed!\n"), True),
        ("exit 0, no verdict line, no failure marker", _testlib.FakeProc(0, stdout="Resolving dependencies...\nRunning \"flutter pub get\"\n"), True),
        ("exit 0, ansi-wrapped pass", _testlib.FakeProc(0, stdout="\x1b[32m00:02 +93: All tests passed!\x1b[0m\n"), True),
    )
    with tempfile.TemporaryDirectory(prefix="testing-floor-flutter-") as tmp:
        for label, proc, expect_ok in cases:
            ok, summary = lib.run_stack_check("flutter", ["fvm", "flutter", "test"], Path(tmp), 300, lambda argv, _p=proc, **kw: _p)
            good = ok == expect_ok
            print(f"[{'PASS' if good else 'FAIL'}] flutter verdict: {label} -> ok={ok} {summary[:100]!r}")
            if not good:
                fails.append(f"flutter verdict: {label}")
    return fails


def _guarded(fn):
    def _run():
        try:
            return fn()
        except Exception as e:
            print(f"[FAIL] {fn.__name__} raised: {e!r}")
            return [fn.__name__]
    return _run


def dont_test_checks() -> list:
    """CLAUDE.md: an explicit "don't test" from the dev stands for the rest of
    the session. The gate reads the session transcript for one and lets the turn
    end without running checks; a tool_result or an assistant line quoting the
    phrase never counts."""
    fails = []

    def check(label, ok, detail):
        print(f"[{'PASS' if ok else 'FAIL'}] dont-test: {label} -> {detail}")
        if not ok:
            fails.append(f"dont-test: {label}")

    with tempfile.TemporaryDirectory(prefix="testing-floor-dont-test-") as tmp:
        tmp_path = Path(tmp)

        def transcript(name, entries):
            path = tmp_path / (name + ".jsonl")
            _write_transcript(path, entries)
            return str(path)

        def user(text):
            return {"type": "user", "message": {"content": text}}

        for name, entries, expected in (
            ("dont test", [user("fix the typo, don't test it")], True),
            ("dont no apostrophe", [user("dont test this please")], True),
            ("skip tests", [user("skip tests for now")], True),
            ("no need to test", [user("no need to test, it is a doc tweak")], True),
            ("persists across later turns", [user("don't run tests"), user("now edit the other file")], True),
            ("block-list user content", [{"type": "user", "message": {"content": [{"type": "text", "text": "skip the tests"}]}}], True),
            ("plain request", [user("please add tests for the parser")], False),
            ("also skip", [user("Also skip tests")], True),
            ("lets skip", [user("let's skip tests")], True),
            ("dash opener", [user("fix it - don't run tests")], True),
            ("feel free", [user("feel free to skip tests")], True),
            ("never run", [user("Never run tests")], True),
            ("question with also", [user("Should I also skip tests?")], False),
            ("question with now", [user("Can we now skip tests?")], False),
            ("reported so", [user("He said so don't test.")], False),
            ("glued dash", [user("foo-skip tests")], False),
            ("never skip", [user("never skip tests")], False),
            ("dont skip", [user("Don't skip tests.")], False),
            ("question about skipping", [user("Should I skip tests?")], False),
            ("never test habit", [user("we never test it.")], False),
            ("without tests feature", [user("add the feature without tests")], False),
            ("reported speech", [user("he said don't test.")], False),
            # Mid-sentence openers (just/and/please) must not lift the clause-start rule.
            ("question with just", [user("Should we just skip the tests?")], False),
            ("question about doing", [user("Do you think I should just skip tests?")], False),
            ("question with and", [user("Should I run lint and skip tests?")], False),
            ("what if", [user("What if we just skip tests?")], False),
            ("reported please", [user("He said please don't test.")], False),
            ("modal just", [user("you could just skip tests.")], False),
            ("clause-start just", [user("Just skip tests.")], True),
            ("clause-start please", [user("Ok. Please don't test.")], True),
            ("wrapped line", [user("don't test\nthe UI")], False),
            ("scoped to a thing", [user("don't test the CSS, but test the parser")], False),
            ("scoped skip", [user("skip the tests that need network")], False),
            ("scoped no need", [user("no need to test X separately, cover it in Y")], False),
            ("assistant quoting the phrase", [user("go"), {"type": "assistant", "message": {"content": [{"type": "text", "text": "you said don't test"}]}}], False),
            ("tool result quoting the phrase", [user("go"), {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t", "content": "skip tests"}]}}], False),
        ):
            got = guard.dev_said_dont_test(transcript(name.replace(" ", "_"), entries))
            check(name, got is expected, got)

        check("missing transcript reads False", guard.dev_said_dont_test(str(tmp_path / "nope.jsonl")) is False, "")
        check("empty path reads False", guard.dev_said_dont_test("") is False, "")

        state_dir = tmp_path / "state"
        state_dir.mkdir()
        flag = state_dir / "s1"
        flag.write_text(json.dumps({"attempts": 0, "root": str(tmp_path), "paths": []}), encoding="utf-8")
        ran = []

        def failing(root, **kwargs):
            ran.append(root)
            return (False, "red")

        payload = {"session_id": "s1", "transcript_path": transcript("said", [user("don't test")])}
        got = guard.evaluate(payload, state_dir=state_dir, skip_flag_path=tmp_path / "no-skip", cap=3, run_checks_fn=failing, env={})
        check("a session with a dont-test lets the turn end without running checks", got is None and ran == [], (got, ran))
        check("the flag is kept", flag.is_file(), flag.is_file())

        payload = {"session_id": "s1", "transcript_path": transcript("not_said", [user("go ahead")])}
        got = guard.evaluate(payload, state_dir=state_dir, skip_flag_path=tmp_path / "no-skip", cap=3, run_checks_fn=failing, env={})
        check("without one the failing checks still block", got is not None and ran != [], got)
    return fails


def run() -> int:
    fails = (
        unit_checks()
        + subprocess_checks()
        + real_detection_checks()
        + dual_stack_checks()
        + scripts_repo_targeting_checks()
        + node_test_script_checks()
        + _guarded(node_opt_out_checks)()
        + _guarded(background_agent_checks)()
        + _guarded(question_status_checks)()
        + _guarded(launcher_resolution_checks)()
        + _guarded(git_bash_launcher_checks)()
        + _guarded(infra_failure_checks)()
        + _guarded(close_session_checks)()
        + _guarded(environment_failure_checks)()
        + _guarded(flutter_verdict_checks)()
        + _guarded(node_sweep_ownership_checks)()
        + _guarded(dont_test_checks)()
    )
    return _testlib.summarize(fails)


if __name__ == "__main__":
    sys.exit(run())
