"""Self-test that CLAUDE.md, refs/ and skills/ text keep three settled rules.

Run directly: python3 ci/test_instruction_rules.py   (exit 0 = all pass)
Rules pinned here are ones where a stale copy elsewhere silently contradicts the app:
copy-paste text goes in fenced code (pc-1362), repo names use underscores (pc-1379),
and /preview documents the ccPreview.state page API (pc-1351).
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
failures = []


def check(cond, label):
    print(("PASS " if cond else "FAIL ") + label)
    if not cond:
        failures.append(label)


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


claude = read("CLAUDE.md")
copy_line = next(l for l in claude.splitlines() if l.startswith("- Copy-paste for Joe"))
check("fenced code block" in copy_line, "CLAUDE.md copy-paste bullet names the fenced code block")
check("BLOCKQUOTE" not in copy_line, "CLAUDE.md copy-paste bullet no longer sends copyable text to a blockquote")
check("quotes a person" in copy_line, "CLAUDE.md copy-paste bullet reserves blockquotes for quoting a person")

fmt = read("refs/copy-paste-format.md")
core = fmt.split("## The core rule", 1)[1].split("\n## ", 1)[0]
check(core.lstrip().startswith("Anything Joe is meant to copy goes in a **fenced code block**"),
      "copy-paste-format core rule starts with fenced code")
check("only for quoting a person" in core, "copy-paste-format core rule limits blockquotes to quoting a person")
check(not re.search(r"^> (flutter|firebase|gcloud)", fmt, re.M), "copy-paste-format examples are not blockquoted commands")

check(re.search(r"repo.*underscores", claude) is not None, "CLAUDE.md records the repo-name underscore rule")

skill = read("skills/preview/SKILL.md")
check("ccPreview.state.save" in skill and "ccPreview.state.onRestore" in skill,
      "preview skill documents ccPreview.state save and onRestore")
check("window.ccPreview &&" in skill, "preview skill shows the undefined-guard")

if failures:
    print(f"FAIL: {len(failures)} check(s) failed")
    sys.exit(1)
print("all passed")
