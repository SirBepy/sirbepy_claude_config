"""Self-test for ci/check_settings_hook_paths.py (todo mac-0001).

Run directly: python ci/test_check_settings_hook_paths.py
Exits 0 on all-pass, 1 on any failure. Works on throwaway trees.
"""

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ci"))

import check_settings_hook_paths as chk  # noqa: E402

failures = []


def check(cond, label):
    print(("PASS " if cond else "FAIL ") + label)
    if not cond:
        failures.append(label)


def tree(commands, existing):
    root = Path(tempfile.mkdtemp())
    settings = {"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": c} for c in commands]}]}}
    (root / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
    for rel in existing:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")
    return root


RUN = 'bash "$HOME/.claude/hooks/run.sh" '

check(chk.missing_targets(tree([RUN + "hooks/a.py"], ["hooks/a.py"])) == [], "an existing target passes")
check(chk.missing_targets(tree([RUN + "hooks/typo.py"], ["hooks/a.py"])) == ["hooks/typo.py"], "a typo'd target is reported")
check(chk.missing_targets(tree([RUN + "x.ps1 notify"], ["x.ps1"])) == [], "args after the target are ignored")
check(chk.missing_targets(tree(["python other.py"], [])) == [], "a command not using run.sh is out of scope")

check(chk.missing_targets(ROOT) == [], "this repo's own settings.json has no missing hook target")

sys.exit(1 if failures else 0)
