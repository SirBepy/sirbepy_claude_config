"""Shared scaffold for hooks/test_*.py suites: the by-path module loader and
the case-runner/summary mechanics every suite reimplemented independently.

Same-directory import works with no PYTHONPATH or package install because
every suite runs as `python hooks/test_x.py`: Python prepends the script's
own directory (hooks/) to sys.path[0], so a bare `import _testlib` resolves.
"""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path


def load_module(name: str, path: Path):
    """Load a hook by file path via spec_from_file_location + exec_module,
    since hook filenames contain hyphens and are not importable by name.
    """
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_cases(cases, check) -> list:
    """Run each case through check(case) -> ok:bool, which prints its own
    PASS/FAIL line. Label is case[-1] by convention across every suite.
    Returns the failing labels without printing a summary, so callers can
    combine several case lists before the final footer.
    """
    return [case[-1] for case in cases if not check(case)]


def report(ok: bool, label: str) -> bool:
    """Print a bare "PASS: label" / "FAIL: label" line and return ok, for
    ad hoc checks outside a cases list (e.g. stateful setup sequences).
    """
    print(f"{'PASS' if ok else 'FAIL'}: {label}")
    return ok


def summarize(fails: list, *, style: str = "list") -> int:
    """Print the ALL PASS / failure footer and return the matching exit
    code. style="count" prints an N FAILURE(S) footer instead of the label
    list, matching test_shortcut_create_guard's pre-existing format.
    """
    if style == "count":
        print(f"\n{'ALL PASS' if not fails else f'{len(fails)} FAILURE(S)'}")
    else:
        print("\nALL PASS" if not fails else f"\nFAILURES: {fails}")
    return 0 if not fails else 1


# --- helpers shared by the transcript-driven and runner-faking suites ---

_transcript_counter = [0]


def tool_use_line(name: str, tool_input: dict) -> str:
    """One assistant transcript line holding a single tool_use block."""
    return json.dumps({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "t1", "name": name, "input": tool_input}]}})


def make_transcript(tmp, lines) -> str:
    """Write `lines` as a fresh session JSONL under `tmp`; returns its path."""
    _transcript_counter[0] += 1
    path = Path(tmp) / f"session{_transcript_counter[0]}.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)


def run_hook(guard_path, payload_text: str) -> subprocess.CompletedProcess:
    """Run a guard as the harness does: a fresh interpreter, payload on stdin."""
    return subprocess.run([sys.executable, str(guard_path)], input=payload_text, capture_output=True, text=True)


def py_http(body: str, imports: str = "urllib.request as u") -> str:
    """An inline python HTTP script as Bash would see it."""
    return f'python -I -c "import {imports}; {body}"'


class FakeProc:
    """Stand-in for subprocess.CompletedProcess in runner-injected suites."""

    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = ""):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


class RecordingRunner:
    """A runner(argv, **kwargs) that records every argv in `.calls` and
    answers with `result` (a FakeProc), so a suite asserts the exact
    command lines a unit would launch without launching them.
    """

    def __init__(self, result=None):
        self.calls: list = []
        self.result = result if result is not None else FakeProc(stdout="ok")

    def __call__(self, argv, **kwargs):
        self.calls.append(argv)
        return self.result
