"""Smoke test: the template spec builds, and the layout rules hold in the rendered HTML.

Skips where node, Playwright or Pillow are missing (CI has no browser).
"""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BUILD = HERE / "build-deck.mjs"


def run(*cmd):
    return subprocess.run([str(c) for c in cmd], capture_output=True, encoding="utf-8", errors="replace")


def main():
    try:
        from PIL import Image
    except ImportError:
        print("SKIP: Pillow missing")
        return
    if not shutil.which("node"):
        print("SKIP: node missing")
        return
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for name, size in [("icon", (256, 256)), ("desktop", (1600, 900)), ("phone-1", (390, 844)),
                           ("phone-2", (390, 844)), ("phone-3", (390, 844))]:
            Image.new("RGB", size, (40, 60, 120)).save(tmp / f"{name}.png")
        made = run(sys.executable, HERE / "templates" / "make_specs.py", tmp, tmp / "out")
        assert made.returncode == 0, made.stderr
        spec_path = tmp / "out" / "acme.json"
        built = run("node", BUILD, spec_path)
        if "playwright not found" in built.stderr or "Executable doesn't exist" in built.stderr:
            print("SKIP: Playwright or Chromium missing")
            return
        assert built.returncode == 0, built.stderr
        deck = tmp / "out" / "acme"
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        assert len(list(deck.glob("*.png"))) == len(spec["slides"])

        title = (deck / "_html" / "01.html").read_text(encoding="utf-8")
        assert '<div class="name-row"><img class="icon"' in title, "icon must sit beside the name"
        assert '<div class="chips' not in title, "title slides carry no chips"
        assert 'class="duo"' in title, "desktop and phone together"
        assert '<div class="brand">' not in title
        assert '<div class="brand">' in (deck / "_html" / "02.html").read_text(encoding="utf-8")

        # A name that cannot fit beside the media must fail the build.
        long = dict(spec["slides"][0], title="Supercalifragilisticexpialidocious")
        spec_path.write_text(json.dumps(dict(spec, slides=[long])), encoding="utf-8")
        clipped = run("node", BUILD, spec_path)
        assert clipped.returncode != 0 and "does not fit" in clipped.stderr, clipped.stderr

        # A stack slide that does not fit must fail the build instead of spilling off the slide.
        stack = next(x for x in spec["slides"] if x["type"] == "stack")
        stack["groups"][0]["items"] *= 8
        spec["slides"] = [stack]
        spec_path.write_text(json.dumps(spec), encoding="utf-8")
        over = run("node", BUILD, spec_path)
        assert over.returncode != 0 and "does not fit" in over.stderr, over.stderr
    print("OK: build-deck smoke test")


if __name__ == "__main__":
    main()
