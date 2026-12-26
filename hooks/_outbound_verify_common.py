"""Shared types and token helpers for outbound-verify-guard.py and its kickoff detector (todo 1410 split).

`Outbound` is what every detector returns, `Unverifiable` is what one raises when the call's text
lives somewhere this hook cannot read, and the rest read body files and split a command into words.
Kept apart from outbound-verify-guard.py so `_outbound_verify_kickoff.py` can import them without
importing the guard (a hook script whose filename has a hyphen cannot be imported by name).
"""

from __future__ import annotations

import os
import re
import shlex
from pathlib import Path

from _hooklib import tokenize_command

SEPARATORS = {"|", "||", "&&", ";", "&"}


class Unverifiable(Exception):
    """The call's text lives somewhere this hook cannot read (stdin, a missing file)."""


class Outbound:
    def __init__(self, label: str, values: list, requires_prose: bool, found_any: bool, groups: list | None = None,
                 kickoff_bodies: list | None = None):
        self.label = label
        self.values = values
        self.requires_prose = requires_prose
        self.found_any = found_any
        # Each group is the texts of ONE posting (a story's title and body): all of them, of any
        # length, must sit inside the same cleared draft, not each in some draft.
        self.groups = groups or []
        # The --body-file texts of kickoff.py calls: once cleared, each gets an approval record.
        self.kickoff_bodies = kickoff_bodies or []


MSYS_DRIVE_RE = re.compile(r"^/([A-Za-z])/")


def read_file(path: str, cwd: str | None) -> str:
    if path in ("-", ""):
        raise Unverifiable("the text is piped from stdin")
    if os.name == "nt":
        m = MSYS_DRIVE_RE.match(path)
        if m:
            path = f"{m.group(1).upper()}:/{path[m.end():]}"
    p = Path(os.path.expanduser(path))
    if not p.is_absolute() and cwd:
        p = Path(cwd) / p
    try:
        return p.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError, ValueError):
        # A NUL in the path raises ValueError, a UTF-16 file from PowerShell 5.1 is not text this hook can read; an uncaught decode error
        # would fail the whole hook open and un-gate every statement chained with it.
        raise Unverifiable(f"cannot read the body file {path}")


def split_tokens(command: str, posix: bool) -> list:
    """posix for Bash, where backslash escapes. PowerShell escapes with a backtick, and a
    posix split would eat the backslashes out of every Windows body-file path."""
    if not posix:
        return tokenize_command(command)
    try:
        return shlex.split(command, posix=True)
    except ValueError:
        return tokenize_command(command)


def flag_values(args: list, names) -> list:
    out = []
    k = 0
    while k < len(args):
        arg = args[k]
        for name in names:
            if arg == name and k + 1 < len(args):
                out.append(args[k + 1])
                k += 1
                break
            if name.startswith("--") and arg.startswith(name + "="):
                out.append(arg[len(name) + 1:])
                break
        k += 1
    return out
