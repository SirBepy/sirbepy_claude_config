"""Shared helper for the (unwired, todo 427) testing-floor Stop-hook pair:
`testing-floor-flag.py` (PostToolUse, sets a session-scoped "source file was
edited" flag) and `testing-floor-guard.py` (Stop, blocks turn-end while the
project's fast checks fail).

Everything here is pure or dependency-injected on purpose - see this todo's
dispatch instructions: "Your tests must be deterministic and must not depend
on this repo's real state." Every path the real hooks touch (state dir, skip
flag, retry cap, and the check-runner itself) has an env-var override or a
function parameter a test can point at a scratch location, the same
injection-point technique `skills/commit/commit-pathspec.sh` uses for its own
session-marker dir.

NOT wired into settings.json by this dispatch. See the todo for why: a Stop
hook that misfires blocks every live session's turn from ending, with no
in-session way to flip it off.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

_HOOKS_DIR = Path(__file__).resolve().parent
if str(_HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(_HOOKS_DIR))

from _hooklib import is_agent_call  # noqa: E402,F401  (re-exported for testing-floor-guard/flag)

# --- env-var injection points (test-only overrides; real hooks use the defaults) ---
STATE_DIR_ENV = "TESTING_FLOOR_STATE_DIR"
SKIP_FLAG_ENV = "TESTING_FLOOR_SKIP_FLAG"
CAP_ENV = "TESTING_FLOOR_CAP"
# Test-only fault/result injection so a suite never has to install real npm/
# cargo/flutter toolchains or depend on this repo's own ci/run_all.py result:
# "pass", "fail", or "raise" (to exercise the fail-open path). Unset in real use.
FAKE_CHECK_ENV = "TESTING_FLOOR_FAKE_CHECK"

# The real, documented escape hatch (see testing-floor-guard.py's module
# docstring): a dev sets this env var, or drops the skip-flag file, to make
# the Stop hook exit 0 unconditionally. Neither requires touching
# settings.json or the session having seen a magic phrase - the hook checks
# for both, every time, regardless of what the conversation said.
ESCAPE_ENV_VAR = "CLAUDE_TESTING_FLOOR_SKIP"

# Conservative on purpose: docs and a reference implementation
# (`refs/harvest-2026-08-20-oss-claude-repos.md`'s brain-bootstrap citation)
# disagree on the harness's real consecutive-Stop-block ceiling (8 vs 25), and
# this dispatch is banned from wiring the hook to measure it live. 3 sits
# comfortably under either candidate number, so this hook's own cap always
# binds first regardless of which is true - Joe re-checks the real ceiling
# empirically when he wires this and watches the first few turns (see the
# dispatch report).
DEFAULT_CAP = 3

# "Fast checks" per CLAUDE.md's testing floor; a hang past this is treated as
# a failed check (bounded by DEFAULT_CAP below), not a hook bug. Never runs
# e2e/Playwright here - that suite class is explicitly out of scope (todo).
DEFAULT_TIMEOUT_SECONDS = 300

# Every command of one run_checks call shares this budget. settings.json gives
# the Stop hook 660 s; when the harness kills the hook at that limit, nothing
# reports a result and (before the job object below) the children lived on.
# 120 s of headroom covers interpreter start, the node sweep and slow kills.
DEFAULT_BUDGET_SECONDS = 540

# A session flag older than this belongs to a chat nobody is ending turns in
# any more; 583 such files had piled up by 2026-12-26.
STALE_STATE_MAX_AGE_SECONDS = 3 * 24 * 3600

# Which edited file types make a stack's check worth running. A .ts edit
# once ran a Tauri repo's whole `cargo test --lib` (20 to 50 min, always
# timed out) because every detected stack ran whatever was edited.
STACK_SUFFIXES = {
    "rust": {".rs"},
    "node": {".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".css", ".scss", ".less", ".vue", ".svelte"},
    "flutter": {".dart"},
    "roblox": {".lua", ".luau"},
    "scripts repo": {".py"},
}
# "node syntax" is the node stack's fallback row, so it shares node's file
# types and node's override entry.
STACK_FAMILY = {"node syntax": "node"}

# Repo-local override: `<repo root>/.claude/testing-floor.json`, a JSON object
# mapping a stack name to a list of argv lists that replace that stack's
# built-in command. A file rather than a package.json key so a repo with no
# package.json (Rust, Flutter) can carry one too. Only stacks whose built-in
# row is one plain command can be overridden; the scripts-repo and node-syntax
# rows already build targeted commands themselves.
OVERRIDE_RELPATH = Path(".claude") / "testing-floor.json"
OVERRIDABLE_STACKS = ("rust", "node", "flutter")
# A whole-argument placeholder expands into several arguments. A command whose
# placeholder expands to nothing is skipped, never run untargeted: an empty
# `vitest related` or `cargo test --` filter list means the whole suite.
FILES_PLACEHOLDER = "{files}"  # this stack's edited files that still exist, repo-relative
RUST_FILTERS_PLACEHOLDER = "{rust_filters}"  # module paths of edited lib .rs files

EDIT_TOOL_SUFFIXES = {"Edit", "Write", "MultiEdit", "NotebookEdit"}

# Config/doc-shaped suffixes stay excluded even if a future stack's source
# extension were to collide - defense in depth alongside the inclusion list
# below, and the explicit place a reviewer expects to find "why not .toml".
EXCLUDED_SUFFIXES = {
    ".md", ".mdx", ".json", ".yaml", ".yml", ".lock", ".toml",
    ".txt", ".ini", ".cfg", ".env",
}

# Deliberately an allowlist, not a denylist: an unrecognised extension stays
# OFF (activation gate biases toward silence - "most turns edit prose and
# must not trigger anything", the todo's own framing). Broader on purpose than
# skills/commit/commit-pathspec.sh's is_source_file(), which decides what must ship
# with a test file; a .css or .sql edit is still worth a fast-check run.
SOURCE_SUFFIXES = {
    ".py", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx",
    ".rs", ".dart", ".lua", ".luau", ".go", ".rb",
    ".java", ".kt", ".kts", ".swift",
    ".c", ".cc", ".cpp", ".h", ".hpp", ".cs", ".php",
    ".sh", ".ps1", ".css", ".scss", ".less", ".vue", ".svelte", ".sql",
}

# This repo's own prose/backlog directories, plus generic build/vendor noise.
# Path-segment match (case-insensitive), not a substring match, so a real
# source dir that happens to contain "test" as a substring is unaffected.
EXCLUDED_DIR_SEGMENTS = {
    "todos", "skills", "refs", "done", ".claims",
    "node_modules", "__pycache__", ".git",
    ".session-markers", ".testing-floor-pending", ".for_bepy",
    "dist", "build", ".venv", "venv",
}


def resolve_state_dir() -> Path:
    override = os.environ.get(STATE_DIR_ENV)
    if override:
        return Path(override)
    return _HOOKS_DIR / ".testing-floor-pending"


def resolve_skip_flag_path() -> Path:
    override = os.environ.get(SKIP_FLAG_ENV)
    if override:
        return Path(override)
    return _HOOKS_DIR / ".testing-floor-skip"


def resolve_cap() -> int:
    override = os.environ.get(CAP_ENV)
    if override:
        try:
            return int(override)
        except ValueError:
            pass
    return DEFAULT_CAP


def is_source_file(path: str) -> bool:
    """True only for an extension this hook actively recognises as "source
    for a known fast-check stack", outside an excluded (prose/backlog/vendor)
    directory. Everything else - unknown extensions included - is False, so
    the activation gate never over-fires on a stack this hook doesn't know
    how to verify.
    """
    normalized = (path or "").replace("\\", "/")
    if not normalized:
        return False
    segments = {seg.lower() for seg in normalized.split("/") if seg}
    if segments & EXCLUDED_DIR_SEGMENTS:
        return False
    suffix = Path(normalized).suffix.lower()
    if suffix in EXCLUDED_SUFFIXES:
        return False
    return suffix in SOURCE_SUFFIXES


_LAUNCHED_AGENT_RE = re.compile(r"Async agent launched.*?agentId: (a[0-9a-f]+)", re.DOTALL)
_RESUMED_AGENT_RE = re.compile(r'resumedAgentId[\\"]*:\s*[\\"]*(a[0-9a-f]+)')
_NOTIFIED_TASK_RE = re.compile(r"<task-id>([A-Za-z0-9_-]+)</task-id>")
_AGENT_TOOLS = ("Agent", "Task")
_RESUME_TOOLS = ("SendMessage",)


def running_background_agents(transcript_path: str) -> set:
    """Agent ids of this session's background builders still running: the
    last event per agent wins, where a launch or a SendMessage resume
    means running and a task-notification naming it means stopped.
    Subagents write under the parent's session id, so a turn that ends
    mid-fan-out would otherwise run the floor over builders' half-written
    files (cueline 2026-10-08: a rust check timed out against a builder's
    concurrent cargo build). Only results of the session's own Agent and
    SendMessage calls count, so a Bash output quoting an agent id does not.
    An unreadable transcript means none running, so the gate keeps working.
    """
    tool_names, running = {}, {}
    try:
        with open(transcript_path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if "agentId" not in line and "AgentId" not in line \
                        and "<task-notification>" not in line and '"tool_use"' not in line:
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                kind = entry.get("type")
                content = (entry.get("message") or {}).get("content")
                blocks = content if isinstance(content, list) else []
                if kind == "assistant":
                    for block in blocks:
                        if isinstance(block, dict) and block.get("type") == "tool_use":
                            tool_names[block.get("id")] = block.get("name")
                    continue
                results = [b for b in blocks if isinstance(b, dict) and b.get("type") == "tool_result"]
                for block in results:
                    name = tool_names.get(block.get("tool_use_id"))
                    text = json.dumps(block.get("content"))
                    if name in _AGENT_TOOLS:
                        for agent_id in _LAUNCHED_AGENT_RE.findall(text):
                            running[agent_id] = True
                    elif name in _RESUME_TOOLS:
                        for agent_id in _RESUMED_AGENT_RE.findall(text):
                            running[agent_id] = True
                # The harness records a task-notification as queue-operation
                # and attachment entries, never inside a tool result.
                if not results and "<task-notification>" in line:
                    for task_id in _NOTIFIED_TASK_RE.findall(line):
                        if task_id in running:
                            running[task_id] = False
    except (OSError, TypeError):
        return set()
    return {agent_id for agent_id, alive in running.items() if alive}


# cmd.exe's own "unrecognized command" text (the pnpm-managed-tools .cmd
# shim case) plus bash's equivalent ("bash: pnpm: command not found") so a
# check launched either way that can't actually run is still read as "not
# verified", never a failure.
_UNLAUNCHABLE_MARKERS = (
    "is not recognized as an internal or external command",
    "command not found",
)
_UNLAUNCHABLE_MARKER = _UNLAUNCHABLE_MARKERS[0]  # back-compat name some callers may still import

# Output signatures of a check that died from the machine, not from the edit:
# a full disk (Windows os error 112, POSIX ENOSPC wording) or a build script
# crashing with STATUS_ACCESS_VIOLATION. Looping a session on these cost it
# minutes per attempt on a full disk (seen 2026-11-04). Matched only on a
# non-zero exit, lower-cased.
_ENVIRONMENT_FAILURE_MARKERS = (
    "os error 112",
    "not enough space on the disk",
    "no space left on device",
    "0xc0000005",
    "status_access_violation",
)

# A line that says a test or compile step itself failed. A marker above only
# reads as "the machine died" when none of these appears: a failing test that
# prints or asserts on "no space left on device" is a real failure. Anchored
# to line starts / counts so cargo's "error: failed to write" on a genuinely
# full disk does not match.
_TEST_FAILURE_LINE_RE = re.compile(
    r"^\s*(?:FAIL\b|FAILED\b|--- FAIL\b|not ok\b|error\[E\d+\]|[\u2717\u00d7\u2715]|"
    r"(?:AssertionError|AssertError)\b|.*\.\.\. FAILED\b|.*\b[1-9]\d* (?:tests? )?failed\b)",
    re.MULTILINE,
)

BASH_EXE_ENV = "TESTING_FLOOR_BASH_EXE"  # test-only override, same pattern as the other *_ENV points


def resolve_launcher(argv: list, which=shutil.which) -> list:
    """npm, pnpm and yarn are .cmd shims on Windows, which subprocess cannot
    launch by bare name without a shell, so the check never ran at all."""
    resolved = which(argv[0]) if argv else None
    return [resolved, *argv[1:]] if resolved else list(argv)


def resolve_git_bash(which=shutil.which) -> str | None:
    """Git for Windows' bash.exe, never a bare `bash` resolved from PATH -
    this machine also has WSL's bash on PATH, which would run the check
    against the wrong filesystem/toolchain entirely (todo 1139). Derived
    from git.exe's own location rather than a fixed install path, since
    Git for Windows always ships `bash.exe` as a fixed sibling of git.exe's
    own root (`<GitRoot>/bin/bash.exe`) regardless of whether git.exe
    itself resolves to `<GitRoot>/cmd/git.exe` (the common PATH entry) or
    `<GitRoot>/bin/git.exe`. The two standard install locations are a
    last-resort fallback for when `git` itself isn't on PATH.
    """
    override = os.environ.get(BASH_EXE_ENV)
    if override:
        return override if Path(override).is_file() else None

    candidates = []
    git_exe = which("git")
    if git_exe:
        git_bin_dir = Path(git_exe).resolve().parent
        candidates.append(git_bin_dir / "bash.exe")
        candidates.append(git_bin_dir.parent / "bin" / "bash.exe")
    candidates.append(Path(r"C:\Program Files\Git\bin\bash.exe"))
    candidates.append(Path(r"C:\Program Files (x86)\Git\bin\bash.exe"))

    for candidate in candidates:
        try:
            if candidate.is_file():
                return str(candidate)
        except OSError:
            continue
    return None


def bash_launch_argv(argv: list, bash_exe: str) -> list:
    """`bash -lc "<cmd>"` - the same shell Claude's own Bash tool uses, and
    the reason it already runs pnpm's managed-tools shim fine (todo 1139's
    Notes: Git bash executes the shim's extensionless target script
    directly; cmd.exe cannot). A login shell (`-l`) so PATH is built the
    same way an interactive Git-bash session's would be, not whatever
    subprocess's own minimal env happens to pass through."""
    return [bash_exe, "-lc", shlex.join(str(a) for a in argv)]


def npm_cmd(root: Path) -> str:
    if (root / "pnpm-lock.yaml").is_file():
        return "pnpm"
    if (root / "yarn.lock").is_file():
        return "yarn"
    return "npm"


def detect_stack(root: Path):
    """Marker-file stack detection mirroring `skills/test/SKILL.md`'s table
    (same rows, same markers) so this hook's notion of "the project's fast
    checks" doesn't drift from what `/test` would run by hand. Returns a
    LIST of every `(label, argv)` row `root` matches, per that SKILL.md's
    Step 1: "A repo can match more than one row (a Tauri app matches Rust
    *and* Node); run every row it matches." An empty list means "nothing
    recognised" ("nothing to verify", not "verification failed"), so
    callers must not block on it.

    The "node" row's `argv` is a placeholder label only - `run_stack_check`
    never actually dispatches it blindly. The row is added only when
    `package.json` parses and `scripts.test` is a real, non-placeholder
    command (todo 427 defect 2): a package with no test script would make
    `npm test` exit 1 with "Missing script: test", blocking a turn for a
    project that genuinely has no tests. npm's own default placeholder
    (`echo "Error: no test specified" && exit 1`) counts as no test script.

    The "scripts repo" row's `argv` (the full `ci/run_all.py` suite) is
    likewise never run as-is by `run_stack_check` - see
    `build_scripts_repo_commands` for why (todo 427 defect 1).
    """
    matches = []

    if (root / "ci" / "run_all.py").is_file():
        matches.append(("scripts repo", [sys.executable, "ci/run_all.py"]))

    pubspec = root / "pubspec.yaml"
    if pubspec.is_file():
        try:
            text = pubspec.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        if "flutter:" in text:
            matches.append(("flutter", ["fvm", "flutter", "test"]))

    # Root Cargo.toml takes precedence over a src-tauri/ one so a Tauri repo
    # (which has both) is counted as a single "rust" match, not two.
    cargo_root = root / "Cargo.toml"
    cargo_tauri = root / "src-tauri" / "Cargo.toml"
    if cargo_root.is_file():
        matches.append(("rust", ["cargo", "test", "--lib", "--manifest-path", str(cargo_root)]))
    elif cargo_tauri.is_file():
        matches.append(("rust", ["cargo", "test", "--lib", "--manifest-path", str(cargo_tauri)]))

    # Roblox/Luau: /test hands this to /jest-lua, a natural-language skill a
    # hook cannot invoke. Detected (so it's never silently mistaken for "no
    # stack") but never executed here - see run_stack_check's "roblox" arm.
    # Same single-match precedence reasoning as rust above.
    if (root / "test.project.json").is_file() or (root / "testing" / "wally.toml").is_file():
        matches.append(("roblox", []))
    else:
        try:
            if any(root.glob("*.rbxlx")):
                matches.append(("roblox", []))
        except OSError:
            pass

    package_json = root / "package.json"
    if package_json.is_file():
        try:
            pkg = json.loads(package_json.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError):
            pkg = {}
        test_script = str((pkg.get("scripts") or {}).get("test") or "").strip()
        # npm's own default placeholder ("Error: no test specified") means the
        # project genuinely has no test script; running it is a guaranteed
        # false failure, not a missed check.
        is_placeholder = "no test specified" in test_script.lower()
        if test_script and not is_placeholder:
            if _node_package_opted_out(root, pkg):
                # The package's own `test` needs a live server (a bot e2e
                # suite), so it is not a per-turn fast check. Edited JS files
                # still get a syntax check instead of going unverified.
                matches.append(("node syntax", []))
            else:
                matches.append(("node", [npm_cmd(root), "test"]))

    return matches


# Package.json key that opts a package out of the `npm test` fast check.
NODE_OPT_OUT_KEY = "testing-floor"
NODE_OPT_OUT_VALUE = "skip"
# Directory name that marks a server-backed e2e package without a marker.
NODE_E2E_DIR_NAME = "e2e"
NODE_SYNTAX_SUFFIXES = (".js", ".mjs", ".cjs")


def _node_package_opted_out(root: Path, pkg: dict) -> bool:
    marker = pkg.get(NODE_OPT_OUT_KEY)
    if isinstance(marker, str) and marker.strip().lower() == NODE_OPT_OUT_VALUE:
        return True
    return root.name.lower() == NODE_E2E_DIR_NAME


def build_node_syntax_commands(root: Path, paths):
    """One `node --check <file>` per edited .js/.mjs/.cjs path that still
    exists (a deleted file has nothing to parse), deduped, order preserved.
    Relative entries resolve against `root`. node_modules paths are skipped:
    they are not the dev's edits."""
    commands = []
    seen = set()
    for raw in paths or []:
        if not raw or not str(raw).lower().endswith(NODE_SYNTAX_SUFFIXES):
            continue
        p = Path(raw)
        if not p.is_absolute():
            p = root / p
        if "node_modules" in p.parts or not p.is_file():
            continue
        key = str(p)
        if key in seen:
            continue
        seen.add(key)
        commands.append(["node", "--check", key])
    return commands


def _command_timeout(timeout: int, deadline):
    """The timeout for the next command of a multi-command row: `timeout`,
    cut to what is left before `deadline` (a time.monotonic() value), or None
    when under a second is left. Without the cut, N self-tests at 300 s each
    ran past the hook's 660 s limit."""
    if deadline is None:
        return timeout
    remaining = deadline - time.monotonic()
    return int(min(timeout, remaining)) if remaining >= 1 else None


def run_node_syntax_check(root: Path, timeout: int, runner, paths, deadline=None):
    """`node --check` over this turn's edited JS files: the fallback for a
    package whose own `npm test` is opted out. ok only when every file
    parses; no edited JS files is a pass, not a failure."""
    commands = build_node_syntax_commands(root, paths)
    if not commands:
        return True, "node syntax: package opted out of npm test and no edited .js/.mjs/.cjs files; nothing to verify"

    ok_all = True
    summaries = []
    for argv in commands:
        target = argv[-1]
        timeout_now = _command_timeout(timeout, deadline)
        if timeout_now is None:
            summaries.append(f"node syntax ({target}): the hook's time budget is spent; not verified")
            continue
        try:
            proc = runner(argv, cwd=str(root), capture_output=True, text=True, timeout=timeout_now)
        except FileNotFoundError as e:
            summaries.append(f"node syntax ({target}): node not found ({e}); nothing to verify")
            continue
        except subprocess.TimeoutExpired:
            summaries.append(f"node syntax ({target}): timed out after {timeout_now}s; not verified")
            continue
        if proc.returncode == 0:
            summaries.append(f"node syntax ({target}) passed")
        else:
            ok_all = False
            output = "\n".join(s for s in (proc.stdout, proc.stderr) if s)
            summaries.append(f"node syntax ({target}) failed (exit {proc.returncode}): ...{output.strip()[-800:]}")
    return ok_all, " | ".join(summaries)


def _scripts_repo_self_test(py_path: Path):
    """Maps an edited `hooks/<name>.py` to its `hooks/test_<norm>.py`
    self-test, per todo 427 defect 1's matching rule: strip a leading
    underscore, turn `-` into `_`. Returns None when no such file exists
    (py_compile-only - e.g. `hooks/_hooklib.py` or
    `hooks/_destructive_guard_shared.py`, neither has a direct pair).
    An edited `hooks/test_*.py` runs itself instead of looking for a pair.
    """
    if py_path.parent.name.lower() != "hooks":
        return None
    name = py_path.stem
    if name.startswith("test_"):
        return py_path if py_path.is_file() else None
    norm = name.lstrip("_").replace("-", "_")
    candidate = py_path.parent / f"test_{norm}.py"
    return candidate if candidate.is_file() else None


def build_scripts_repo_commands(root: Path, paths):
    """Targeted replacement (todo 427 defect 1) for running the whole
    `ci/run_all.py` suite - that suite serially runs all `hooks/test_*.py`
    files and takes roughly 10 minutes, far past `DEFAULT_TIMEOUT_SECONDS`,
    so every turn that edits a hook `.py` here would time out and block.

    Builds, from this turn's own accumulated edited-paths list: one
    `python -m py_compile` call over every edited `.py` path, plus one
    self-test invocation per matched `hooks/test_<norm>.py` pair (deduped,
    order preserved). `paths` entries may be absolute or repo-relative
    (`testing-floor-flag.py` records them as given); relative ones are
    resolved against `root`. No `.py` paths (including an old state file
    with no "paths" key at all) -> an empty command list, which callers
    read as "nothing targeted to verify" - never a fall-back to the full
    suite.
    """
    py_paths = []
    test_cmds = []
    seen_tests = set()
    for raw in paths or []:
        if not raw or not str(raw).lower().endswith(".py"):
            continue
        p = Path(raw)
        if not p.is_absolute():
            p = root / p
        py_paths.append(str(p))
        self_test = _scripts_repo_self_test(p)
        if self_test is not None:
            key = str(self_test)
            if key not in seen_tests:
                seen_tests.add(key)
                test_cmds.append([sys.executable, str(self_test)])

    commands = []
    if py_paths:
        commands.append([sys.executable, "-m", "py_compile", *py_paths])
    commands.extend(test_cmds)
    return commands


def run_scripts_repo_check(root: Path, timeout: int, runner, paths, deadline=None):
    """Runs the targeted command list from `build_scripts_repo_commands`
    (py_compile + matched self-tests), never the full `ci/run_all.py`
    suite - see that function's docstring for why. `ok` is True only if
    every targeted command exits 0 (or is skipped as "nothing to verify");
    an empty command list (no edited `.py` paths this turn) is itself a
    pass, not a failure.
    """
    commands = build_scripts_repo_commands(root, paths)
    if not commands:
        return True, "scripts repo: no edited .py paths recorded this turn; nothing targeted to verify"

    ok_all = True
    summaries = []
    for argv in commands:
        rendered = " ".join(str(a) for a in argv)
        timeout_now = _command_timeout(timeout, deadline)
        if timeout_now is None:
            summaries.append(f"scripts repo ({rendered}): the hook's time budget is spent; not verified")
            continue
        try:
            proc = runner(argv, cwd=str(root), capture_output=True, text=True, timeout=timeout_now)
        except FileNotFoundError as e:
            summaries.append(f"scripts repo ({rendered}): check command not found ({e}); nothing to verify")
            continue
        except subprocess.TimeoutExpired:
            # Same stance as every other row: a timeout says nothing about the
            # edit, and blocking on it held turns for the hook's whole cap.
            summaries.append(f"scripts repo ({rendered}): timed out after {timeout_now}s, its process tree killed; not verified")
            continue
        output = "\n".join(s for s in (proc.stdout, proc.stderr) if s)
        ok = proc.returncode == 0
        ok_all = ok_all and ok
        tail = output.strip()[-800:]
        verdict = "passed" if ok else "failed"
        summaries.append(f"scripts repo ({rendered}) {verdict} (exit {proc.returncode}): ...{tail}")
    return ok_all, " | ".join(summaries)


_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
# flutter's progress counter shows failures as "+93 -3:" (optionally "~2" skips).
_FLUTTER_FAILED_COUNTER_RE = re.compile(r"(?m)^(?:\d+:)?\d\d:\d\d \+\d+(?: ~\d+)? -\d+")


def _flutter_verdict(returncode: int, output: str):
    """(ok, note) for `fvm flutter test`. fvm exits 0 on a genuinely failing
    run, so a non-zero exit fails but exit 0 is not proof of a pass: the
    output must carry no failure marker. A green run whose output lacks the
    exact "All tests passed!" line (seen 2026-10-13: a truncated or reworded
    summary) is "not verified" when it has no failure marker, the same
    fail-open stance as every other environment gap in this module. `note` is None when the caller should use
    its standard passed/failed summary."""
    text = _ANSI_RE.sub("", output)
    if returncode != 0:
        return False, None
    if "Some tests failed" in text or _FLUTTER_FAILED_COUNTER_RE.search(text):
        return False, None
    if "All tests passed!" in text:
        return True, None
    return True, "no pass or fail verdict line in the output (exit 0, no failure marker); not verified"


_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
_PROCESS_SET_QUOTA = 0x0100
_PROCESS_TERMINATE = 0x0001
_kernel32_cache = []


def _kernel32():
    if _kernel32_cache:
        return _kernel32_cache[0]
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    k32.SetInformationJobObject.restype = wintypes.BOOL
    k32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k32.AssignProcessToJobObject.restype = wintypes.BOOL
    k32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    k32.TerminateJobObject.restype = wintypes.BOOL
    k32.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
    k32.CloseHandle.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = (wintypes.HANDLE,)

    class BasicLimits(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class IoCounters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint64) for name in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
        )]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", BasicLimits),
            ("IoInfo", IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    _kernel32_cache.append((ctypes, k32, ExtendedLimits))
    return _kernel32_cache[0]


def _windows_kill_on_close_job(pid: int):
    """A job object holding `pid` and, from then on, everything it spawns.
    Kill-on-close means the whole tree dies when the handle closes, which
    also happens when the harness kills this hook at its own timeout: the
    case that left `pnpm test` (node 26512) running with no parent on
    2026-12-26. None when any step fails; the caller then falls back to
    taskkill /T, which cannot reach a grandchild whose parent already exited.
    """
    try:
        ctypes, k32, ExtendedLimits = _kernel32()
        job = k32.CreateJobObjectW(None, None)
        if not job:
            return None
        info = ExtendedLimits()
        info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        handle = None
        try:
            if not k32.SetInformationJobObject(
                job, _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, ctypes.byref(info), ctypes.sizeof(info)
            ):
                raise OSError("SetInformationJobObject failed")
            handle = k32.OpenProcess(_PROCESS_SET_QUOTA | _PROCESS_TERMINATE, False, pid)
            if not handle or not k32.AssignProcessToJobObject(job, handle):
                raise OSError("AssignProcessToJobObject failed")
        except Exception:
            k32.CloseHandle(job)
            return None
        finally:
            if handle:
                k32.CloseHandle(handle)
        return job
    except Exception:
        return None


def _kill_tree(proc, job) -> None:
    try:
        if job is not None:
            _kernel32()[1].TerminateJobObject(job, 1)
        elif os.name == "nt":
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                capture_output=True, text=True, timeout=30,
            )
        else:
            # start_new_session made the child its own group leader.
            os.killpg(proc.pid, signal.SIGKILL)
    except Exception:
        pass
    try:
        proc.kill()
    except Exception:
        pass


def _release_tree(proc, job) -> None:
    """Ends whatever the check left behind once it is over, on success too:
    a vitest worker or test exe that outlives its parent is an orphan."""
    try:
        if job is not None:
            _kernel32()[1].CloseHandle(job)
        elif os.name != "nt":
            os.killpg(proc.pid, signal.SIGKILL)
    except Exception:
        pass


def run_tree(argv, *, cwd=None, capture_output=False, text=False, timeout=None, **_ignored):
    """`subprocess.run` with the same call shape, except that a timeout kills
    the whole process tree. subprocess.run's own timeout kills only the direct
    child, and on Windows TerminateProcess is not a tree kill, so cargo died
    while rustc and the test exe kept running."""
    kwargs = {"cwd": cwd}
    if capture_output:
        kwargs.update(stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if text:
        kwargs.update(encoding="utf-8", errors="replace")
    if os.name != "nt":
        kwargs["start_new_session"] = True
    proc = subprocess.Popen(argv, **kwargs)
    job = _windows_kill_on_close_job(proc.pid) if os.name == "nt" else None
    try:
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_tree(proc, job)
            try:
                out, err = proc.communicate(timeout=15)
            except subprocess.TimeoutExpired:
                out, err = None, None
            raise subprocess.TimeoutExpired(argv, timeout, output=out, stderr=err)
    finally:
        _release_tree(proc, job)
    return subprocess.CompletedProcess(argv, proc.returncode, out, err)


def _relative_to_root(root: Path, raw) -> "tuple[Path, str]":
    """(absolute path, repo-relative posix text) for one recorded edit path,
    which the flag hook stores as the tool call gave it. The text is None for
    a path outside `root`: its segments say nothing about this repo's
    modules."""
    p = Path(raw)
    if not p.is_absolute():
        p = Path(root) / p
    try:
        rel = p.resolve().relative_to(Path(root).resolve()).as_posix()
    except (OSError, ValueError):
        rel = None
    return p, rel


_ALL_STACK_SUFFIXES = set().union(*STACK_SUFFIXES.values())


def stack_edited(family: str, paths) -> bool:
    """True when an edit has this stack's file type, or is a source type no
    stack claims (.sql, .sh, .ps1): such a file may be exercised by any
    stack's tests, so it keeps the old run-everything behavior rather than
    verifying nothing."""
    suffixes = STACK_SUFFIXES.get(family, set())
    for raw in paths or []:
        if not raw:
            continue
        suffix = Path(str(raw)).suffix.lower()
        if suffix in suffixes or (suffix not in _ALL_STACK_SUFFIXES and is_source_file(str(raw))):
            return True
    return False


def edited_files(family: str, root: Path, paths) -> list:
    """This stack's edited files that still exist, repo-relative, deduped. A
    deleted file is left out: `vitest related` errors on a missing path."""
    suffixes = STACK_SUFFIXES.get(family, set())
    out = []
    for raw in paths or []:
        if not raw or Path(str(raw)).suffix.lower() not in suffixes:
            continue
        p, rel = _relative_to_root(root, raw)
        if rel is None or "node_modules" in p.parts or not p.is_file() or rel in out:
            continue
        out.append(rel)
    return out


def rust_module_filters(root: Path, paths) -> list:
    """libtest name filters (`daemon::subchats::worktree`) for edited library
    .rs files: the path under the crate's `src/`, `mod.rs` folded into its
    directory. Test names carry the module path, so the filter selects the
    edited module's own tests. lib.rs, main.rs and src/bin/ name no module
    `cargo test --lib` can narrow to, so they add no filter."""
    filters = []
    for raw in paths or []:
        if not raw or not str(raw).lower().endswith(".rs"):
            continue
        _abs, rel = _relative_to_root(root, raw)
        parts = [seg for seg in (rel or "").split("/") if seg]
        if "src" not in parts:
            continue
        module = parts[parts.index("src") + 1:]
        if not module:
            continue
        module[-1] = module[-1][: -len(".rs")]
        if module[0] == "bin" or module in (["lib"], ["main"]):
            continue
        if module[-1] == "mod":
            module = module[:-1]
        name = "::".join(module)
        if name and name not in filters:
            filters.append(name)
    return filters


def load_override(root: Path) -> dict:
    """{stack: [argv, ...]} from the repo's override file. A missing,
    unreadable or malformed file, or a stack entry with any malformed
    command, falls back to the built-in row: a typo must not silence a
    check. An empty list is valid and means "run nothing for this stack"."""
    try:
        data = json.loads((Path(root) / OVERRIDE_RELPATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    out = {}
    for stack, commands in data.items():
        if stack not in OVERRIDABLE_STACKS or not isinstance(commands, list):
            continue
        valid = [
            list(cmd) for cmd in commands
            if isinstance(cmd, list) and cmd and all(isinstance(a, str) and a for a in cmd)
        ]
        if len(valid) == len(commands):
            out[stack] = valid
    return out


def expand_command(cmd: list, family: str, root: Path, paths):
    """The override command with its placeholders expanded, or None when a
    placeholder has nothing to expand to."""
    out = []
    for arg in cmd:
        if arg == FILES_PLACEHOLDER:
            items = edited_files(family, root, paths)
        elif arg == RUST_FILTERS_PLACEHOLDER:
            items = rust_module_filters(root, paths)
        else:
            out.append(arg)
            continue
        if not items:
            return None
        out.extend(items)
    return out


def plan_checks(root: Path, paths=None) -> list:
    """[(label, argv, skip_note)] to run for this turn. A stack runs only when
    a recorded edit has one of its file types; `paths=None` (no record at
    all, the older call shape) keeps every detected stack. A stack in the
    repo's override file runs the override's commands instead of its
    built-in row, even when its built-in detection found nothing. A row with
    a skip_note is reported, not run."""
    override = load_override(root)
    rows = []
    seen = set()
    candidates = detect_stack(root) + [(stack, None) for stack in override]
    for label, argv in candidates:
        family = STACK_FAMILY.get(label, label)
        if family in seen:
            continue
        seen.add(family)
        if paths is not None and not stack_edited(family, paths):
            continue
        if family not in override:
            rows.append((label, argv, None))
            continue
        for cmd in override[family]:
            expanded = expand_command(cmd, family, root, paths)
            if expanded is None:
                rows.append((family, None, f"{family} override ({' '.join(cmd)}): no edited file for its placeholder; nothing targeted to verify"))
            else:
                rows.append((family, expanded, None))
    return rows


def run_stack_check(label: str, argv: list, root: Path, timeout: int, runner, paths=None, resolve_bash=resolve_git_bash, deadline=None):
    """Runs one planned row's fast-check command (a built-in row or one
    override command). `runner` is `run_tree` in production; tests inject a
    fake to stay deterministic.

    Flutter special-case: `fvm flutter test` returns exit 0 on a genuinely
    failing run (confirmed 2026-08-13, see skills/test/SKILL.md and
    skills/flutter-bump/references/fvm-landmines.md bug 3) - the real verdict
    has to come from stdout, never the exit code, for that one stack.

    "scripts repo" is its own special case too (todo 427 defect 1): `argv`
    is ignored and `run_scripts_repo_check` builds a targeted command list
    from `paths` instead, so this never runs the full `ci/run_all.py` suite.

    "node" launcher choice (todo 1139): the row's `argv[0]` is npm/pnpm/
    yarn, shipped on Windows as a `.cmd` shim that pnpm 12's own
    managed-tools install can break (see `resolve_git_bash`'s and
    `bash_launch_argv`'s docstrings). When a Git-bash executable resolves,
    the node row runs through it instead of the plain cmd.exe-launched
    `.cmd`, so the check actually executes rather than falling straight to
    "not verified". `resolve_bash` is a parameter (defaulting to the real
    `resolve_git_bash`) purely so a test can inject a fixed path or `None`
    without touching this machine's real Git install.
    """
    if label == "roblox":
        return True, "roblox/Luau stack detected; this hook does not run /jest-lua - verify manually"

    if label == "scripts repo":
        return run_scripts_repo_check(root, timeout, runner, paths, deadline=deadline)

    if label == "node syntax":
        return run_node_syntax_check(root, timeout, runner, paths, deadline=deadline)

    launch_argv = resolve_launcher(argv)
    if label == "node":
        bash_exe = resolve_bash()
        if bash_exe:
            launch_argv = bash_launch_argv(argv, bash_exe)

    try:
        proc = runner(launch_argv, cwd=str(root), capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError as e:
        # The checker tool itself isn't on PATH - an environment gap, not a
        # code failure. Blocking a turn for that would trap the session over
        # something the dev, not the edit, would have to fix.
        return True, f"{label}: check command not found ({e}); nothing to verify"
    except subprocess.TimeoutExpired:
        # A timeout says nothing about the edit (a concurrent build holding the
        # target dir is the usual cause), and blocking on it cost up to 3 x 300s.
        return True, f"{label}: check timed out after {timeout}s, its process tree killed; not verified"

    output = "\n".join(s for s in (proc.stdout, proc.stderr) if s)
    # bash's phrase only counts with bash's own exit 127: a suite whose test
    # shells out to a missing tool prints it too, but exits 1 as a real failure.
    unlaunchable = (proc.returncode != 0 and _UNLAUNCHABLE_MARKERS[0] in output) or (
        proc.returncode == 127 and _UNLAUNCHABLE_MARKERS[1] in output
    )
    if unlaunchable:
        # Either cmd.exe couldn't run a .cmd shim, or (bash launch) the
        # resolved shell itself reported the package manager missing -
        # neither says anything about the edit under test.
        return True, f"{label}: check command could not launch ({output.strip()[:200]}); not verified"
    if proc.returncode != 0:
        lowered = output.lower()
        hit = next((m for m in _ENVIRONMENT_FAILURE_MARKERS if m in lowered), None)
        if hit and not _TEST_FAILURE_LINE_RE.search(output):
            return True, f"{label}: check died from the environment ({hit}); not verified (could not verify, report that)"
    if label == "flutter":
        ok, note = _flutter_verdict(proc.returncode, output)
        if note:
            return ok, f"{label}: {note}"
    else:
        ok = proc.returncode == 0
    tail = output.strip()[-800:]
    verdict = "passed" if ok else "failed"
    return ok, f"{label} check {verdict} (exit {proc.returncode}): ...{tail}"


def list_node_runner_processes() -> "dict[int, str] | None":
    """{pid: command line} of every node.exe on the machine whose command line
    mentions vitest, turbo or tinypool; None when the listing itself failed
    (callers must treat None as "cannot prove anything", never as "empty").
    """
    try:
        proc = subprocess.run(
            [
                "powershell", "-NoProfile", "-Command",
                "$r = @(Get-CimInstance Win32_Process -Filter \"Name='node.exe'\" | "
                "Where-Object { $_.CommandLine -match 'vitest|turbo|tinypool' } | "
                "ForEach-Object { [pscustomobject]@{ pid = [int]$_.ProcessId; cmd = [string]$_.CommandLine } }); "
                "ConvertTo-Json -InputObject $r -Compress",
            ],
            capture_output=True, text=True, timeout=15,
        )
        if proc.returncode != 0:
            return None
        text = proc.stdout.strip()
        rows = json.loads(text) if text else []
        if isinstance(rows, dict):
            rows = [rows]
        return {int(r["pid"]): str(r.get("cmd") or "") for r in rows}
    except Exception:
        return None


def _norm_path(text: str) -> str:
    return text.lower().replace("/", "\\")


def sweep_node_orphans(before=None, root=None, lister=None, killer=None) -> None:
    """Best-effort orphan sweep after a Node-based check run (process-hygiene
    doctrine's Layer 3). Deliberately does not append concurrency flags to
    the detected `npm test` (etc.) invocation itself - the underlying script
    is framework-unknown from here (vitest, jest, something custom), and a
    blindly-injected flag can break an invocation that a real Node runner
    would have accepted as-is. This sweep is the safety net instead. Must
    never raise: a failure here is not a check failure.

    Ownership: a matching process is killed only when it did not exist in
    `before` (the pid snapshot taken ahead of the check) AND its command line
    names `root`. The machine also runs other sessions' vitest and turbo, and
    a backgrounded run of this session; a name-only match killed those
    mid-suite with exit -1. A missing snapshot or root means ownership cannot
    be proven, so nothing is killed. `lister` and `killer` are test seams.
    """
    try:
        if before is None or root is None:
            return
        after = (lister or list_node_runner_processes)()
        if after is None:
            return
        # A relative root ("." or "") is resolved before use: its own text would
        # be a substring of nearly every command line and kill a peer's vitest.
        # A filesystem root names no repo at all, so nothing can be proven.
        resolved = Path(root).resolve()
        if resolved == resolved.parent:
            return
        root_forms = {_norm_path(str(resolved))}
        if Path(root).is_absolute():
            root_forms.add(_norm_path(str(root)))
        for pid, cmd in after.items():
            if pid in before:
                continue
            norm_cmd = _norm_path(cmd)
            if not any(form in norm_cmd for form in root_forms):
                continue
            try:
                if killer is not None:
                    killer(pid)
                else:
                    subprocess.run(
                        ["powershell", "-NoProfile", "-Command",
                         f"Stop-Process -Id {int(pid)} -Force -ErrorAction SilentlyContinue"],
                        capture_output=True, text=True, timeout=15,
                    )
            except Exception:
                pass
    except Exception:
        pass


def run_checks(
    root: Path,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    runner=run_tree,
    paths=None,
    resolve_bash=resolve_git_bash,
    budget: int = DEFAULT_BUDGET_SECONDS,
):
    """(ok, summary) aggregated across every row `plan_checks` picks under
    `root` - a dual-stack repo (Tauri: Rust + Node) whose turn edited both
    file types must have both checked, per `skills/test/SKILL.md`'s "run
    every row it matches" rule (todo 427 Notes item 4). `ok` is True only if
    every row passed; `summary` joins each row's own summary (each names its
    label) so a failure is traceable to its stack. `runner` defaults to
    `run_tree`; tests inject a fake so a suite never needs a real npm/cargo/
    flutter toolchain installed.

    `paths` is this session's accumulated edited-source-paths list. It picks
    the stacks (only those whose file types were edited), fills override
    placeholders, and targets the "scripts repo" and "node syntax" rows.
    Omitting it (`None`) runs every detected stack, with nothing targeted
    for the path-driven rows.

    Each command's timeout is the smaller of `timeout` and what is left of
    `budget`, so the rows together finish before the harness's own hook
    timeout; a row with no budget left is reported as not verified.

    TESTING_FLOOR_FAKE_CHECK, if set, short-circuits everything below it
    (including stack detection) - the one deliberate exception to "no test
    reads the real repo": some cases (escape hatch, cap, activation gate)
    care only about the DECISION logic around a check result, not the
    detection/execution machinery, and stubbing here keeps those tests from
    also having to fabricate a fake project on disk.
    """
    fake = os.environ.get(FAKE_CHECK_ENV)
    if fake is not None:
        if fake == "raise":
            raise RuntimeError("TESTING_FLOOR_FAKE_CHECK=raise (test-only fault injection)")
        if fake == "pass":
            return True, "stubbed pass (TESTING_FLOOR_FAKE_CHECK)"
        return False, f"stubbed fail (TESTING_FLOOR_FAKE_CHECK={fake})"

    rows = plan_checks(root, paths)
    if not rows:
        return True, f"no fast-check stack under {root} matches the edited file types; nothing to verify"

    has_node = any(label == "node" and argv is not None for label, argv, _note in rows)
    # Snapshot before the check so the sweep can tell its own children from
    # runs that were already alive.
    node_before = list_node_runner_processes() if has_node else None
    deadline = time.monotonic() + budget
    results = []
    for label, argv, skip_note in rows:
        if skip_note:
            results.append((True, skip_note))
            continue
        remaining = deadline - time.monotonic()
        if remaining < 1:
            results.append((True, f"{label}: the hook's {budget}s budget was spent by earlier checks; not verified"))
            continue
        results.append(run_stack_check(
            label, argv, root, int(min(timeout, remaining)), runner, paths=paths, resolve_bash=resolve_bash,
            deadline=deadline,
        ))
    ok = all(stack_ok for stack_ok, _summary in results)
    summary = " | ".join(stack_summary for _ok, stack_summary in results)
    if has_node:
        sweep_node_orphans(before=node_before, root=root)
    return ok, summary


def read_state(flag_path: Path) -> dict:
    try:
        return json.loads(flag_path.read_text(encoding="utf-8") or "{}")
    except (OSError, ValueError):
        return {}


def write_state(flag_path: Path, state: dict) -> None:
    flag_path.parent.mkdir(parents=True, exist_ok=True)
    flag_path.write_text(json.dumps(state), encoding="utf-8")


def clear_state(flag_path: Path) -> None:
    try:
        flag_path.unlink()
    except OSError:
        pass


def prune_stale_state(state_dir: Path, max_age_seconds: float = STALE_STATE_MAX_AGE_SECONDS, keep=None, now=None) -> int:
    """Deletes session flags not touched for `max_age_seconds`, except the
    one named `keep` (the session ending its turn right now, whose old edit
    is still unverified). Returns how many went. Never raises."""
    now = time.time() if now is None else now
    removed = 0
    try:
        entries = list(Path(state_dir).iterdir())
    except OSError:
        return 0
    for entry in entries:
        if keep and entry.name == keep:
            continue
        try:
            if entry.is_file() and now - entry.stat().st_mtime > max_age_seconds:
                entry.unlink()
                removed += 1
        except OSError:
            continue
    return removed
