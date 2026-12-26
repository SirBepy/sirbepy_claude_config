"""Broker writes as the guards see them: the `mcp__cc_conductor__api_write` tool and the
`scripts/cc-api/cc_api.py|cc_api.mjs` command.

The outbound guards (`outbound-verify-guard.py`, `shortcut-create-guard.py`,
`linear-create-guard.py`, `linear-update-guard.py`, `shortcut-raw-write-guard.py`) match a
write on the command STRING (a URL plus a verb plus a body). The Conductor token broker
(docs/architecture/api-broker.md in the claude_usage_in_taskbar repo) sends the same write
without any URL in the call: `api_write` carries `service`, `method`, `path` (relative to the
service host) and `body`, and `cc_api` carries `SERVICE PATH [-X METHOD] [-d JSON|@file]`. This
module turns either into one `BrokerCall`, so each guard asks the same question of a broker
write that it asks of a curl, and no check is skipped by choosing the broker.

`api_read` is never a `BrokerCall`. `from_command` returns every `cc_api` call, GETs included
(the verb is not known until parsed), so a guard filters with `is_write`.

Imported through the guards' own loud try/except, like `_hooklib`: a broken file here blocks the
guards that import it (fail closed), never disarms them.
"""

from __future__ import annotations

import json
import os
import re
import shlex
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import unquote

from _hooklib import basename, command_word, split_command_segments, tokenize_command, without_display_segments

BROKER_WRITE_TOOL = "mcp__cc_conductor__api_write"
CC_API_SCRIPTS = {"cc_api.py", "cc_api.mjs"}
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

_MAX_NESTING = 3
_MSYS_DRIVE_RE = re.compile(r"^/([A-Za-z])/")
_SUBSTITUTION_RE = re.compile(r"\$\(|`")
# What precedes a string that a shell then runs: `bash -c`, `-ec`, `/c`, eval, iex, -ArgumentList.
_SHELL_STRING_PREV_RE = re.compile(r"-[a-z]*c|-command|-encodedcommand|-argumentlist|/c|/k|eval|iex|invoke-expression")
_PIPE_TO_SHELL_RE = re.compile(r"\|\s*&?\s*(?:\S*[\/])?(?:bash|sh|zsh|pwsh|powershell|iex|invoke-expression)(?:\.exe)?\b", re.IGNORECASE)
# PowerShell parks a string in a variable (`Write-Output "..." | Set-Variable c`) and a later `iex $c` / `& $c` runs it.
_PIPE_TO_VAR_RE = re.compile(r"\|\s*(?:set-variable|new-variable|sv|nv)\b", re.IGNORECASE)
_EXEC_VAR_RE = re.compile(
    r"\b(?:iex|invoke-expression|invoke-command|start-process|scriptblock)\b|(?<!&)&\s*[\$(]|(?:^|[;\n(])\s*\.\s+[\$(]", re.IGNORECASE)
# A PowerShell here-string body; _hooklib.split_command_segments drops it as data, so a body that is run is scanned here.
_HERESTRING_CAPTURE_RE = re.compile(r"@(['\"])\r?\n(.*?)\r?\n\1@", re.DOTALL)
_LONG_OPTIONS = ("--method", "--data", "--out-file", "--download")
_SERVICES = {"shortcut", "linear", "trello", "figma", "clockify", "hubstaff"}
# A quoted string that opens with the cc_api command is a call; consumers filter by method, so a bodyless one is a GET and ignored.
_PRINTF_ASSIGN_RE = re.compile(r"(?<![\w.-])printf(?=\s+-v\s)")
_PROSE_COMMANDS = {"echo", "printf", "write-host", "write-output", "write-error", "write-warning", "write-verbose"}
_INTERPRETERS = {"python", "python3", "py", "node", "bash", "sh", "pwsh", "powershell"}
_ENV_ASSIGN_RE = re.compile(r"^\$?\w+=")
_PLAIN_ENV_ASSIGN_RE = re.compile(r"^\$?\w+=[\w./:~-]*$")
# Commands whose quoted arguments are search patterns, never something they run.
_SEARCH_COMMANDS = {"rg", "grep", "egrep", "fgrep", "select-string", "findstr"}
# A word that may stand before the cc_api script when something runs it: an interpreter or wrapper basename.
_RUNNER_RE = re.compile(r"(?:python[\d.]*|py|node|bun|deno|uv|run|env|sudo|nohup|time|exec|command)(?:\.exe)?")
_INTERPRETER_RE = re.compile(r"(?:python[\d.]*|py|node|bun|deno)(?:\.exe)?")
# A script file handed to an interpreter: whatever follows it is that script's arguments.
_SCRIPT_FILE_RE = re.compile(r"\.(?:py|m?js|cjs|ts|sh|ps1)$", re.IGNORECASE)
# Shortcut story creation: a POST to the collection itself or to its bulk form.
_SHORTCUT_CREATE_PATHS = {"/api/v3/stories", "/api/v3/stories/bulk"}
_SHORTCUT_STORY_ID_RE = re.compile(r"^/api/v3/stories/(\d+)(?:/|$)")


class BrokerCall(NamedTuple):
    service: str
    method: str
    path: str
    body: Any  # parsed JSON when the body is JSON, else the raw text, else None
    body_unreadable: bool = False  # `-d @file` whose file cannot be read


def _make(service, method, path, body, body_unreadable=False) -> BrokerCall:
    service = str(service or "").strip().lower()
    path = str(path or "")
    if not path and service == "linear":
        path = "/graphql"
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except ValueError:
            pass
    method = str(method or "").strip().upper()
    if not method:
        # The broker sends a bodyless call as GET and Linear as POST; a body with no verb is
        # judged as the write it most likely is, never waved through as a read.
        method = "POST" if (service == "linear" or body is not None) else "GET"
    return BrokerCall(service, method, path, body, body_unreadable)


def from_tool(tool_name: str, tool_input) -> BrokerCall | None:
    """The call an `api_write` tool use makes, or None for any other tool (`api_read` included)."""
    if tool_name != BROKER_WRITE_TOOL or not isinstance(tool_input, dict):
        return None
    return _make(tool_input.get("service"), tool_input.get("method") or "POST", tool_input.get("path"), tool_input.get("body"))


def body_text(call: BrokerCall) -> str:
    """The body as one string, for the guards that match a mutation name or a state id in it."""
    if call.body is None:
        return ""
    return call.body if isinstance(call.body, str) else json.dumps(call.body)


def is_write(call: BrokerCall) -> bool:
    return call.method in WRITE_METHODS


def shortcut_path(call: BrokerCall) -> str:
    """The Shortcut path canonicalised (no query, repeated slashes, `.`/`..`, trailing slash; lowercased); "" for another service."""
    if call.service != "shortcut":
        return ""
    parts: list = []
    for seg in unquote(call.path.split("?")[0].split("#")[0]).lower().split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            if parts:
                parts.pop()
            continue
        parts.append(seg)
    # Repeated slashes, `.`/`..` segments, a missing leading slash and %2e-style escapes all
    # collapse to the one spelling the create paths and the story-id match look for.
    return "/" + "/".join(parts) if parts else ""


def is_shortcut_creation(call: BrokerCall) -> bool:
    return is_write(call) and call.method == "POST" and shortcut_path(call) in _SHORTCUT_CREATE_PATHS


def shortcut_story_id(call: BrokerCall) -> int | None:
    """The story a Shortcut write targets (`/api/v3/stories/<id>[/...]`), or None."""
    if not is_write(call):
        return None
    m = _SHORTCUT_STORY_ID_RE.match(shortcut_path(call))
    return int(m.group(1)) if m else None


def _split(text: str, posix: bool) -> list:
    if posix:
        try:
            return shlex.split(text, posix=True)
        except ValueError:
            pass
    return tokenize_command(text)


def _read_body_file(path: str, cwd: str | None) -> str | None:
    if os.name == "nt":
        m = _MSYS_DRIVE_RE.match(path)
        if m:
            path = f"{m.group(1).upper()}:/{path[m.end():]}"
    p = Path(os.path.expanduser(path))
    if not p.is_absolute() and cwd:
        p = Path(cwd) / p
    try:
        return p.read_text(encoding="utf-8-sig")
    except (OSError, ValueError):  # ValueError: not UTF-8 (a UTF-16 file from PowerShell 5.1 `>`)
        return None


def _long_option(name: str) -> str | None:
    """argparse (cc_api.py) accepts any unambiguous prefix of a long option; cc_api.mjs does not.
    Both readings are taken, so an abbreviation cannot hide `--method`/`--data` from the hook."""
    hits = [o for o in _LONG_OPTIONS if o.startswith(name)]
    return hits[0] if len(hits) == 1 else None


def _parse_args(args: list, cwd: str | None) -> BrokerCall | None:
    """`cc_api SERVICE PATH [-X METHOD] [-d JSON|@file] [-o OUT_FILE] [--download]`."""
    positionals: list = []
    method = data = None
    i = 0
    while i < len(args):
        a = args[i]
        value = None
        flag = None
        if a.startswith("--") and len(a) > 2:
            name, eq, rest = a.partition("=")
            flag = _long_option(name)
            if eq:
                value = rest
        elif a.startswith("-") and len(a) >= 2 and a[1] in "Xdo":
            flag = {"X": "--method", "d": "--data", "o": "--out-file"}[a[1]]
            value = a[2:] or None  # `-XPOST`, `-d@file`
            if value and value.startswith("="):
                value = value[1:] or None  # argparse reads `-X=POST` as POST
        if flag is None and a.startswith("-") and a != "-":
            # A flag this hook does not know. Before the service it may take a value
            # (`--timeout 30 shortcut ...`): swallow the next word unless it is a service, so the
            # value never becomes the service. After the service the path is never swallowed.
            nxt = args[i + 1] if i + 1 < len(args) else None
            takes_value = "=" not in a and not positionals and nxt is not None and nxt.lower() not in _SERVICES and not nxt.startswith("-")
            i += 2 if takes_value else 1
            continue
        if flag is None:
            positionals.append(a)
            i += 1
            continue
        if flag == "--download":
            i += 1
            continue
        if value is None:
            value = args[i + 1] if i + 1 < len(args) else None
            i += 1
        i += 1
        if flag == "--method":
            method = value
        elif flag == "--data":
            data = value
    if len(positionals) < 2:
        return None
    body, unreadable = data, False
    if isinstance(data, str) and data.startswith("@"):
        body = _read_body_file(data[1:], cwd)
        unreadable = body is None
    if isinstance(body, str) and not unreadable:
        # `$(python cc_api.py ...)` leaves its closing paren glued to the last argument.
        stripped = body.rstrip(")`;")
        if stripped != body:
            try:
                json.loads(stripped)
                body = stripped
            except ValueError:
                pass
    return _make(positionals[0], method, positionals[1], body, unreadable)


def _only_runners_before(words: list, end: int) -> bool:
    """True when every word before `words[end]` is a runner, an env assignment, an option, or an option's value."""
    for k in range(end):
        w = words[k]
        if w.startswith("-") or _PLAIN_ENV_ASSIGN_RE.match(w) or (k and words[k - 1].startswith("-")):
            continue
        if not _RUNNER_RE.fullmatch(basename(command_word(w))):
            return False
    return True


def _opens_with_cc_api(text: str, posix: bool, quoted_assign: bool = False) -> bool:
    """True when a statement inside `text` runs the cc_api script: it comes first, or only runners
    (interpreter, wrapper, option, env assignment) stand before it. Words before it that are anything
    else (`please run cc_api.py ...`) make the string prose."""
    text = text.strip()
    # Two readings of a leading `K=`: the value of an assignment whose string follows (`CMD="python cc_api.py ..."`,
    # so `K=` is dropped), or a real env prefix (`FOO=1 python cc_api.py`, so the whole `K=V` word is dropped).
    # The second only counts for a plain value: `MSG=Joe, run cc_api.py` is prose. When the source wrote
    # `K="..."` (`quoted_assign`) the string is the value, never an env prefix: `MSG="please run cc_api.py ..."`.
    readings = ((_ENV_ASSIGN_RE.sub("", text, count=1), _ENV_ASSIGN_RE),)
    if not quoted_assign:
        readings += ((text, _PLAIN_ENV_ASSIGN_RE),)
    for reading, drop in readings:
        for segment in split_command_segments(reading):
            words = _split(segment, posix)
            while words and drop.match(words[0]):
                words = words[1:]
            for j, w in enumerate(words):
                if basename(command_word(w)) in CC_API_SCRIPTS:
                    # `python3.12 cc_api.py`, `env python cc_api.py`, `python -X utf8 cc_api.py`: any wrapper or interpreter spelling.
                    if _only_runners_before(words, j):
                        return True
                    break
    return False


def _scan(text: str, posix: bool, cwd, substitutions_only: bool, depth: int, calls: list) -> None:
    if depth > _MAX_NESTING:
        return
    shell_fed = bool(_PIPE_TO_SHELL_RE.search(text) or (_PIPE_TO_VAR_RE.search(text) and _EXEC_VAR_RE.search(text)))
    for segment in split_command_segments(text):
        tokens = _split(segment, posix)
        for i, tok in enumerate(tokens):
            if not substitutions_only and basename(command_word(tok)) in CC_API_SCRIPTS:
                # Also a quoted script path holding a space (`python "C:/My Tools/cc_api.py" ...`).
                call = _parse_args(tokens[i + 1:], cwd)
                if call is not None and call not in calls:
                    calls.append(call)
            elif re.search(r"\s", tok) and "cc_api" in tok.lower():
                # A string a shell runs (`bash -c "..."`, `eval`, a pipe into a shell), a `$(...)` span,
                # or a string that opens with the cc_api command (here-string, `CMD="..."; eval $CMD`,
                # `printf -v CMD ...`, `ssh host '...'`) is a call: the same words as the VALUE of an option
                # (`--body`, `-m`) or an argument of echo/printf/Write-Host are prose.
                prev = tokens[i - 1].lower() if i else ""
                first = basename(command_word(tokens[0])).lower() if tokens else ""
                is_prose_cmd = (
                    (first in _PROSE_COMMANDS and not (first == "printf" and tokens[1:2] == ["-v"]))
                    or first.removesuffix(".exe") in _SEARCH_COMMANDS
                    or (first == "git" and len(tokens) > 1 and tokens[1].lower() == "grep")
                    # `python notify.py "please run cc_api.py ..."`: an argument of a script, not a command.
                    or (_INTERPRETER_RE.fullmatch(first) and any(_SCRIPT_FILE_RE.search(t) for t in tokens[1:i]))
                )
                # `--body="..."` glues the prose to its option, so a token that starts with `-` is an option value too.
                key = re.match(r"\$?(\w+)=", tok)
                quoted_assign = bool(key and re.search(r"(?:^|[\s;&|(])\$?" + re.escape(key.group(1)) + r"=[\"']", segment))
                opens_command = (not is_prose_cmd and not prev.startswith("-") and not tok.startswith("-")
                                 and _opens_with_cc_api(tok, posix, quoted_assign))
                runs = shell_fed or _SHELL_STRING_PREV_RE.fullmatch(prev) or _SUBSTITUTION_RE.search(tok) or opens_command
                if runs and (not substitutions_only or _SUBSTITUTION_RE.search(tok)):
                    _scan(tok, posix, cwd, False, depth + 1, calls)


def from_command(command: str, posix: bool = True, cwd: str | None = None) -> list:
    """Every `cc_api` call a shell command makes, in order. A statement that only prints text
    (`echo "cc_api.py ..."`) is not a call, except for a `$(...)` inside it, which still runs."""
    if "cc_api" not in (command or "").lower():
        return []
    # The shell deletes a backslash (backtick in PowerShell) before a newline.
    joined = re.sub(r"\\\r?\n" if posix else r"`\r?\n", "", command)
    # `printf -v VAR fmt str` assigns instead of printing, so it must not be dropped as a display statement.
    # The rewrite keeps the length and only feeds the display-segment decision; the text parsed for
    # calls and bodies is always the original.
    rewritten = _PRINTF_ASSIGN_RE.sub("printx", joined)
    stripped = without_display_segments(rewritten)
    if len(stripped) == len(joined):
        visible = "".join(c if s == r else " " for c, s, r in zip(joined, stripped, rewritten))
    else:
        visible = stripped
    calls: list = []
    _scan(visible, posix, cwd, False, 0, calls)
    _scan(joined, posix, cwd, True, 0, calls)
    # A here-string body is data until something runs it (`@'...'@ | iex`, `$s = @'...'@; iex $s`);
    # when an executor is present anywhere, every body is read as a command line.
    if _EXEC_VAR_RE.search(joined) or _PIPE_TO_SHELL_RE.search(joined):
        for m in _HERESTRING_CAPTURE_RE.finditer(joined):
            _scan(m.group(2), posix, cwd, False, 1, calls)
    return calls


def calls_of(tool_name: str, tool_input, cwd: str | None = None) -> list:
    """Every broker call a tool use makes: the `api_write` tool, or any `cc_api` call inside a shell
    command (GETs included; callers filter with `is_write`)."""
    if tool_name == BROKER_WRITE_TOOL:
        call = from_tool(tool_name, tool_input)
        return [call] if call else []
    if tool_name in ("Bash", "PowerShell") and isinstance(tool_input, dict):
        return from_command(tool_input.get("command", "") or "", tool_name == "Bash", cwd)
    return []
