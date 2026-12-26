"""Fails when a settings.json hook command routes through hooks/run.sh to a file that does not exist.

run.sh exits 0 for a missing script on purpose (one settings.json serves two OSes), so a typo'd
hook path would otherwise disable that guard with no signal at all. This check is the signal:
every `run.sh <path>` target must exist under the repo root.
"""

import argparse
import json
import re
import sys
from pathlib import Path

RUN_SH_TARGET = re.compile(r"hooks/run\.sh\"?\s+(\S+)")


def hook_commands(settings: dict):
    for entries in (settings.get("hooks") or {}).values():
        for entry in entries or []:
            for hook in entry.get("hooks") or []:
                command = hook.get("command")
                if isinstance(command, str):
                    yield command


def missing_targets(root: Path) -> list:
    settings = json.loads((root / "settings.json").read_text(encoding="utf-8"))
    missing = []
    for command in hook_commands(settings):
        match = RUN_SH_TARGET.search(command)
        if match and not (root / match.group(1)).is_file():
            missing.append(match.group(1))
    return sorted(set(missing))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    root = parser.parse_args().root
    missing = missing_targets(root)
    for target in missing:
        print(f"FAIL: settings.json routes a hook through run.sh to a missing file: {target}")
    if missing:
        return 1
    print("OK: every run.sh hook target in settings.json exists")
    return 0


if __name__ == "__main__":
    sys.exit(main())
