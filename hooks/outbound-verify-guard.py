"""PreToolUse hook: block outbound prose until 3 fresh subagents verified that exact text.

Covers ticket writes (Shortcut, Linear: create, text-rewriting update, comment) and GitHub
PR writes (create, title/body edit, comment, review with a body), plus `kickoff.py comment`,
`describe` and `create`, which post a --body-file (and `create` a --title) to Shortcut with a
token the script reads itself. The procedure that satisfies it lives in `refs/outbound-verify.md`.

No marker file on purpose: a marker is something Claude can write without dispatching
anyone. The proof is read from the session transcript (`transcript_path` in the payload)
instead, where Claude cannot author entries:

- a verifier is an Agent/Task dispatch (never `subagent_type: "fork"`, which inherits the
  session's context and so is not independent) whose prompt carries the text between
  `<<<OUTBOUND-DRAFT` and `OUTBOUND-DRAFT>>>` lines;
- its verdict is the last `OUTBOUND-VERDICT: PASS|FAIL` line of its returned report, found
  in the Agent tool_result or in the `<agent-message from="<agentId>">` hand-back the
  harness delivers for sync and async dispatches alike.

A draft is cleared at 3 PASS and zero FAIL. A single FAIL poisons that exact text for good,
so re-rolling verifiers until three agree cannot work; the text has to change.

Every prose field the call sends (title, body, description, comment text) of at least
MIN_PROSE_CHARS must sit inside one cleared draft, compared whitespace-normalized and
otherwise exact, so a typo fix after verification needs a new round. Shorter values (label
names, a "WIP" title) are skipped: the nested `name` keys in a ticket payload are labels,
and gating those would make every create fail on text nobody would ever verify.

A write through the Conductor token broker (the `api_write` tool, or a `cc_api.py|cc_api.mjs`
command) carries no URL: `detect_broker` judges its service, path and body the same way
`detect_rest` judges a curl, for Shortcut stories and Linear mutations. A read (`api_read`, a
GET) is never matched.

Known false positive, shared with the ground-check guards: matching is on the command
STRING, so a command that merely mentions an endpoint and a write verb is checked too.

Override: set CLAUDE_OUTBOUND_VERIFY_BYPASS=1 in the session environment if this hook
itself is broken; an inline prefix on the command never reaches it.

Module layout (todo 1088): this file stays outbound-call detection (`Outbound`, the
`detect_*` functions) and `main()`. The transcript-verdict tally (whether 3 independent
PASS verdicts cover a given text) lives in the sibling `_outbound_verify_transcript.py`,
imported below alongside `_hooklib`.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import sys
from pathlib import Path

_HOOKS_DIR = Path(__file__).resolve().parent
if str(_HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(_HOOKS_DIR))

try:
    import _hookboot  # retries a shared module another session is mid-way through writing
    from _hooklib import read_payload, deny, basename, strip_quotes, tokenize_command, without_display_segments, without_inert_heredoc_bodies
    from _outbound_verify_transcript import (
        DRAFT_RE,
        MIN_PROSE_CHARS,
        REQUIRED_PASSES,
        load_verdicts,
        normalize,
        uncovered,
    )
    from _outbound_window import window_denial
    from _python_http_write import SHORTCUT_HINT_RE, bulk_is_not_a_post, has_bare_stories_path, python_write_verbs, statement_span
    from _broker_calls import calls_of as broker_calls_of, body_text, shortcut_path
except Exception as e:
    sys.stderr.write(f"[outbound-verify-guard] FATAL: cannot import a sibling hook module ({e}); blocking to avoid silently disabling this guard.\n")
    sys.exit(2)

OVERRIDE_ENV = "CLAUDE_OUTBOUND_VERIFY_BYPASS"
PROSE_KEYS = ("name", "description", "text", "title", "body")

# Cheap gate so the ~every-shell-call matcher costs a regex, not a tokenize.
# The Shortcut token names are there for python scripts that build their URL from a base.
SHELL_PREFILTER_RE = re.compile(
    r"shortcut\.com|linear\.app|github\.com|\bgh(?:\.exe)?\b|SHORTCUT_API_TOKEN|kickoff\.env|Shortcut-Token|kickoff\.py|cc_api",
    re.IGNORECASE,
)
# zng-kickoff subcommands (skills/zng-kickoff/scripts/kickoff.py) that send prose, and the ones known to
# send none. A subcommand in neither set that is RUN (an interpreter or a statement-leading script path
# in front of it) is gated, so a new prose subcommand cannot pass ungated by being forgotten here;
# test_outbound_verify_guard.py fails until every add_parser name in kickoff.py is in one of the two.
# A literal word that is only an argument of some other command (`grep -n x kickoff.py skills`) is not run.
KICKOFF_PROSE_COMMANDS = {"comment", "describe", "create"}
KICKOFF_PROSE_FREE_COMMANDS = {
    "leftovers", "drafts", "feed", "handle", "answered", "todos", "todo-verdict", "tickets",
    "ticket-dismiss", "ticket-undismiss", "sentry-disposition", "eligible", "mine", "story", "move",
}
PLAIN_WORD_RE = re.compile(r"[A-Za-z][\w-]*")
INTERPRETERS_RE = re.compile(r"python[\d.]*w?|py|uv|pipx")
# Commands that only read or print their arguments, so a script path or a `-c` after them runs nothing
# (`rg -c`, `git grep -c` count matches). Anything else, a runner this list does not know included,
# is assumed to run what it is given.
NON_RUNNERS = {
    "grep", "egrep", "fgrep", "rg", "ag", "ack", "git", "cat", "bat", "head", "tail", "echo", "printf", "wc",
    "diff", "cmp", "cp", "mv", "rm", "stat", "file", "ls", "tee", "touch", "chmod", "ln", "test", "sort",
    "uniq", "cut", "tr", "ruff", "flake8", "pylint", "black", "mypy", "shellcheck",
}
# Not here although they look like readers: find (-exec), sed (e), awk (system), vim (-c '!cmd'), less, more.
LEADING_KEYWORDS = {"then", "do", "else", "elif", "if", "while", "until", "!", "{", "("}
VARIABLE_REF_RE = re.compile(r"[\"']?\$(?:\w+|\{\w+\})[\"']?")
ASSIGNMENT_RE = re.compile(r"\w+=")
SUBSTITUTION_RE = re.compile(r"\$\(|`")
# What precedes a string that a shell then runs: `bash -c`, `-ec`, `/c`, eval, iex, -ArgumentList.
SHELL_STRING_PREV_RE = re.compile(r"-[a-z]*c|-command|-encodedcommand|-argumentlist|/c|/k|eval|iex|invoke-expression")
SHORT_C_RE = re.compile(r"-[a-z]*c")
PIPE_TO_SHELL_RE = re.compile(r"\|\s*&?\s*(?:\S*[\\/])?(?:bash|sh|zsh|pwsh|powershell|iex|invoke-expression)(?:\.exe)?\b", re.IGNORECASE)

SHORTCUT_TOOL_RE = re.compile(r"^mcp__shortcut__stories-(create|update|create-comment|create-subtask|add-task|update-task)$")
LINEAR_TOOL_RE = re.compile(r"^mcp__.*linear.*__.*(create_issue|issue.?create|update_issue|issue.?update|create_comment|comment.?create|save_issue|save_comment).*$", re.IGNORECASE)
GITHUB_TOOL_RE = re.compile(r"^mcp__.*github.*__(?!get_|list_|search_)\w*(pull_request|comment|review)\w*$", re.IGNORECASE)
# Creating something or commenting always carries text; an update may only move state.
MCP_REQUIRES_PROSE_RE = re.compile(r"stories-create(-comment)?$|create_issue|issue.?create|comment|create_pull_request$", re.IGNORECASE)

# A path segment may be a literal id or an unexpanded shell variable (`$id`, `${id}`,
# `$($s.id)`): the hook reads the command string before the shell expands it, and a segment
# that stopped at `$` would leave `rest` empty, the shape of a bare `POST /stories` create.
SHORTCUT_URL_RE = re.compile(
    r"api\.app\.shortcut\.com/api/v3/stories"
    r"(?P<rest>(?:/(?:[\w.~%-]|\$\{[^}\s\"']*\}|\$\([^)\"']*\)|\$)+)*)",
    re.IGNORECASE,
)
LINEAR_URL_RE = re.compile(r"api\.linear\.app/graphql", re.IGNORECASE)
LINEAR_REQUIRES_RE = re.compile(r"\b(issueCreate|commentCreate)\b")
LINEAR_GATED_RE = re.compile(r"\b(issueCreate|commentCreate|issueUpdate|commentUpdate)\b")
GITHUB_URL_RE = re.compile(r"api\.github\.com/(?P<path>repos/[^\s\"'?]+)", re.IGNORECASE)
GITHUB_PATH_RE = re.compile(r"repos/[^/]+/[^/]+/(?:pulls\b|issues/(?:\d+/comments|comments/\d+)\b)")
GITHUB_PATH_REQUIRES_RE = re.compile(r"(?:/comments(?:/\d+/replies)?|/pulls)$")
GITHUB_GRAPHQL_RE = re.compile(
    r"\b(createPullRequest|updatePullRequest|addComment|addPullRequestReview|addPullRequestReviewComment|"
    r"addPullRequestReviewThread|addPullRequestReviewThreadReply|submitPullRequestReview|updateIssueComment|"
    r"updatePullRequestReviewComment)\b"
)

WRITE_VERB_RE = re.compile(
    r"(?:-X\s*[\"']?(POST|PUT|PATCH)\b|--request\s+[\"']?(POST|PUT|PATCH)\b|-Method\s+[\"']?(Post|Put|Patch)\b)",
    re.IGNORECASE,
)
DATA_FLAG_RE = re.compile(r"(?:^|\s)(?:-d\b|--data(?:-raw|-binary|-urlencode)?\b|--json\b)", re.IGNORECASE)
GET_FLAG_RE = re.compile(r"(?:^|\s)(?:-G\b|--get\b)", re.IGNORECASE)
# One argv token that is a curl data flag: `-d`, a short cluster like `-sd`, an attached value
# like `-d{...}` / `-d@file`, or a long form. The cluster is capped at 4 letters before the d
# so PowerShell's `-Method` / `-Header` never read as `-d`.
DATA_TOKEN_RE = re.compile(
    r"-[A-Za-z]{0,4}[dD](?![A-Za-z])|--(?:data(?:-raw|-binary|-urlencode|-ascii)?|json)(?:=|$)",
)
# Commands whose `-d` means something other than an HTTP body (delimiter, delete, date).
NON_HTTP_COMMANDS = {"cut", "tr", "sort", "uniq", "date", "head", "tail", "grep", "egrep", "fgrep", "du", "wc", "ls", "tee"}
# Words that precede the real command in a segment without being it.
COMMAND_PREFIX_WORDS = {"do", "then", "else", "elif", "if", "while", "until", "time", "!", "{", "command", "sudo", "nohup", "exec", "env"}
SHELL_PUNCT = set("();&|<>")

PROSE_KV_RE = re.compile(
    r"[\"']?\b(?:name|description|text|title|body)\b[\"']?\s*[:=]\s*"
    r"(?:@\"\r?\n(?P<here2>.*?)\r?\n\"@|@'\r?\n(?P<here1>.*?)\r?\n'@"
    r"|\"(?P<dq>(?:[^\"\\]|\\.)*)\"|'(?P<sq>(?:[^'\\]|\\.)*)')",
    re.DOTALL | re.IGNORECASE,
)

SEPARATORS = {"|", "||", "&&", ";", "&"}
GH_GLOBAL_VALUE_FLAGS = {"-R", "--repo", "--hostname"}
GH_PR_TEXT_FLAGS = ("--title", "-t", "--body", "-b")
GH_PR_FILE_FLAGS = ("--body-file", "-F")
GH_API_VALUE_FLAGS = {
    "-X", "--method", "-f", "--raw-field", "-F", "--field", "-H", "--header", "--input",
    "-q", "--jq", "-t", "--template", "--hostname", "-p", "--preview", "--cache",
}
CURL_DATA_FLAGS = ("-d", "--data", "--data-raw", "--data-binary", "--data-urlencode", "--json")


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


def collect_prose(obj, out: list) -> bool:
    """Append every string under a prose key, at any depth. Returns whether any prose key
    was present at all, so a create whose text is empty still counts as having one."""
    found = False
    if isinstance(obj, dict):
        for key, value in obj.items():
            if isinstance(key, str) and key.lower() in PROSE_KEYS and isinstance(value, str):
                out.append(value)
                found = True
            elif isinstance(value, (dict, list)):
                found = collect_prose(value, out) or found
            if isinstance(key, str) and key.lower() == "query" and isinstance(value, str):
                found = regex_prose(value, out) or found
    elif isinstance(obj, list):
        for item in obj:
            found = collect_prose(item, out) or found
    return found


def unescape_dq(value: str) -> str:
    try:
        return json.loads('"' + value + '"')
    except ValueError:
        return value


def regex_prose(text: str, out: list) -> bool:
    found = False
    for m in PROSE_KV_RE.finditer(text):
        if m.group("dq") is not None:
            out.append(unescape_dq(m.group("dq")))
        elif m.group("sq") is not None:
            out.append(m.group("sq").replace("\\'", "'"))
        else:
            out.append(m.group("here2") if m.group("here2") is not None else m.group("here1"))
        found = True
    return found


def prose_from_body(body: str, out: list) -> bool:
    try:
        parsed = json.loads(body)
    except ValueError:
        return regex_prose(body, out)
    return collect_prose(parsed, out)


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


def gh_calls(tokens: list):
    """Yield (subcommand, args) for each `gh <sub> ...`, args stopping at a separator."""
    for i, tok in enumerate(tokens):
        if basename(tok) not in ("gh", "gh.exe"):
            continue
        j = i + 1
        while j < len(tokens) and tokens[j].startswith("-"):
            j += 2 if tokens[j] in GH_GLOBAL_VALUE_FLAGS else 1
        if j >= len(tokens):
            continue
        args = []
        for t in tokens[j + 1:]:
            if t in SEPARATORS:
                break
            args.append(t)
        yield tokens[j], args


def detect_gh_pr(args: list, cwd: str | None) -> Outbound | None:
    action = next((a for a in args if not a.startswith("-")), None)
    if action not in ("create", "edit", "comment", "review"):
        return None
    values = flag_values(args, GH_PR_TEXT_FLAGS)
    values += [read_file(p, cwd) for p in flag_values(args, GH_PR_FILE_FLAGS)]
    found = bool(values)
    # An edit of labels/reviewers, or an approve with no body, says nothing.
    if action in ("edit", "review") and not found:
        return None
    return Outbound(f"gh pr {action}", values, action in ("create", "comment"), found)


def detect_gh_api(args: list, cwd: str | None) -> Outbound | None:
    endpoint, method, fields, inputs = None, None, [], []
    k = 0
    while k < len(args):
        arg = args[k]
        if arg in GH_API_VALUE_FLAGS and k + 1 < len(args):
            value = args[k + 1]
            if arg in ("-X", "--method"):
                method = value.upper()
            elif arg in ("-f", "--raw-field", "-F", "--field"):
                fields.append((arg, value))
            elif arg == "--input":
                inputs.append(value)
            k += 2
            continue
        if not arg.startswith("-") and endpoint is None:
            endpoint = arg.lstrip("/")
        k += 1
    if endpoint is None:
        return None
    if method is None:
        method = "POST" if fields or inputs else "GET"
    if method not in ("POST", "PATCH", "PUT"):
        return None

    values: list = []
    found = False
    for flag, field in fields:
        key, _, value = field.partition("=")
        if flag in ("-F", "--field") and value.startswith("@"):
            value = read_file(value[1:], cwd)
        if key.lower() in PROSE_KEYS:
            values.append(value)
            found = True
        elif key.lower() == "query":
            found = regex_prose(value, values) or found
    for path in inputs:
        found = prose_from_body(read_file(path, cwd), values) or found

    if endpoint == "graphql":
        if not GITHUB_GRAPHQL_RE.search(" ".join(v for _, v in fields) + " ".join(values)):
            return None
        return Outbound("gh api graphql", values, False, found)
    if not GITHUB_PATH_RE.search(endpoint):
        return None
    requires = method == "POST" and bool(GITHUB_PATH_REQUIRES_RE.search(endpoint.split("?")[0]))
    if not requires and not found:
        return None
    return Outbound(f"gh api {method} {endpoint}", values, requires, found)


def newlines_to_separators(command: str, posix: bool) -> str:
    """An unquoted line break ends a statement just like `;`, but shlex treats it as plain
    whitespace, so `ls\\ncurl -d ...` would read as one `ls` command and hide the curl's data
    flag. Quoted newlines (multi-line strings, PowerShell here-strings) are left alone, and an
    escaped one (`\\` in Bash, a backtick in PowerShell) is a line continuation, i.e. a space."""
    out: list = []
    quote = ""
    escape = "\\" if posix else "`"
    i, n = 0, len(command)
    while i < n:
        c = command[i]
        if quote:
            if c == quote:
                quote = ""
            elif c == escape and quote == '"' and i + 1 < n:
                out.append(c)
                i += 1
                c = command[i]
            out.append(c)
        elif c in "\"'":
            quote = c
            out.append(c)
        elif c == escape and i + 1 < n:
            if command[i + 1] in "\r\n":
                i += 2 if command.startswith("\r\n", i + 1) else 1
                out.append(" ")
            else:
                out.append(c + command[i + 1])
                i += 1
        elif c in "\r\n":
            if c == "\r" and command.startswith("\n", i + 1):
                i += 1
            out.append(" ; ")
        else:
            out.append(c)
        i += 1
    return "".join(out)


def shell_segments(command: str, posix: bool) -> list | None:
    """The command's tokens grouped per simple command, split on ; | & ( ) < > and unquoted
    line breaks even when they touch a word (`$s|python`, `done;`), which a plain shlex split
    leaves glued on. None when the quoting does not parse."""
    lex = shlex.shlex(newlines_to_separators(command, posix), posix=posix, punctuation_chars=True)
    lex.whitespace_split = True
    lex.commenters = ""
    try:
        tokens = list(lex)
    except ValueError:
        return None
    segments: list = [[]]
    for tok in tokens:
        if tok and all(c in SHELL_PUNCT for c in tok):
            segments.append([])
        else:
            segments[-1].append(strip_quotes(tok) if not posix else tok)
    return segments


def segment_has_data_flag(segment: list) -> bool:
    k = 0
    while k < len(segment) and (re.match(r"\w+=", segment[k]) or segment[k] in COMMAND_PREFIX_WORDS):
        k += 1
    if k >= len(segment) or basename(segment[k]) in NON_HTTP_COMMANDS:
        return False
    for tok in segment[k + 1:]:
        if DATA_TOKEN_RE.match(tok):
            return True
        # A nested shell string (`bash -c "curl -d ..."`) is one token holding its own flags.
        if re.search(r"\s", tok) and DATA_FLAG_RE.search(tok):
            return True
    return False


def has_http_data_flag(command: str, posix: bool) -> bool:
    """Whether some command in the string carries a curl-style data flag. Tested per command
    rather than on the whole string: `cut -d=` and `tr -d` in a token-extraction pipeline are
    not request bodies. An unparseable string falls back to the whole-string match."""
    segments = shell_segments(command, posix)
    if segments is None:
        return bool(DATA_FLAG_RE.search(command))
    return any(segment_has_data_flag(s) for s in segments)


def is_http_write(command: str, posix: bool = True) -> bool:
    if WRITE_VERB_RE.search(command):
        return True
    # An inline python script names its verb in the call (`method='POST'`, `requests.post(`).
    if python_write_verbs(command) & {"POST", "PUT", "PATCH"}:
        return True
    return has_http_data_flag(command, posix) and not GET_FLAG_RE.search(command)


def rest_prose(command: str, tokens: list, cwd: str | None) -> tuple:
    values: list = []
    found = False
    for body in flag_values(tokens, CURL_DATA_FLAGS):
        if body.startswith("@"):
            body = read_file(body[1:], cwd)
        found = prose_from_body(body, values) or found
    # No @file form here: a leading @ on a PowerShell -Body is an inline hashtable.
    for body in flag_values(tokens, ("-Body", "-body")):
        found = prose_from_body(body, values) or found
    for path in flag_values(tokens, ("-InFile", "-infile")):
        # PowerShell statement punctuation stays glued to an unquoted path token.
        found = prose_from_body(read_file(path.rstrip(";,)"), cwd), values) or found
    # A PowerShell hashtable piped through ConvertTo-Json never surfaces as a -Body literal.
    if not found:
        found = regex_prose(command, values)
    # `python -c "...{\"text\": \"...\"}..."`: the quotes of the script's own strings arrive escaped.
    if not found and '\\"' in command:
        found = regex_prose(command.replace('\\"', '"'), values)
    return values, found


URL_PATH_END_CHARS = set(" \t\r\n\"'?#);|&<>")
CLOSERS = {"(": ")", "{": "}"}


def shortcut_path_segments(command: str, start: int) -> list | None:
    """The URL path after `/stories` split on top-level slashes, scanned from `start` with
    `$(...)`, `${...}` and backtick spans kept whole (nesting and inner spaces included), since
    the hook sees the command before the shell expands it. None when an expansion never closes."""
    segments: list = [""]
    i, n = start, len(command)
    while i < n:
        c = command[i]
        if c in URL_PATH_END_CHARS:
            break
        if c == "$" and i + 1 < n and command[i + 1] in CLOSERS:
            opener, depth, j = command[i + 1], 1, i + 2
            while j < n and depth:
                depth += (command[j] == opener) - (command[j] == CLOSERS[opener])
                j += 1
            if depth:
                return None
            segments[-1] += command[i:j]
            i = j
            continue
        if c == "`":
            j = command.find("`", i + 1)
            if j < 0:
                return None
            segments[-1] += command[i:j + 1]
            i = j + 1
            continue
        if c == "/":
            segments.append("")
        else:
            segments[-1] += c
        i += 1
    return segments


def shortcut_requires_prose(command: str, match: re.Match) -> bool:
    """True when the call may create a story or comment (text required). Unknown reads as
    gated: only a literal or single-expansion id optionally followed by literal non-comment
    segments is a known read/update shape."""
    segments = shortcut_path_segments(command, match.start("rest"))
    # segments[0] is whatever touches `/stories` before the first slash; a bare create has none.
    if segments is None or segments[0] != "" or len(segments) < 2:
        return True
    ids = segments[1:]
    if not ids[0]:
        return True
    # `/stories/bulk` carries prose when POSTed (a create); a bulk PUT or DELETE is a state move
    # or delete with no prose of its own, unless its body shows some.
    if ids[0].lower() == "bulk":
        return not bulk_is_not_a_post(command, match.start())
    tail = ids[1:]
    if any("$" in s or "`" in s for s in tail):
        return True
    # `/comments` or `/comments/` posts a comment; any other literal tail is not prose-creating.
    return bool(tail) and tail[0].lower() == "comments" and not any(tail[1:])


# A python script often builds the URL from a base (`API + "/stories"`), so SHORTCUT_URL_RE misses
# it. Only a bare `/stories` or anything under `/comments` is known to carry prose; an id-only
# write (`/stories/<id>` with a state id) stays ungated unless its text is found.
PY_SHORTCUT_STORIES_RE = re.compile(r"(?<!search)/stories\b", re.IGNORECASE)


def python_shortcut_write(command: str) -> bool:
    return bool(
        python_write_verbs(command) & {"POST", "PUT", "PATCH"}
        and SHORTCUT_HINT_RE.search(command)
        and PY_SHORTCUT_STORIES_RE.search(command)
    )


def detect_rest(command: str, tokens: list, cwd: str | None, posix: bool = True) -> Outbound | None:
    # `echo "curl -X POST <url> -d x"` or a commit message quoting one names a
    # request without sending it, so those statements are left out of the read.
    command = without_display_segments(command)
    shortcut = SHORTCUT_URL_RE.search(command)
    linear = LINEAR_URL_RE.search(command)
    github = GITHUB_URL_RE.search(command)
    py_shortcut = not (shortcut or linear or github) and python_shortcut_write(command)
    if not (shortcut or linear or github or py_shortcut):
        return None
    if not is_http_write(command, posix):
        return None
    if py_shortcut:
        requires = has_bare_stories_path(command, bulk="POST" in python_write_verbs(command)) or "/comments" in command.lower()
        label = "Shortcut REST write (python)"
    elif shortcut:
        # A later URL counts when its own statement writes: a read of one story ahead of a create
        # must not hide it, while a write followed by a read of the comments stays allowed.
        requires = shortcut_requires_prose(command, shortcut) or any(
            shortcut_requires_prose(command, m) and is_http_write(statement_span(command, m.start()), posix)
            for m in SHORTCUT_URL_RE.finditer(command, shortcut.end())
        )
        label = "Shortcut REST write"
    elif linear:
        if not LINEAR_GATED_RE.search(command):
            return None
        requires = bool(LINEAR_REQUIRES_RE.search(command))
        label = "Linear GraphQL write"
    else:
        path = github.group("path")
        if not GITHUB_PATH_RE.search(path):
            return None
        requires = bool(GITHUB_PATH_REQUIRES_RE.search(path))
        label = "GitHub REST write"

    values, found = rest_prose(command, tokens, cwd)
    if not requires and not found:
        return None
    return Outbound(label, values, requires, found)


def detect_broker(call, via: str) -> Outbound | None:
    """A write through the token broker, judged like its curl twin: Shortcut stories (create, comment,
    text rewrite) and Linear's issueCreate/commentCreate/issueUpdate/commentUpdate. Other services and
    state-only updates say nothing to verify. `via` names the entry point in the denial."""
    if call.method not in ("POST", "PUT", "PATCH") or call.service not in ("shortcut", "linear"):
        return None
    url = match = None
    if call.service == "shortcut":
        url = "api.app.shortcut.com" + shortcut_path(call)
        match = SHORTCUT_URL_RE.search(url)
        # `/stories/search` is a read by POST (the broker seeds it as one); its body names a story, it does not write one.
        if not match or match.group("rest").lower() == "/search":
            return None
    if call.body_unreadable:
        raise Unverifiable("the cc_api -d @file body file cannot be read")
    values: list = []
    found = False
    if isinstance(call.body, (dict, list)):
        found = collect_prose(call.body, values)
    elif isinstance(call.body, str):
        found = prose_from_body(call.body, values)
    if call.service == "shortcut":
        # `/stories/bulk` creates when POSTed; a bulk PUT or DELETE is a state move with no prose of its own.
        if match.group("rest").lower() == "/bulk":
            requires = call.method == "POST"
        else:
            requires = shortcut_requires_prose(url, match)
        label = f"Shortcut broker write ({via})"
    elif call.service == "linear":
        text = body_text(call)
        if not LINEAR_GATED_RE.search(text):
            return None
        requires = bool(LINEAR_REQUIRES_RE.search(text))
        label = f"Linear broker write ({via})"
    else:
        return None
    if not requires and not found:
        return None
    return Outbound(label, values, requires, found)


def shell_string_kind(tokens: list, i: int, shell_fed: bool) -> str:
    """How the whitespace-holding token tokens[i] is run, or "" when it is prose (a commit
    message, a grep pattern) that happens to name kickoff.py: "flag" for a string handed to a
    shell (`bash -c`, eval, a pipe into a shell), "subst" for a `$(...)` or backtick span."""
    prev = tokens[i - 1].lower() if i else ""
    if shell_fed:
        return "flag"
    if SHELL_STRING_PREV_RE.fullmatch(prev) and not (SHORT_C_RE.fullmatch(prev) and named_not_run(tokens, i, True)):
        return "flag"
    return "subst" if SUBSTITUTION_RE.search(tokens[i]) else ""


def statement_words(tokens: list, i: int) -> list:
    """The words of tokens[i]'s statement before it, minus leading assignments and `then`/`do`."""
    k = i
    # A separator can stay glued to the word before it (`git stash;`), which shlex does not split off.
    while k > 0 and tokens[k - 1] not in SEPARATORS and not tokens[k - 1].endswith((";", "|", "&")):
        k -= 1
    words = tokens[k:i]
    while words and (ASSIGNMENT_RE.match(words[0]) or words[0] in LEADING_KEYWORDS):
        words = words[1:]
    return words


def named_not_run(tokens: list, i: int, counting_c: bool = False) -> bool:
    """Whether tokens[i] only sits as an argument of a command that reads or prints it (`grep -n x
    the script skills`, `rg -c "the script comment"`). An unknown head counts as running it, so `sudo`,
    `time`, `xargs`, `script -c` and the like stay gated. `git -c alias.x='!...'` runs code, so for
    a `-c` only `git grep` is a reader."""
    words = statement_words(tokens, i)
    head = re.sub(r"\.exe$", "", basename(words[0])).lower() if words else ""
    if head == "git":
        return not counting_c or "grep" in words
    return head in NON_RUNNERS


def run_by_interpreter(tokens: list, i: int) -> bool:
    """Whether tokens[i] sits in a statement that starts an interpreter (`python -I <script>`).
    Inside a quoted string this is what tells a command from prose that names the script."""
    k = i - 1
    while k >= 0 and tokens[k] not in SEPARATORS:
        # `r=$(python` and a backtick substitution glue the interpreter to its opener.
        if INTERPRETERS_RE.fullmatch(re.sub(r"\.exe$", "", basename(re.split(r"[=(`]", tokens[k])[-1]))):
            return True
        k -= 1
    return False


def looks_like_call(tokens: list, i: int, nested: str) -> bool:
    """Inside a quoted string, `kickoff.py` is a call when an interpreter starts its statement,
    when it is written as a path, or when it starts a statement of a string handed to a shell;
    a bare `kickoff.py` in the middle of a sentence is prose."""
    if run_by_interpreter(tokens, i) or re.search(r"[\\/]", tokens[i]):
        return True
    return nested == "flag" and (i == 0 or tokens[i - 1] in SEPARATORS)


def names_script_variable(text: str, script_vars: frozenset) -> bool:
    """Whether `text` refers (`$K`, `${K}`) to one of the variables assigned the script's path."""
    return any(m.group(1) in script_vars for m in re.finditer(r"\$\{?(\w+)", text))


def kickoff_calls(tokens: list, posix: bool, shell_fed: bool = False, substitutions_only: bool = False,
                  nested: str = "", script_vars: frozenset = frozenset()):
    """Yield (subcommand, args, run) for each `kickoff.py <sub> ...`, args stopping at a separator;
    `run` is false only when the script is just named as an argument of `grep`, `git add` and the
    like (named_not_run).
    A token that is itself a shell string (`bash -c '... kickoff.py ...'`, `eval "..."`, a `$(...)`,
    or any string when the command pipes into a shell) is read too. `substitutions_only` reads
    just the `$(...)` / backtick tokens: a display-only statement such as `echo "$(...)"` still
    runs the substitution."""
    # `K='python /x/kickoff.py'; bash -c "$K comment ..."`: a variable assigned the script's path stands
    # for it inside a shell string too, where the string itself never names `kickoff.py`.
    script_vars = script_vars | {
        m.group(1) for t in tokens if "kickoff.py" in t.lower() for m in [re.match(r"(\w+)=", t)] if m}
    for i, tok in enumerate(tokens):
        if re.search(r"\s", tok) and ("kickoff.py" in tok.lower() or names_script_variable(tok, script_vars)):
            kind = shell_string_kind(tokens, i, shell_fed)
            if substitutions_only and kind != "subst":
                kind = ""
            if kind:
                yield from kickoff_calls(split_tokens(tok, posix), posix, nested=kind, script_vars=script_vars)
        elif substitutions_only:
            continue
        elif (VARIABLE_REF_RE.fullmatch(tok) and i + 1 < len(tokens) and (run_by_interpreter(tokens, i) or (not named_not_run(tokens, i) and (names_script_variable(tok, script_vars) or any("kickoff.py" in t.lower() for t in tokens))))
              and (tokens[i + 1] in KICKOFF_PROSE_COMMANDS or VARIABLE_REF_RE.fullmatch(tokens[i + 1])
                   or (PLAIN_WORD_RE.fullmatch(tokens[i + 1]) and tokens[i + 1] not in KICKOFF_PROSE_FREE_COMMANDS))):
            # `K=.../kickoff.py; python $K comment ...`: the script is named by a variable, and a
            # prose subcommand, another variable or an unknown word right after one is treated as the call.
            yield from kickoff_args(tokens, i + 1, True)
        elif basename(tok) == "kickoff.py" and not (ASSIGNMENT_RE.match(tok) and not SUBSTITUTION_RE.search(tok)) and not (nested and not looks_like_call(tokens, i, nested)):
            j = i + 1
            while j < len(tokens) and tokens[j].startswith("-"):  # `--` ends the options, `-h` sends nothing
                j += 1
            if j < len(tokens):
                run = not named_not_run(tokens, i)
                yield from kickoff_args(tokens, j, run)


def args_print_help(args: list) -> bool:
    """Whether argparse reaches a `-h`/`--help` in the subcommand's arguments and exits with usage,
    sending nothing: it sits among a leading id, flags and their values. A bare word where no flag
    wants a value ends the scan, since the shell may have split the statement there (`... F\\ndf -h`
    leaves tokens that cannot tell the two commands apart), and so does a `--`."""
    wants_value = False
    for k, a in enumerate(args):
        if a == "--":
            return False
        if a in ("-h", "--help"):
            return True
        if a.startswith("-"):
            wants_value = "=" not in a
        elif wants_value:
            wants_value = False
        elif k > 0:
            return False
    return False


def kickoff_args(tokens: list, j: int, run: bool):
    """Yield (subcommand, args, run) for the subcommand at tokens[j], args stopping at a separator."""
    args = []
    rest = tokens[j + 1:]
    for k, t in enumerate(rest):
        if t in SEPARATORS:
            # A quoted `';'` is the same token as a real one, and argparse reads everything after it.
            # A real separator never follows a flag (`--label ';'`) or precedes one (`; --title`),
            # so either neighbour means it was a quoted flag value.
            # Only for a call that could carry prose: `feed --show-answered | head` is a plain read.
            head = re.split(r"[;|&()<>]", tokens[j])[0]
            gated = head in KICKOFF_PROSE_COMMANDS or bool(re.search(r"[$`*?\[{@]", head))
            if gated and ((k and rest[k - 1].startswith("-") and rest[k - 1] not in ("-h", "--help")) or (k + 1 < len(rest) and rest[k + 1].startswith("-"))):
                raise Unverifiable(f"a {t!r} argument sits next to a flag, which could hide later flags from the hook")
            break
        args.append(t)
    yield tokens[j], args, run


def kickoff_body_texts(path: str, cwd: str | None) -> list:
    """The script opens a relative path from its own cwd, which a `cd` earlier in the same
    command changes, so only an absolute path is something this hook can read the same way."""
    if path.startswith("~") or re.search(r"[$`*?\[\]{}]", path) or not (Path(path).is_absolute() or MSYS_DRIVE_RE.match(path)):
        raise Unverifiable(f"the kickoff.py --body-file path {path} is not absolute (no ~ or relative form)")
    # Statement punctuation or a redirect can stay glued to an unquoted path, and the token no longer
    # says whether it was quoted, so each reading that names a file is read and every text must be verified.
    glued = [path.rstrip(";,)"), re.split(r"[;|&<>]", path)[0]]
    texts = []
    for candidate in dict.fromkeys([path, *glued]):
        try:
            texts.append(read_file(candidate, cwd))
        except Unverifiable:
            pass
    if not texts:
        raise Unverifiable(f"cannot read the body file {path}")
    return texts


REDIRECT_RE = re.compile(r"^(?:\d|\*|&)?(?:>>?|<)")


# A title value starting with one of these, or holding a brace, is rewritten by the shell into other
# arguments (a redirect that vanishes, `--%`, a splat, a brace expansion) before argparse sees it.
TITLE_BAD_RE = re.compile(r"^(?:[-{<>&%|]|[0-9*]>)|^@\S*$|[{}$`]")
PLAIN_FLAG_RE = re.compile(r"-{1,2}[A-Za-z][A-Za-z0-9-]*(?:=.*)?", re.DOTALL)


def reject_opaque_args(sub: str, args: list) -> None:
    """argparse takes the LAST `--title`/`--body-file`, so a variable, array, splat or brace
    expansion that turns into one after the literal flags would override what this hook read.
    A redirect target and a variable story id (`comment $id ...`) cannot, so they pass. A title
    value is free text, so only what the shell would rewrite is refused (TITLE_BAD_RE)."""
    after_title = after_redirect = after_flag = False
    for k, t in enumerate(args):
        is_title, after_title = after_title, t == "--title"
        value_of_flag, after_flag = after_flag, t.startswith("-")
        if is_title or t.startswith("--title="):
            value = t.split("=", 1)[1] if t.startswith("--title=") else t
            if TITLE_BAD_RE.search(value):
                raise Unverifiable(f"the kickoff.py title {value} would be rewritten by the shell (a redirect, splat, brace or variable)")
            continue
        if after_redirect:
            after_redirect = False
            continue
        # A quoted `'>'` is the same token as a redirect: right after a flag it is that flag's value.
        if REDIRECT_RE.match(t) and not value_of_flag:
            after_redirect = t == REDIRECT_RE.match(t).group(0)
            continue
        if k == 0 and sub != "create" and VARIABLE_REF_RE.fullmatch(t):
            continue
        # A flag name that is not plain (`--ti""tle`, `--ti''tle`) is spliced into a real one by the shell.
        if t.startswith("-") and not PLAIN_FLAG_RE.fullmatch(t):
            raise Unverifiable(f"the kickoff.py argument {t} is not a plain flag the hook can read")
        if t.startswith("(") or re.search(r"[$`]", t) or t.startswith("@") or re.search(r"[{*?\[]", t):
            raise Unverifiable(f"the kickoff.py argument {t} is a variable, expression or splat the hook cannot expand")


def detect_kickoff(tokens: list, cwd: str | None, posix: bool = True, shell_fed: bool = False,
                   raw_tokens: list | None = None) -> Outbound | None:
    """`kickoff.py comment|describe <id> --body-file P` posts P to Shortcut with a token the
    script reads itself, so no URL or header shows up in the command. Only the subcommands that
    are known to carry no prose (KICKOFF_PROSE_FREE_COMMANDS: reads, `move`) pass when the script
    is run; anything else, a variable or a glob in the subcommand slot included, is gated. A gated
    call without a readable --body-file (a missing one, or an abbreviation of the flag) is flagged as prose the hook cannot see, which
    denies it; kickoff.py itself rejects abbreviations."""
    values: list = []
    labels: list = []
    groups: list = []
    kickoff_bodies: list = []
    every_call_has_a_file = True
    calls = list(kickoff_calls(tokens, posix, shell_fed))
    if raw_tokens is not None:
        calls += list(kickoff_calls(raw_tokens, posix, substitutions_only=True))
    for sub, args, run in calls:
        # A shell operator can sit glued to the subcommand (`comment>log`, `story|cat`).
        sub = re.split(r"[;|&()<>]", sub)[0]
        # A path (`git add .../kickoff.py .../test_kickoff.py`) or an option (`--help`) is not a
        # subcommand; a variable or glob in that slot could be one, so it is gated. So is a literal
        # word that is not known to be prose-free when the script is run, not just named.
        unknown_run = run and PLAIN_WORD_RE.fullmatch(sub) and sub not in KICKOFF_PROSE_FREE_COMMANDS
        if not (sub in KICKOFF_PROSE_COMMANDS or re.search(r"[$`*?\[{@]", sub) or unknown_run):
            continue
        if args_print_help(args):
            continue
        labels.append(f"kickoff.py {sub}")
        reject_opaque_args(sub, args)
        files = flag_values(args, ("--body-file",))
        abbreviated = any(
            a.startswith("--b") and a.split("=", 1)[0] != "--body-file" and "--body-file".startswith(a.split("=", 1)[0])
            for a in args
        )
        bodies = [t for p in files for t in kickoff_body_texts(p, cwd)]
        values += bodies
        kickoff_bodies += bodies
        every_call_has_a_file = every_call_has_a_file and bool(files) and not abbreviated
        if sub == "create" or re.search(r"[$`*?\[{]", sub):
            # `create` carries a title as well; a variable subcommand could be it, so it needs one too.
            titles = flag_values(args, ("--title",))
            title_abbreviated = any(
                a.startswith("--t") and a.split("=", 1)[0] != "--title" and "--title".startswith(a.split("=", 1)[0])
                for a in args
            )
            values += titles
            every_call_has_a_file = every_call_has_a_file and (bool(titles) or sub != "create") and not title_abbreviated
            if titles:
                groups.append(titles + bodies)
    if not labels:
        return None
    return Outbound(" + ".join(labels), values, True, every_call_has_a_file, groups, kickoff_bodies)


def merge_outbound(hits: list) -> Outbound | None:
    """One call that holds several writes is checked for all of them: a gated hit must not mask
    a second one in the same command."""
    hits = [h for h in hits if h]
    if len(hits) < 2:
        return hits[0] if hits else None
    return Outbound(
        " + ".join(h.label for h in hits),
        [v for h in hits for v in h.values],
        any(h.requires_prose for h in hits),
        all(h.found_any or not h.requires_prose for h in hits),
        [g for h in hits for g in h.groups],
        [b for h in hits for b in h.kickoff_bodies],
    )


def detect_shell(command: str, cwd: str | None, posix: bool) -> Outbound | None:
    if not SHELL_PREFILTER_RE.search(command):
        return None
    tokens = split_tokens(command, posix)
    # The shell deletes a backslash (backtick in PowerShell) before a newline, which can split a flag
    # name across lines; shlex keeps the pieces apart.
    joined = re.sub(r"\\\r?\n" if posix else r"`\r?\n", "", command)
    gh_hits: list = []
    for sub, args in gh_calls(tokens):
        if sub == "pr":
            hit = detect_gh_pr(args, cwd)
        elif sub == "api":
            hit = detect_gh_api(args, cwd)
        else:
            hit = None
        gh_hits.append(hit)
    # A gh hit ends the search for REST writes, as it always has: a PR body that quotes a REST
    # URL and a curl flag is prose about one, not a second write.
    # A heredoc that only feeds text to `cat`, `git` or `gh` (a commit message naming the call) sends
    # nothing, so its body is left out of the kickoff read; the REST and gh readers keep the full text.
    kickoff_command = without_inert_heredoc_bodies(command)
    kickoff_joined, kickoff_raw = joined, tokens
    if kickoff_command != command:
        kickoff_joined = re.sub(r"\\\r?\n" if posix else r"`\r?\n", "", kickoff_command)
        kickoff_raw = split_tokens(kickoff_command, posix)
    kickoff = detect_kickoff(
        split_tokens(without_display_segments(kickoff_joined), posix), cwd, posix,
        shell_fed=bool(PIPE_TO_SHELL_RE.search(command)), raw_tokens=kickoff_raw,
    )
    if kickoff and not posix and re.search(r"''|\"\"", command):
        # PowerShell reads a doubled quote inside a quoted word as one literal quote; the hook's
        # tokenizer ends the word there, so it would read a different title or path than is sent.
        raise Unverifiable("the PowerShell command holds a doubled quote, which the hook and PowerShell tokenize differently")
    broker = [detect_broker(c, "cc_api") for c in broker_calls_of("Bash" if posix else "PowerShell", {"command": command}, cwd)]
    if any(gh_hits):
        return merge_outbound(gh_hits + [kickoff] + broker)
    return merge_outbound([kickoff, detect_rest(command, tokens, cwd, posix)] + broker)


def detect(tool_name: str, tool_input: dict, cwd: str | None) -> Outbound | None:
    if tool_name in ("Bash", "PowerShell"):
        return detect_shell(tool_input.get("command", "") or "", cwd, tool_name == "Bash")
    broker = broker_calls_of(tool_name, tool_input, cwd)
    if broker:
        return merge_outbound([detect_broker(c, "api_write") for c in broker])
    if SHORTCUT_TOOL_RE.match(tool_name) or LINEAR_TOOL_RE.match(tool_name) or GITHUB_TOOL_RE.match(tool_name):
        values: list = []
        found = collect_prose(tool_input, values)
        requires = bool(MCP_REQUIRES_PROSE_RE.search(tool_name))
        if not requires and not found:
            return None
        return Outbound(tool_name, values, requires, found)
    return None


def uncovered_together(groups: list, tally: dict) -> list:
    """(snippet, reason) for each group no single cleared draft holds whole."""
    cleared = [d for d, c in tally.items() if c["PASS"] >= REQUIRED_PASSES and c["FAIL"] == 0]
    misses = []
    for group in groups:
        norms = [normalize(v) for v in group]
        if all(norms) and any(all(n in d for n in norms) for d in cleared):
            continue
        misses.append((" | ".join(n if len(n) <= 40 else n[:37] + "..." for n in norms),
                       "the title and the body must sit inside one draft verified 3/3 with zero FAIL"))
    return misses


def approval_time(transcript_path: str, tally: dict, text: str) -> str | None:
    """Transcript timestamp of the dispatch that completed the text's latest 3-verifier round, or None.
    The dispatch time, not the report time: the verifiers read the ticket from that moment on, so
    anything newer than it may be something they never saw. A re-run round moves it forward."""
    norm = normalize(text)
    holders = {d: c for d, c in tally.items() if c["PASS"] >= REQUIRED_PASSES and c["FAIL"] == 0 and norm in d}
    # A dispatch still without a verdict would move the time forward while the old round clears the
    # text, hiding a comment that landed between the two rounds; no record, so kickoff.py keeps the old one.
    if any(c["PENDING"] for c in holders.values()):
        return None
    cleared = set(holders)
    stamps = []
    with open(transcript_path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if not isinstance(entry, dict) or entry.get("type") != "assistant" or entry.get("isSidechain") or not entry.get("timestamp"):
                continue
            content = (entry.get("message") or {}).get("content")
            if not isinstance(content, list):
                continue
            for block in content:
                if not (isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") in ("Agent", "Task")):
                    continue
                tool_input = block.get("input") or {}
                if tool_input.get("subagent_type") != "fork" and cleared & {normalize(d) for d in DRAFT_RE.findall(tool_input.get("prompt") or "")}:
                    stamps.append(entry["timestamp"])
    stamps.sort()
    return stamps[-REQUIRED_PASSES] if len(stamps) >= REQUIRED_PASSES else None


def record_kickoff_approvals(outbound: Outbound, transcript_path: str, tally: dict) -> None:
    """kickoff.py reads these (`approvals/<sha256 of the normalized text>.json`) to refuse a post when
    anyone but the dev touched the ticket after the approval. A text with no timestamp here (under
    MIN_PROSE_CHARS, a transcript without timestamps) leaves no record, so kickoff.py asks for --approved-at."""
    base = Path(os.environ.get("ZNG_KICKOFF_STATE_DIR") or Path.home() / ".claude" / "state" / "zng-kickoff") / "approvals"
    for text in outbound.kickoff_bodies:
        norm = normalize(text)
        stamp = approval_time(transcript_path, tally, text) if len(norm) >= MIN_PROSE_CHARS else None
        if not stamp:
            continue
        base.mkdir(parents=True, exist_ok=True)
        key = hashlib.sha256(norm.encode("utf-8")).hexdigest()
        tmp = base / f"{key}.tmp"
        tmp.write_text(json.dumps({"approved_at": stamp}), encoding="utf-8")
        os.replace(tmp, base / f"{key}.json")


def main() -> None:
    payload = read_payload()
    tool_name = payload.get("tool_name", "") or ""
    tool_input = payload.get("tool_input") or {}

    try:
        outbound = detect(tool_name, tool_input, payload.get("cwd"))
    except Unverifiable as e:
        if os.environ.get(OVERRIDE_ENV):
            sys.exit(0)
        deny(
            f"[outbound-verify-guard] Outbound write blocked: {e}, so the 3-verifier check "
            "cannot see what is being posted. Put the text in the command or in a readable "
            "body file. See refs/outbound-verify.md."
        )
    if outbound is None or os.environ.get(OVERRIDE_ENV):
        sys.exit(0)

    night = window_denial(payload, outbound.label)
    if night:
        deny(night)

    if outbound.requires_prose and not outbound.found_any:
        deny(
            f"[outbound-verify-guard] {outbound.label} blocked: its text is not visible in the "
            "call (a variable, --fill, or an editor), so the 3-verifier check cannot match it. "
            "Put the text literally in the command or a body file. See refs/outbound-verify.md."
        )

    checked = [v for v in outbound.values if len(normalize(v)) >= MIN_PROSE_CHARS]
    if not checked and not outbound.groups:
        sys.exit(0)

    transcript_path = payload.get("transcript_path") or ""
    if not transcript_path or not os.path.isfile(transcript_path):
        sys.stderr.write("[outbound-verify-guard] no readable transcript_path in payload, failing open.\n")
        sys.exit(0)

    tally = load_verdicts(transcript_path)
    misses = uncovered(checked, tally) + uncovered_together(outbound.groups, tally)
    if not misses:
        try:
            record_kickoff_approvals(outbound, transcript_path, tally)
        except OSError as e:
            sys.stderr.write(f"[outbound-verify-guard] could not record the approval time ({e}); kickoff.py will ask for --approved-at.\n")
        sys.exit(0)

    lines = "\n".join(f'  - "{snippet}": {reason}' for snippet, reason in misses)
    deny(
        f"[outbound-verify-guard] {outbound.label} blocked: this text has not been verified by "
        f"{REQUIRED_PASSES} independent subagents with zero FAIL.\n{lines}\n"
        "Follow refs/outbound-verify.md: dispatch 3 identical non-fork verifiers whose prompt "
        "carries the exact text between <<<OUTBOUND-DRAFT and OUTBOUND-DRAFT>>> lines, each ending "
        "its report with OUTBOUND-VERDICT: PASS or FAIL. Any edit after verification, even a typo, "
        "needs a new round; a FAIL means fix the claim and verify the new text. "
        f"If this hook itself is broken, set {OVERRIDE_ENV}=1 in the session environment."
    )


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        sys.stderr.write(f"[outbound-verify-guard] hook error, failing open: {e}\n")
        sys.exit(0)
