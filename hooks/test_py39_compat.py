"""Self-test: every hooks/*.py, tools/*.py and ci/*.py stays importable on Python 3.9.

Joe's Mac only has the system Python 3.9. A hook that fails to import there blocks
every Bash call, so this guards the three things that break 3.9 without a syntax
error on the dev PC (3.12+):

1. 3.10+ syntax (match statements, parenthesized context managers, ...), via
   ast.parse(feature_version=(3, 9)).
2. `X | Y` inside an annotation that is evaluated at def time: needs
   `from __future__ import annotations` (PEP 563) to stay lazy.
3. `X | Y` as a runtime expression (isinstance second arg, type alias assignment).

When a real 3.9 interpreter is on the machine (python3.9, `py -3.9`, or uv's), the
library modules are also imported under it for real.

Run directly: python hooks/test_py39_compat.py
"""

import ast
import glob
import os
import shutil
import subprocess
import sys

import _testlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FUTURE_LINE = "from __future__ import annotations"
TYPE_NAMES = {"str", "int", "dict", "list", "tuple", "float", "bool", "bytes", "set", "frozenset"}


def _sources():
    for sub in ("hooks", "tools", "ci"):
        for path in sorted(glob.glob(os.path.join(ROOT, sub, "*.py"))):
            yield path


def _annotation_nodes(tree):
    """Every node inside a function annotation or an annotated assignment."""
    ids = set()
    for node in ast.walk(tree):
        anns = []
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            a = node.args
            for arg in a.args + a.kwonlyargs + a.posonlyargs + [a.vararg, a.kwarg]:
                if arg is not None and arg.annotation is not None:
                    anns.append(arg.annotation)
            if node.returns is not None:
                anns.append(node.returns)
        elif isinstance(node, ast.AnnAssign):
            anns.append(node.annotation)
        for ann in anns:
            for sub in ast.walk(ann):
                ids.add(id(sub))
    return ids


def _is_bitor(node):
    return isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr)


def _typeish(node):
    if isinstance(node, ast.Constant) and node.value is None:
        return True
    if isinstance(node, ast.Name) and node.id in TYPE_NAMES:
        return True
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
        return node.value.id in TYPE_NAMES | {"Optional", "List", "Dict"}
    return False


def check_file(path):
    """Return a list of 3.9 problems in one file."""
    problems = []
    with open(path, encoding="utf-8") as fh:
        src = fh.read()
    try:
        tree = ast.parse(src, feature_version=(3, 9))
    except SyntaxError as exc:
        return [f"3.10+ syntax line {exc.lineno}: {exc.msg}"]
    has_future = FUTURE_LINE in src
    in_ann = _annotation_nodes(tree)
    for node in ast.walk(tree):
        if not _is_bitor(node):
            continue
        if id(node) in in_ann:
            if not has_future:
                problems.append(f"line {node.lineno}: `X | Y` annotation without `{FUTURE_LINE}`")
        elif _typeish(node.left) or _typeish(node.right):
            problems.append(f"line {node.lineno}: runtime `X | Y` type union")
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id == "zip" and any(k.arg == "strict" for k in node.keywords):
                problems.append(f"line {node.lineno}: zip(strict=) is 3.10+")
    return problems


def find_py39():
    """Path of a real Python 3.9 interpreter, or None."""
    for name in ("python3.9", "python3.9.exe"):
        found = shutil.which(name)
        if found:
            return found
    uv = shutil.which("uv")
    if uv:
        try:
            out = subprocess.run(
                [uv, "python", "find", "3.9"], capture_output=True, text=True, timeout=30
            )
            path = out.stdout.strip()
            if out.returncode == 0 and path and os.path.exists(path):
                return path
        except (OSError, subprocess.SubprocessError):
            pass
    return None


CHILD = (
    "import importlib.util, os, sys\n"
    "f = sys.argv[1]\n"
    "sys.path.insert(0, os.path.dirname(f))\n"
    "name = 'm_' + os.path.basename(f)[:-3]\n"
    "spec = importlib.util.spec_from_file_location(name, f)\n"
    "m = importlib.util.module_from_spec(spec)\n"
    "sys.modules[name] = m\n"
    "spec.loader.exec_module(m)\n"
)

fails = []

for path in _sources():
    rel = os.path.relpath(path, ROOT).replace(os.sep, "/")
    label = f"{rel} parses and annotates cleanly under 3.9"
    problems = check_file(path)
    if not _testlib.report(not problems, label + (": " + "; ".join(problems) if problems else "")):
        fails.append(label)

py39 = find_py39()
if py39 is None:
    print("SKIP real-3.9 import: no python3.9 interpreter found (static checks above still ran)")
else:
    for path in sorted(glob.glob(os.path.join(ROOT, "hooks", "_*.py"))):
        rel = os.path.relpath(path, ROOT).replace(os.sep, "/")
        label = f"{rel} imports under a real Python 3.9"
        res = subprocess.run(
            [py39, "-c", CHILD, path],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
        )
        tail = res.stderr.strip().splitlines()[-1:] if res.returncode else []
        if not _testlib.report(res.returncode == 0, label + (f": {tail}" if tail else "")):
            fails.append(label)

sys.exit(_testlib.summarize(fails, style="count"))
