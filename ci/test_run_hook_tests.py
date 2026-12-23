"""Self-test for ci/run_hook_tests.py's per-suite timeout table (todo pc-1380).

Run directly: python ci/test_run_hook_tests.py
Exits 0 on all-pass, 1 on any failure. Drives run_one() against scratch suites,
never the real hooks/ tree, so a peer's slow suite cannot change the result.
"""

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ci"))

import run_hook_tests as rht  # noqa: E402

failures = []


def check(cond, label):
    print(("PASS " if cond else "FAIL ") + label)
    if not cond:
        failures.append(label)


check(rht.timeout_for("test_todo_duplicate_guard.py") > rht.TIMEOUT_SECONDS,
      "known-slow suite gets more than the default limit")
check(rht.timeout_for("test_some_other_suite.py") == rht.TIMEOUT_SECONDS,
      "an unlisted suite keeps the default limit")

with tempfile.TemporaryDirectory() as td:
    root = Path(td)
    (root / "hooks").mkdir()
    slow = root / "hooks" / "test_slow_suite.py"
    slow.write_text("import time\ntime.sleep(3)\n", encoding="utf-8")

    rht.SLOW_SUITE_TIMEOUT_SECONDS["test_slow_suite.py"] = 1
    ok, _, err = rht.run_one(root, slow)
    check(not ok and err == "TIMEOUT: exceeded 1s",
          "a suite over its own limit is reported as a TIMEOUT naming that limit")

    rht.SLOW_SUITE_TIMEOUT_SECONDS["test_slow_suite.py"] = 30
    ok, _, _ = rht.run_one(root, slow)
    check(ok, "the same suite passes when its table entry allows the time")

if failures:
    print(f"FAIL: {len(failures)} case(s) failed")
    sys.exit(1)
print("OK: all cases passed")
