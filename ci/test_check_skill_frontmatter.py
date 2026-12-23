"""Self-test for ci/check_skill_frontmatter.py's skill-folder scoping (todo 1396).

Run directly: python ci/test_check_skill_frontmatter.py
Exits 0 on all-pass, 1 on any failure. Works on throwaway trees, so it never depends on git state.
"""

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "ci" / "check_skill_frontmatter.py"

failures = []


def check(cond, label):
    print(("PASS " if cond else "FAIL ") + label)
    if not cond:
        failures.append(label)


GOOD = "---\nname: good\ndescription: A fine skill\n---\n\nBody\n"
# An unquoted ": " in the description is the exact failure the check exists to catch.
BAD = "---\nname: bad\ndescription: Does a thing: badly\n---\n\nBody\n"


def write(tmp: Path, rel: str, text: str) -> None:
    path = tmp / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def run(tmp: Path):
    proc = subprocess.run([sys.executable, str(SCRIPT), "--root", str(tmp)],
                          capture_output=True, text=True)
    return proc.returncode, proc.stdout + proc.stderr


# A broken SKILL.md under skills/.trash (deleted skills, untracked) is not checked.
with tempfile.TemporaryDirectory() as d:
    tmp = Path(d)
    write(tmp, "skills/good/SKILL.md", GOOD)
    write(tmp, "skills/.trash/old/SKILL.md", BAD)
    code, out = run(tmp)
    check(code == 0, "a bad SKILL.md under skills/.trash does not fail the check: " + out.strip())

# A broken SKILL.md in a real skill folder is still reported.
with tempfile.TemporaryDirectory() as d:
    tmp = Path(d)
    write(tmp, "skills/good/SKILL.md", GOOD)
    write(tmp, "skills/bad/SKILL.md", BAD)
    write(tmp, "skills/.trash/old/SKILL.md", BAD)
    code, out = run(tmp)
    check(code == 1 and "skills/bad/SKILL.md" in out, "a bad SKILL.md in a real skill folder still fails")
    check(".trash" not in out, "the report never mentions skills/.trash")

# Only a .trash folder: nothing to check counts as the existing "no skills found" failure.
with tempfile.TemporaryDirectory() as d:
    tmp = Path(d)
    write(tmp, "skills/.trash/old/SKILL.md", GOOD)
    code, out = run(tmp)
    check(code == 1 and "no skills" in out, "a tree holding only skills/.trash has no skills to check")

if failures:
    print(f"FAIL: {len(failures)} test(s) failed")
    sys.exit(1)
print("OK: all tests passed")
