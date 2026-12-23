"""Self-test for durations.py on a throwaway projects/ dir, never the real transcripts.

Run: python skills/time-estimate/test_durations.py   (exit 0 = all pass)
"""

import contextlib
import io
import json
import os
import sys
import time
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import durations  # noqa: E402


def write_session(root, slug, name, job, offsets_min):
    """One enqueue event carrying the brief, then assistant events at the given minute offsets."""
    base = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
    lines = [{"type": "queue-operation", "operation": "enqueue", "content": job,
              "timestamp": base.isoformat().replace("+00:00", "Z")}]
    for off in offsets_min:
        lines.append({"type": "assistant", "timestamp": (base + timedelta(minutes=off)).isoformat().replace("+00:00", "Z")})
    d = root / slug
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.jsonl").write_text("\n".join(json.dumps(x) for x in lines), encoding="utf-8")


def run(argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = durations.main(argv)
    return code, buf.getvalue()


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # 8 min of work, then a 3 hour gap, then 2 more minutes: active must drop the gap.
        write_session(root, "proj-worktrees-sub-aaaa-tree", "a", "Job: fix the skill todo", [1, 2, 4, 8, 188, 190])
        write_session(root, "proj", "b", "Job: write a recipe", [1, 2, 3, 4, 5])
        write_session(root, "proj", "stub", "Job: stub", [1])  # below MIN_EVENTS

        code, out = run(["--root", str(root)])
        assert code == 0 and "n=2" in out, out

        code, out = run(["--root", str(root), "--match", "skill,todo"])
        assert code == 0 and "n=1" in out, out
        assert "active n=1 p25=10m" in out, out  # 8m + 2m, the 180m gap is dropped
        assert "wall   n=1 p25=190m" in out, out

        code, out = run(["--root", str(root), "--subs"])
        assert code == 0 and "n=1" in out, out

        # --limit keeps only the newest transcripts, so a busy machine never parses thousands of files.
        newest = root / "proj" / "b.jsonl"
        os.utime(newest, (time.time() + 100, time.time() + 100))
        code, out = run(["--root", str(root), "--limit", "1"])
        assert code == 0 and "n=1" in out, out

        (root / "proj" / "weird.jsonl").write_text("123\n[]\n", encoding="utf-8")  # valid JSON, not objects
        code, out = run(["--root", str(root), "--limit", "0"])
        assert code == 0 and "n=2" in out, out

        code, out = run(["--root", str(root), "--match", "nonexistent"])
        assert code == 1 and "no matching" in out, out

    print("ok")


if __name__ == "__main__":
    main()
