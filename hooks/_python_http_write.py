"""Write verbs of an inline Python (or node) HTTP script, for the Shortcut guards.

`curl -X POST` and `Invoke-RestMethod -Method Post` carry their verb in a flag the guards
already read. A `python -c` script puts it in the call instead: 2026-11-06, a zng-app session
created, posted and edited Shortcut items with `urllib.request.Request(url, data=...,
method='POST')` and neither `shortcut-create-guard.py` nor `outbound-verify-guard.py` saw it.

Read-only calls (`urlopen(url)`, `requests.get`) name no verb here, so reads stay unblocked.
A script FILE's body is not in the command string; that stays the stated limit.
"""

import re

from _hooklib import without_inert_heredoc_bodies

# `method='POST'`, `method="PUT"`, node's `method: 'PATCH'`; a backslash may precede the quote
# when the script sits inside a double-quoted `bash -c` / `python -c "..."` string.
_METHOD_RE = re.compile(r"""\bmethod\s*[=:]\s*\\?["']\s*(POST|PUT|PATCH|DELETE|GET)\b""", re.IGNORECASE)
# `requests.post(`, `httpx.put(`, and the same on a session or client object (`s.post(`,
# `sess.put(`, `client.patch(`), where the receiver is named like one.
_CLIENT_CALL_RE = re.compile(
    r"\b(?:requests|httpx|\w*sess\w*|\w*client\w*|[sc])\.(post|put|patch)\s*\(",
    re.IGNORECASE,
)
_REQUEST_CALL_RE = re.compile(r"""\.request\s*\(\s*\\?["']\s*(POST|PUT|PATCH)\b""", re.IGNORECASE)
_URLLIB_CALL_RE = re.compile(r"\b(?:Request|urlopen)\s*\(")
_DATA_ARG_RE = re.compile(r"\s*data\s*=(?!=)(?!\s*None\b)")
_KWARG_RE = re.compile(r"\s*\w+\s*=(?!=)")
MAX_CALL_CHARS = 5000
MAX_CALLS_SCANNED = 200

# Evidence that the script talks to Shortcut even when the URL is assembled from pieces: the
# host, or the token plumbing (`kickoff.env()` or `kickoff_core.env()`, the env var, the header name).
SHORTCUT_HINT_RE = re.compile(
    r"api\.app\.shortcut\.com|SHORTCUT_API_TOKEN|kickoff(?:_core)?\.env|Shortcut-Token",
    re.IGNORECASE,
)

# The create path `/stories`: after a quote (`API + '/stories'`), `v3` (the literal URL), `}`
# (`f"{API}/stories"`) or `%s` (`'%s/stories' % API`). A story LIST under another resource
# (`/epics/5/stories`, `{API}/epics/{eid}/stories`) and `search/stories` are reads.
# `/stories/bulk` is Shortcut's bulk create, so it counts too; `/stories/bulkhead` and
# `/stories/bulk/x` do not.
BARE_STORIES_PATH_RE = re.compile(
    r"""(?:(?<=["'])|(?<=v3)|(?<=\})|(?<=%s)|(?<=\)s))/stories(?:(?![\w/-])|/bulk(?![\w/-]))""",
    re.IGNORECASE,
)
_LIST_PARENT_RE = re.compile(
    r"""/(?:epics|iterations|groups|labels|milestones|objectives|projects|members|workflows)/[^/\s"']*$""",
    re.IGNORECASE,
)


def _statement_bounds(command: str):
    """(start, end) of each shell statement. Statements split on `;`, `&&`, `||`, `|`, a newline
    or bare carriage return, and a `&` that is not part of a redirect (`2>&1`, `&>f`), outside
    quotes. A backslash or backtick (outside quotes, or inside double quotes) escapes the next
    character, which is how a line continuation stays one statement. None when a quote is
    still open at the end: the scan desynced (a Windows path ending in a backslash, a heredoc
    body or comment with an apostrophe), so nothing it found can be trusted."""
    spans, start, i, n, quote = [], 0, 0, len(command), ""
    while i < n:
        c = command[i]
        if quote:
            if quote == '"' and c in "\\`":
                i += 2
                continue
            if c == quote:
                quote = ""
        elif c in "\"'":
            quote = c
        elif c in "\\`":
            i += 3 if command.startswith("\r\n", i + 1) else 2
            continue
        else:
            width = 0
            if command.startswith(("&&", "||"), i):
                width = 2
            elif c in ";|\n\r" or (c == "&" and _is_background_amp(command, i)):
                width = 1
            if width:
                spans.append((start, i))
                start = i = i + width
                continue
        i += 1
    if quote:
        return None
    spans.append((start, n))
    return spans


def _is_background_amp(command: str, i: int) -> bool:
    """A `&` at `i` that ends a statement. Not a redirect (`>&2`, `2>&1`, `&>f`, `|&`), and not
    the PowerShell call operator opening the command, which is why index 0 never counts."""
    if i == 0:
        return False
    prev, nxt = command[i - 1], command[i + 1:i + 2]
    if prev.isspace():
        return nxt.isspace() or bool(nxt) and nxt not in ">&"
    return prev not in "<>|&" and nxt not in ">&"


def statement_span(command: str, pos: int) -> str:
    """The text of the shell statement holding `pos`; the whole command when it cannot be split."""
    bounds = _statement_bounds(command)
    if bounds is None:
        return command
    for start, end in bounds:
        if start <= pos <= end:
            return command[start:end]
    return command


def _closing_paren(text: str, open_idx: int) -> int:
    """Index of the `)` closing the `(` at `open_idx`, -1 when it never closes. Quotes inside are
    not read: an unbalanced one only makes the caller treat the statement as unreadable."""
    depth = 0
    for j in range(open_idx, len(text)):
        depth += (text[j] == "(") - (text[j] == ")")
        if depth == 0:
            return j
    return -1


def _statement_words(text: str):
    """The shell words of one statement, as dicts of the unquoted `text`, `start`/`end` offsets,
    `subst` (holds a `$(...)` or backtick substitution) and `loose` (a substitution outside any
    quote, which can expand into extra arguments). A `#` opening a word ends the statement. None
    when a quote or substitution is still open at the end."""
    words, cur, quote, i, n = [], None, "", 0, len(text)
    while i < n:
        c = text[i]
        if quote == "'":
            if c == "'":
                quote = ""
            else:
                cur["text"] += c
            i += 1
            continue
        if c == "\\":
            nxt = text[i + 1:i + 2]
            if nxt and nxt in "\r\n":
                i += 3 if text.startswith("\r\n", i + 1) else 2
                continue
            cur = cur or {"text": "", "start": i, "subst": False, "loose": False}
            if quote == '"' and nxt not in ("\\", '"', "$", "`"):
                cur["text"] += c
                i += 1
            else:
                cur["text"] += nxt
                i += 2
            continue
        if quote == '"':
            if c == '"':
                quote = ""
                i += 1
                continue
        elif c in "\"'":
            cur = cur or {"text": "", "start": i, "subst": False, "loose": False}
            quote = c
            i += 1
            continue
        elif c.isspace():
            if cur:
                cur["end"] = i
                words.append(cur)
                cur = None
            i += 1
            continue
        elif c == "`" and not quote and text[i + 1:i + 2] and text[i + 1] in "\r\n":
            i += 3 if text.startswith("\r\n", i + 1) else 2  # PowerShell line continuation
            continue
        elif c == "#" and cur is None:
            break
        cur = cur or {"text": "", "start": i, "subst": False, "loose": False}
        if c == "`" or text.startswith("$(", i):
            j = text.find("`", i + 1) if c == "`" else _closing_paren(text, i + 1)
            if j < 0:
                return None
            cur["text"] += text[i:j + 1]
            cur["subst"] = True
            cur["loose"] = cur["loose"] or not quote
            i = j + 1
            continue
        cur["text"] += c
        i += 1
    if quote:
        return None
    if cur:
        cur["end"] = n
        words.append(cur)
    return words


# `-X PUT`, `-XPUT`, and a cluster of no-argument short flags ahead of it (`-sXPUT`).
_CURL_VERB_RE = re.compile(r"^-[sSkLiIvfgjOZ#]*X(?P<v>.*)$")
_NON_POST_VERBS = {"PUT", "PATCH", "DELETE", "GET"}
_NEXT_REQUEST = ("--next", "-:")
# curl options that take the next word as their value, which can be shaped like a verb flag.
_CURL_VALUE_FLAGS = frozenset({
    "-d", "--data", "--data-raw", "--data-binary", "--data-urlencode", "--json", "-H", "--header",
    "-F", "--form", "-T", "--upload-file", "-o", "--output", "-u", "--user", "-A", "--user-agent",
    "-e", "--referer", "-b", "--cookie", "-w", "--write-out", "-x", "--proxy", "--url",
})


# Body flags: curl turns a request with one into a POST unless a verb flag or `-G` says otherwise.
# `-d` may carry its value attached (`-d@f`), and `-F`/`-T` only stand alone or in a cluster, since a
# PowerShell `-Timeout` or `-Force` must not read as one.
_BODY_FLAGS = frozenset({"-d", "--data", "--data-raw", "--data-binary", "--data-urlencode", "--json",
                         "-F", "--form", "-T", "--upload-file"})
_BODY_FLAG_RE = re.compile(r"^-[sSkLiIvfgjOZ#]*(?:[FT]$|d(?![A-Za-z]))")


def _request_words(command: str, pos: int):
    """The shell words of the curl request whose URL word sits at `pos`: its statement, cut at
    `--next`, as dicts (see _statement_words). None when the scan cannot read it: unbalanced
    quotes, a URL that is not a word of its own (inside a quoted command, header or payload), a
    substitution in the URL's word, or one loose in the request."""
    bounds = _statement_bounds(command)
    if bounds is None:
        return None
    span = next(((s, e) for s, e in bounds if s <= pos <= e), None)
    if span is None:
        return None
    words = _statement_words(command[span[0]:span[1]])
    if words is None:
        return None
    rel = pos - span[0]
    idx = next((k for k, w in enumerate(words) if w["start"] <= rel < w["end"]), None)
    if idx is None:
        return None
    url = words[idx]
    if url["subst"] or any(ch.isspace() or ch in "${`" for ch in url["text"]):
        return None
    lo = max((k + 1 for k in range(idx) if words[k]["text"] in _NEXT_REQUEST), default=0)
    hi = next((k for k in range(idx + 1, len(words)) if words[k]["text"] in _NEXT_REQUEST), len(words))
    request = words[lo:hi]
    if any(w["loose"] for w in request):
        return None
    return request


def _request_flags(request: list):
    """(verb, has_body, is_get) of a curl or Invoke-RestMethod request: the last verb flag, whether a
    body flag appears, and whether `-G` turns the body into a query. A flag's value (`-H '-X'`) is
    data, even when it looks like a flag."""
    verb, has_body, is_get, k = None, False, False, 0
    while k < len(request):
        text = request[k]["text"]
        flag = _CURL_VERB_RE.match(text)
        if text in _BODY_FLAGS or _BODY_FLAG_RE.match(text):
            has_body = True
            k += text in _CURL_VALUE_FLAGS
        elif text in _CURL_VALUE_FLAGS:
            k += 1  # its value is data, even when it looks like `-XPUT`
        elif flag or text.lower() in ("--request", "-method"):
            value = flag.group("v") if flag else ""
            if not value:
                k += 1
                value = request[k]["text"] if k < len(request) else ""
            verb = value
        elif text.lower().startswith("-method:"):
            verb = text[len("-method:"):]
        elif text in ("-G", "--get"):
            is_get = True
        k += 1
    return verb, has_body, is_get


def bulk_is_not_a_post(command: str, pos: int) -> bool:
    """Whether the `/stories/bulk` URL at `pos` is an explicit PUT, PATCH, DELETE or GET, which
    makes it a bulk update or delete. The verb is the last verb flag in the URL's own request:
    its statement, cut at `--next`, with the flag before or after the URL, as curl reads it.
    Quoted text and `#` comments name no verb. Anything the scan cannot read reads as a possible
    POST and stays gated (see _request_words), and so does a verb that is not a literal."""
    request = _request_words(command, pos)
    if request is None:
        return False
    verb = _request_flags(request)[0]
    return verb is not None and verb.upper() in _NON_POST_VERBS


def request_posts(command: str, pos: int) -> bool:
    """Whether the request whose URL word sits at `pos` POSTs, read from shell words so a quoted or
    escaped flag (`'-X' POST`, `-X "POST"`) counts: a literal POST verb, or a body flag (`-d`,
    `--json`, `-F`, `-T`...) with no other verb and no `-G`. False when the scan cannot read it;
    the caller's regexes over the raw text cover that."""
    request = _request_words(command, pos)
    if request is None:
        return False
    verb, has_body, is_get = _request_flags(request)
    if verb is not None:
        return verb.upper() == "POST"
    return has_body and not is_get


# kickoff.py subcommands that file or rewrite a story's text through the script's own POST/PUT, so
# the command string names no Shortcut URL for the REST matchers to see.
_KICKOFF_WRITES = ("create", "describe")
# A call of the script's own functions from python: `kickoff.cmd_create(a)`, an import of one
# (`from kickoff import cmd_create as c`), `getattr(kickoff, 'cmd_create')` and `kickoff.main(['create'...])`.
# A bare `kickoff.cmd_create` counts only when a call, argument separator or bracket follows, so a
# search that quotes the name (`rg "kickoff.cmd_describe"`) is not a run.
_KICKOFF_CALL_RE = re.compile(
    r"\bkickoff\.cmd_(?:create|describe)\b(?=\s*[(,;)\]}])"
    r"|\bcmd_(?:create|describe)\s*\("
    r"|\bfrom\s+kickoff\s+import\b[^\n;]*\bcmd_(?:create|describe)\b"
    r"""|\bgetattr\s*\(\s*kickoff\s*,\s*\\*["']cmd_(?:create|describe)\b"""
    r"""|\bkickoff\.main\s*\(\s*\[\s*\\*["'](?:create|describe)\b"""
)
_MAX_KICKOFF_DEPTH = 3
_COMMAND_LINE_FLAGS = frozenset({"-c", "/c", "-command", "-encodedcommand", "eval", "-lc", "-ic"})


def runs_kickoff_write(command: str) -> bool:
    """Whether `command` runs `kickoff.py create` or `kickoff.py describe` (or calls the script's
    cmd_create/cmd_describe from python): the subcommand is the first argument after the script, or
    after a variable that stands for it (`K=.../kickoff.py; python $K create`). A quoted word that
    holds a command line (`bash -c "..."`, a `$(...)`) is read the same way. A statement the scan
    cannot read counts when it names the script and one of the subcommands at all.

    Read twice: as written, and with line continuations joined and every backslash turned into a
    slash, because the word scan drops a backslash as an escape and a Windows path
    (`C:\\x\\kickoff.py`) would lose its file name."""
    command = without_inert_heredoc_bodies(command)
    flat = re.sub(r"[\\`]\r?\n", " ", command).replace("\\", "/")
    return _kickoff_write_reading(command, 0) or (flat != command and _kickoff_write_reading(flat, 0))


def _open_substitutions(text: str) -> str:
    """`text` with its `$(`, `)` and backtick markers blanked, so a command line held in a word is
    scanned as statements instead of as one more substitution word."""
    return re.sub(r"\$\(|[`)]", " ", text)


def _names_kickoff_script(text: str) -> bool:
    """Whether a word with a variable in it can expand to the script's name: the literal pieces left
    once the variables are removed (`${K}off.py` leaves `off.py`) are part of `kickoff.py`. Four
    characters at least, so `$X.py` does not count."""
    base = re.split(r"[\\/]", text.lower())[-1]
    literal = re.sub(r"\$\{[^}]*\}|\$\w+", "", base)
    return "$" in base and len(literal) >= 4 and literal in "kickoff.py"


def _kickoff_write_reading(command: str, depth: int) -> bool:
    if _KICKOFF_CALL_RE.search(command):
        return True
    if "kickoff" not in command.lower() and "$" not in command:
        return False
    bounds = _statement_bounds(command)
    statements = [command[s:e] for s, e in bounds] if bounds is not None else [command]
    for statement in statements:
        words = _statement_words(statement)
        if words is None:
            if re.search(r"kickoff\.py\b.*\b(?:create|describe)\b", statement, re.IGNORECASE | re.DOTALL):
                return True
            continue
        # `Start-Process python -ArgumentList kickoff.py,create` carries the arguments in one comma
        # list, so a space-free word naming the script is read as several.
        texts = []
        for w in words:
            t = w["text"]
            if "," in t and "kickoff" in t.lower() and not re.search(r"\s", t):
                texts.extend(p for p in (x.strip("@'\" ") for x in re.split(r"[,()]", t)) if p)
            else:
                texts.append(t)
        script_at = None
        for k, text in enumerate(texts):
            is_script = re.split(r"[\\/]", text)[-1].lower() == "kickoff.py"
            is_module = text.lower() == "kickoff" and k > 0 and texts[k - 1] == "-m"
            is_variable = text.startswith("$") and (
                "kickoff" in text.lower() or bool(re.search(r"kickoff\.py", command, re.IGNORECASE)))
            is_script = is_script or is_module or is_variable or _names_kickoff_script(text)
            if is_script and script_at is None:
                script_at = k
            if is_script and k + 1 < len(texts) and texts[k + 1] in _KICKOFF_WRITES:
                # `create --help` prints usage and writes nothing.
                if not (k + 2 < len(texts) and texts[k + 2] in ("-h", "--help")):
                    return True
        # `printf 'create\n' | xargs python kickoff.py`: the subcommand reaches the script as an
        # argument from the pipe, so it is named in another word of the command, not after the script.
        if script_at is not None and "xargs" in texts[:script_at] and re.search(r"\b(?:create|describe)\b", command):
            return True
        # A word that is itself a command line: the argument of `-c` / `/c` / `-Command` / `eval`, or a
        # `$(...)` / backtick substitution. A commit message or `--body` that merely names the script is
        # not one, and neither is a `$(cat <<EOF ...)` heredoc that only prints text.
        for k, t in enumerate(texts):
            if depth >= _MAX_KICKOFF_DEPTH or "kickoff" not in t.lower() or not re.search(r"\s", t):
                continue
            is_command_line = (k > 0 and texts[k - 1].lower() in _COMMAND_LINE_FLAGS) or t.startswith(("$(", "`"))
            if is_command_line and not re.match(r"\$\(\s*cat\b", t) and _kickoff_write_reading(_open_substitutions(t), depth + 1):
                return True
    return False


def has_bare_stories_path(command: str, bulk: bool = True) -> bool:
    """Whether `command` names the story-create path, not a story list under a parent resource.
    `bulk=False` leaves `/stories/bulk` out, for a caller that saw no POST: only a POST there
    creates, a PUT or DELETE updates or deletes."""
    return any(
        not _LIST_PARENT_RE.search(command[:m.start()]) and (bulk or not m.group(0).lower().endswith("/bulk"))
        for m in BARE_STORIES_PATH_RE.finditer(command)
    )


def _call_args(command: str, open_idx: int) -> list:
    """Top-level arguments of the call whose `(` sits at `open_idx`, split on commas outside
    nested brackets and quotes. A heuristic reader for one-liners, not a Python parser. A
    string inside a double-quoted `python -c "..."` arrives as backslash-quote pairs; that pair
    is the quote, so apostrophes and commas inside it are plain text."""
    args, cur, depth, quote = [], [], 0, ""
    # Bounded window: a one-liner's call fits in it, and an unclosed `Request(` repeated 40k
    # times would otherwise rescan the whole string once per match.
    i, n = open_idx, min(len(command), open_idx + MAX_CALL_CHARS)
    while i < n:
        c = command[i]
        if quote:
            # Three backslashes then a quote is the script's own escaped quote (`a\"b`) as bash
            # double quotes carry it; it must not read as this string's closing pair.
            if quote.startswith("\\") and command.startswith("\\\\\\\"", i):
                cur.append(command[i:i + 4])
                i += 4
                continue
            if command.startswith(quote, i):
                cur.append(quote)
                i += len(quote)
                quote = ""
                continue
            if c == "\\" and not quote.startswith("\\") and i + 1 < n:
                cur.append(command[i:i + 2])
                i += 2
                continue
            cur.append(c)
        elif c == "\\" and i + 1 < n and command[i + 1] in "\"'":
            quote = command[i:i + 2]
            cur.append(quote)
            i += 2
            continue
        elif c in "\"'":
            quote = c
            cur.append(c)
        elif c in "([{":
            depth += 1
            if depth > 1:
                cur.append(c)
        elif c in ")]}":
            depth -= 1
            if depth <= 0:
                args.append("".join(cur))
                return args
            cur.append(c)
        elif c == "," and depth == 1:
            args.append("".join(cur))
            cur = []
        else:
            cur.append(c)
        i += 1
    args.append("".join(cur))
    return args


def _urllib_sends_data(command: str) -> bool:
    """Whether some `Request(...)` / `urlopen(...)` call is given a body and no literal method
    of its own, which makes urllib POST: `data=...` anywhere after the url, or a second
    positional argument. Decided call by call: a `method='GET'` on one request says nothing
    about the body-carrying request next to it."""
    for k, m in enumerate(_URLLIB_CALL_RE.finditer(command)):
        if k >= MAX_CALLS_SCANNED:
            break
        args = _call_args(command, m.end() - 1)
        # All args, not args[1:]: `Request(method='GET', url=u, data=b)` puts the method first.
        if _METHOD_RE.search(",".join(args)):
            continue
        for pos, arg in enumerate(args[1:], start=1):
            if _DATA_ARG_RE.match(arg):
                return True
            if pos == 1 and arg.strip() and not _KWARG_RE.match(arg) and arg.strip() != "None":
                return True
    return False


_BASH_DQ_ESCAPE_RE = re.compile(r"""\\([\\"$`])""")


def python_write_verbs(command: str) -> set:
    """Upper-case HTTP write verbs (POST, PUT, PATCH, DELETE) the script calls with. A urllib
    request given a body and no method is POST, which is urllib's own default.

    A script inside a double-quoted `python -c "..."` reaches the hook with bash's escapes still
    in it (`\\"` for a quote, `\\\\` for a backslash), which no single quote-aware reader handles
    for every string the script can hold. So the command is read twice, as written and with
    those bash escapes undone, and the verbs of both reads count."""
    verbs = _verbs(command)
    if "\\" in command:
        verbs |= _verbs(_BASH_DQ_ESCAPE_RE.sub(r"\1", command))
    return verbs


def _verbs(command: str) -> set:
    verbs = {m.group(1).upper() for m in _METHOD_RE.finditer(command)}
    verbs |= {m.group(1).upper() for m in _CLIENT_CALL_RE.finditer(command)}
    verbs |= {m.group(1).upper() for m in _REQUEST_CALL_RE.finditer(command)}
    if _urllib_sends_data(command):
        verbs.add("POST")
    verbs.discard("GET")
    return verbs
