"""The shell-command parser the guard hooks share: quote- and continuation-aware word and
segment splitting, heredoc and here-string handling, wrapper-body extraction (`bash -c`, `pwsh
-Command`, `eval`, `$(...)`) and display-segment masking.

Split out of _hooklib.py so that file keeps the guard scaffolding (payload I/O, deny/ask, markers,
transcripts) and this one holds only pure string functions with no I/O. _hooklib re-exports every
name here, so `from _hooklib import split_command_segments` keeps working. Like _hooklib it is
imported through the guards' loud try/except and retried by _hookboot, and its last statement is a
completion sentinel: a half-written copy must never let a guard run on a partial parser.
"""

# PEP 604 (`str | None`) is evaluated at import on Python 3.9, which is all macOS ships.
from __future__ import annotations

import re
import shlex


def basename(tok: str) -> str:
    """Last path segment of `tok`, case-folded. The rstrip handles a
    trailing slash ("foo/" -> "foo", not "") - dev-server-guard's two call
    sites already lower() the result too, so folding case here is a no-op
    for them, not a behaviour change.
    """
    return re.split(r"[\\/]", tok.rstrip("\\/"))[-1].lower()


def strip_quotes(tok: str) -> str:
    if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ("\"", "'"):
        return tok[1:-1]
    return tok


_LINE_CONTINUATION_RE = re.compile(r"[\\`]\r?\n[ \t]*")


def join_line_continuations(command: str) -> str:
    """Join bash `\\<newline>` and PowerShell `<backtick><newline>` continuations
    into one space, so `git \\<newline>commit` reads as `git commit`. Joining can
    only merge words, never hide one. That is the PowerShell reading; bash removes
    `\\<newline>` with no space, so `gi\\<newline>t` is `git` there (see
    `join_bash_continuations`, which shell_word_variants also tries)."""
    return _LINE_CONTINUATION_RE.sub(" ", command)


_BASH_CONTINUATION_RE = re.compile(r"\\\r?\n")


def join_bash_continuations(command: str) -> str:
    """`command` with each bash `\\<newline>` removed outright, as bash does: the
    letters either side of it fuse into one word, and the next line's leading
    whitespace stays."""
    return _BASH_CONTINUATION_RE.sub("", command)


def split_shell_words(command: str) -> list[str]:
    """shlex.split(posix=True) that keeps the backslashes of an unquoted Windows
    path (`C:\\Git\\git.exe`, `.\\git.exe`), which plain posix mode eats, and
    joins line continuations first. A backslash before whitespace or a quote
    stays an escape, and quoted text is untouched. Raises ValueError on an
    unbalanced quote, like shlex."""
    command = join_line_continuations(command)
    out: list[str] = []
    quote = None
    i = 0
    while i < len(command):
        ch = command[i]
        if quote:
            out.append(ch)
            if quote == '"' and ch == "\\" and command[i + 1:i + 2] in ('"', "\\"):
                out.append(command[i + 1])
                i += 1
            elif ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
            out.append(ch)
        elif ch == "\\" and command[i + 1:i + 2] and not command[i + 1].isspace() and command[i + 1] not in "\"'":
            out.append("\\\\")
        else:
            out.append(ch)
        i += 1
    return shlex.split("".join(out), posix=True)


def _space_operators(command: str, honor_escapes: bool) -> str:
    """Put spaces around every unquoted `;`, `&&`, `||`, `&`, `|`, `(` and `)`, so
    `cd x&&git commit` and `echo a;git push` split into the words a shell runs
    (shlex keeps them glued into `x&&git`). Quoted text is left alone. With
    `honor_escapes` a backslash makes the next character a literal (bash: `\\;`
    and `\\'` are text); without it a backslash is plain text (PowerShell:
    `cd C:\\repo\\;git commit` ends the path and starts a statement)."""
    out: list[str] = []
    quote = None
    i = 0
    while i < len(command):
        ch = command[i]
        if quote:
            out.append(ch)
            if quote == '"' and ch == "\\" and command[i + 1:i + 2] in ('"', "\\"):
                out.append(command[i + 1])
                i += 1
            elif ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
            out.append(ch)
        elif honor_escapes and ch == "\\" and i + 1 < len(command):
            out.append(ch + command[i + 1])
            i += 1
        elif ch in ";&|()":
            run = ch
            if ch in "&|":
                while command[i + 1:i + 2] == ch:
                    run += ch
                    i += 1
            out.append(f" {run} ")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def shell_word_variants(command: str) -> list[list[str]]:
    """Every plausible word split of `command`: the backslash-keeping one
    (`C:\\Git\\git.exe`) and the bash one (`g\\it` is `git`, `\\commit` is
    `commit`). The two disagree only on an unquoted backslash, and a guard
    cannot know whether the command runs in bash or PowerShell, so it checks
    both, with operators spaced under both escape readings too (an ambiguous
    command is read as the stricter one). Raises ValueError only when no
    reading parses. A bash `\\<newline>` inside a word fuses the letters (`gi\\<newline>t`
    is `git`) while the space-joined reading above keeps them apart, so the
    command is also read with the continuations removed outright."""
    variants: list[list[str]] = []
    texts = [command]
    bash_joined = join_bash_continuations(command)
    if bash_joined != command:
        texts.append(bash_joined)
    for text in texts:
        for honor_escapes in (False, True):
            spaced = _space_operators(text, honor_escapes)
            for split in (split_shell_words, lambda c: shlex.split(join_line_continuations(c), posix=True)):
                try:
                    words = split(spaced)
                except ValueError:
                    continue
                if words not in variants:
                    variants.append(words)
    if not variants:
        raise ValueError("unbalanced quotes")
    return variants


def command_word(tok: str) -> str:
    """`tok` without a leading subshell or substitution opener (`(git`, `$(git`,
    a backtick, `x=` before a backtick) and without a statement terminator or
    closing backtick glued to its end (`commit;`, `push&&echo`, `commit|cat`,
    `` push` ``), which shlex keeps inside the word. Use it where a
    token is compared with a program or subcommand name."""
    return re.split(r"[;&|)`]", re.sub(r"^\w+=(?=`)", "", tok).lstrip("(`$"))[0]


def flatten_tokens(tokens: list[str]) -> list[str]:
    """PowerShell `-ArgumentList "a","b","c"` collapses to one shlex token
    when there's no whitespace between the commas; split those back apart.
    """
    out: list[str] = []
    for tok in tokens:
        for piece in tok.split(","):
            piece = strip_quotes(piece.strip())
            if piece:
                out.append(piece)
    return out


def tokenize_segment(segment: str) -> list[str]:
    """Shell-tokenize one chain-split segment (todo 893), for the two HARD
    BLOCK guards (dev-backend-guard, flutter-workdir-guard). Unlike
    tokenize_command, the ValueError fallback must never be an empty list:
    both callers skip a segment outright when it has no tokens, so an empty
    result on unbalanced quotes would smuggle a blocked command straight
    past the hard-block check it exists to enforce. flutter-workdir-guard
    returned [] here before this fix; dev-backend-guard's whitespace-split
    behaviour is the one both guards now share.
    """
    try:
        return flatten_tokens(shlex.split(segment, posix=False))
    except ValueError:
        return segment.split()


# A heredoc (quoted or bare tag) or a PowerShell here-string body is data, not commands.
# The quoted-tag-only variant serves shell-content-write-guard.py: an unquoted body still
# expands $vars, so that guard keeps it in scope. One template, so a fix lands in both.
# Only `<<-` lets the closing tag line be indented; under plain `<<` an indented tag is body text.
_HEREDOC_TEMPLATE = r"<<(-)?[ \t]*({quote})(\w+)\2[^\n]*\n(?:.*?\n)??(?(1)[ \t]*)\3[ \t]*(?=\n|$)"
HEREDOC_BODY_RE = re.compile(_HEREDOC_TEMPLATE.format(quote="['\"]?"), re.DOTALL)
QUOTED_HEREDOC_BODY_RE = re.compile(_HEREDOC_TEMPLATE.format(quote="['\"]"), re.DOTALL)
HERESTRING_BODY_RE = re.compile(r"@(['\"])\r?\n.*?\r?\n\1@", re.DOTALL)


def split_command_segments(command: str) -> list[str]:
    """Statements and pipeline segments of a shell command, split on ; | & and
    newlines that sit outside quotes, with heredoc and here-string bodies
    dropped first so text inside them never reads as a command.

    There is no backslash or backtick escape handling (PowerShell reads
    "C:\\dir\\" as a closed string), so quotes still open at the end mean the
    scan desynced, e.g. on `echo "a\\" b"; fvm flutter build`. The text then
    falls back to the plain split, which over-splits instead of hiding the
    command after the quote."""
    text = HERESTRING_BODY_RE.sub("", HEREDOC_BODY_RE.sub("", command))
    segments, buf, quote = [], [], None
    for ch in text:
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
            buf.append(ch)
        elif ch in ";|&\n":
            segments.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    if quote:
        return [s for s in re.split(r"[;|&\n]", text) if s.strip()]
    segments.append("".join(buf))
    return [s for s in segments if s.strip()]


# The separators the gate guards have always split on: `&&`, `||`, `;`, newline
# and `|`. A lone `&` is deliberately not one, so `2>&1` stays inside its segment.
_GATE_CHAIN_SPLIT_RE = re.compile(r"&&|\|\||;|\n|\|")


def _split_gate_reading(command: str, honor_escapes: bool) -> list[str]:
    """One reading of split_gate_segments. With `honor_escapes` a backslash
    makes the next character a literal (bash: `\\"` and `\\;` are text, inside
    double quotes too); without it a backslash is plain text (PowerShell reads
    "C:\\dir\\" as a closed string). Quotes still open at the end mean the scan
    desynced, so that reading falls back to the plain split."""
    segments, buf, quote, i = [], [], None, 0
    while i < len(command):
        ch = command[i]
        if honor_escapes and ch == "\\" and quote != "'" and i + 1 < len(command):
            buf.append(ch + command[i + 1])
            i += 2
            continue
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
            buf.append(ch)
        elif ch in ";|\n":
            segments.append("".join(buf))
            buf = []
        elif ch == "&" and command[i + 1:i + 2] == "&":
            segments.append("".join(buf))
            buf = []
            i += 1
        else:
            buf.append(ch)
        i += 1
    if quote:
        return [s for s in _GATE_CHAIN_SPLIT_RE.split(command) if s.strip()]
    segments.append("".join(buf))
    return [s for s in segments if s.strip()]


def _gate_readings(command: str) -> list[list[str]]:
    """The statement splits of both escape readings, one entry when they agree."""
    command = command or ""
    plain = _split_gate_reading(command, False)
    escaped = _split_gate_reading(command, True)
    return [plain] if plain == escaped else [plain, escaped]


def split_gate_segments(command: str) -> list[str]:
    """Statements and pipeline segments for the fail-closed gate guards: split
    on `&&`, `||`, `;`, newline and `|` that sit outside single or double
    quotes, so a pattern like grep "a|b" or a commit message holding "x; y"
    stays one segment.

    Unlike split_command_segments, heredoc bodies are kept (a body piped into
    `bash` is executed, so a gate must still see it), and a lone `&` is not a
    separator. A guard cannot know whether the command runs in bash or
    PowerShell, and the two disagree about a backslash before a quote
    (`echo \\"; git stash pop; echo \\"` is three bash statements and one
    PowerShell string), so the command is split under both readings and the
    result is every segment either reading produced. Quotes still open at the
    end of a reading mean its scan desynced (a stray apostrophe in a heredoc
    body), so that reading falls back to the plain split, which over-splits
    and therefore over-gates rather than hiding a later command."""
    readings = _gate_readings(command)
    out = list(readings[0])
    for segment in readings[1] if len(readings) > 1 else ():
        if segment not in out:
            out.append(segment)
    return out


# A real shell's `-c`/`-Command` argument is itself a command line.
SHELL_WRAPPER_NAMES = {"bash", "sh", "zsh", "dash", "ksh", "pwsh", "powershell", "cmd"}
# Shells that are not Bash: a command line they run is not read by Bash's PATH.
NON_BASH_SHELL_NAMES = {"pwsh", "powershell", "cmd"}
# `-c`, a combined short flag ending in c (`-lc`, `-ec`), every PowerShell
# abbreviation of -Command, and cmd's /c and /k.
_INLINE_FLAG_RE = re.compile(
    r"(?:-(?:(?=[a-z]{1,8}$)[a-z]*c[a-z]*|co(?:m(?:m(?:a(?:n(?:d)?)?)?)?)?)|/[ck])", re.IGNORECASE
)
_EVAL_NAMES = {"eval", "iex", "invoke-expression"}
# What may stand before an eval at command position: a call operator, a wrapper
# command, or a shell keyword that starts a compound-command body.
_EVAL_PREFIX_NAMES = {
    "&", "sudo", "command", "builtin", "exec", "env", "nohup", "time", "!",
    "then", "do", "else", "elif", "if", "while", "until", "",
}
_NESTING_LIMIT = 8


def _unquote_body(tok: str) -> str:
    """The text a quoted shell argument holds; a double-quoted one has its
    `\\"` escapes undone so a nested quote does not end the body early."""
    if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in "\"'":
        inner = tok[1:-1]
        return inner.replace('\\"', '"') if tok[0] == '"' else inner
    return tok


def wrapper_command_bodies(segment: str) -> list[tuple[str, bool]]:
    """(body, runs_outside_bash) for each command line `segment` hands to
    another interpreter: the argument of `bash -c`, `sh -lc`, `bash -ec`,
    `pwsh -Command`, `cmd /c`, and the text `eval`, `iex` or `Invoke-Expression`
    runs at command position. A PowerShell or cmd body is every word after the
    flag, a Bash body is the one word after it."""
    try:
        words = shlex.split(segment, posix=False)
    except ValueError:
        words = segment.split()
    out: list[tuple[str, bool]] = []
    for i, word in enumerate(words):
        name = basename(word).removesuffix(".exe").lstrip("({")
        if name in _EVAL_NAMES and i + 1 < len(words) and all(
            basename(w).removesuffix(".exe").lstrip("({") in _EVAL_PREFIX_NAMES or _ASSIGNMENT_RE.match(w)
            for w in words[:i]
        ):
            out.append((" ".join(_unquote_body(w) for w in words[i + 1:]), False))
            continue
        if i == 0 or i + 1 >= len(words) or not _INLINE_FLAG_RE.fullmatch(word):
            continue
        shells = [n for n in (basename(w).removesuffix(".exe") for w in words[:i]) if n in SHELL_WRAPPER_NAMES]
        if not shells:
            continue
        foreign = shells[-1] in NON_BASH_SHELL_NAMES
        rest = words[i + 1:]
        out.append((" ".join(_unquote_body(w) for w in rest) if foreign else _unquote_body(rest[0]), foreign))
    return out


def substitution_bodies(text: str) -> list[str]:
    """The text inside each `$( ... )` and backtick pair that sits outside
    single quotes. Both shells run it even inside double quotes, where the
    quote-aware splits keep it hidden in one token. An unclosed `$(` runs to the
    end of the text; nested ones are found when the caller rescans a body."""
    text = _drop_quoted_heredoc_bodies(text)
    bodies: list[str] = []
    quote = None
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch == "\\" and quote != "'":
            i += 2  # an escaped backtick or `$` is text
            continue
        if quote == "'":
            if ch == "'":
                quote = None
        elif ch == "'" and quote is None:
            quote = ch
        elif ch == '"':
            quote = None if quote == '"' else '"'
        elif ch == "$" and text[i + 1:i + 2] == "(":
            depth, j, inner = 1, i + 2, None
            while j < n and depth:
                c = text[j]
                if c == "\\" and inner != "'":
                    j += 2
                    continue
                if inner:
                    inner = None if c == inner else inner
                elif c in "\"'":
                    inner = c
                else:
                    depth += (c == "(") - (c == ")")
                j += 1
            bodies.append(text[i + 2:j - 1 if depth == 0 else j])
            i = j
            continue
        elif ch == "`":
            end = text.find("`", i + 1)
            end = n if end < 0 else end
            bodies.append(text[i + 1:end])
            i = end
        i += 1
    return [b for b in bodies if b.strip()]


# A heredoc opener line that names an interpreter (`bash <<'EOF'`, `cat <<'EOF' | sh`)
# hands the body to it as a script, so the body's own `$(...)` and backticks are
# commands even though the heredoc tag is quoted.
_EXECUTOR_NAMES = "bash|sh|zsh|dash|ksh|fish|pwsh|powershell|cmd|python3?|node|ruby|perl|php|bun|deno|ssh|source|xargs|eval"


def build_executor_regex(names: str = _EXECUTOR_NAMES) -> re.Pattern:
    """Regex for a program in `names` (alternation) standing where a command
    word does: at a statement start (line start, after `| ; & ( { [` or a
    backtick, or after `then`/`do`/`else`), or after a wrapper such as `sudo -u x`
    or `env`, with an optional path (`/bin/bash`, `C:\\Windows\\System32\\cmd.exe`),
    quote or `VAR=value` before it. A directory or file that merely ends in the
    name (`git -C ~/repos/php commit`, `docs/perl.md`, `s.sh`) is an argument, not
    the program. Also matches the dot-source command (`. /dev/stdin <<EOF`) at
    a statement start."""
    # After a wrapper only flags (`-u root`, `--user root`, `-n 5`), durations and VAR=value are skipped,
    # never a bare word, so `sudo git -C /x/node commit` leaves `git` unskipped and `node` is not at
    # command position. A long flag's separate argument is skipped only for the flags known to take
    # one: skipping any `--flag word` pair would let `sudo --preserve-env git -C /x/node` read the
    # directory as a program. A wrapper with a positional argument (flock FILE, chroot ROOT) has its
    # own branch; `command` skips only `-p`, so `command -v node` still names a program without running it.
    # then/do/else open a statement only right after a separator or line start, so `-m 'fix: do node'`
    # in a quoted message is prose.
    long_arg_flags = (
        r"--(?:user|group|chdir|chroot|host|prompt|role|type|other-user|login-class|close-from"
        r"|command-timeout|signal|kill-after|adjustment|userspec)"
    )
    # Short flags that take a separate argument, per wrapper: `sudo -n git -C /x/node` must not read
    # `-n git` as a flag pair, while `sudo -u root bash` and `timeout -s KILL 10 bash` must.
    wrapper_arg_flags = (
        ("sudo|doas", "ugCDRTphU"), ("env", "uCS"), ("timeout", "sk"), ("nice", "n"), ("ionice", "cnp"),
        ("stdbuf", "ioe"), ("time", "fo"), ("xargs", "nIPLdaEs"), ("exec", "a"), ("wsl", "du"),
        ("su|nohup|setsid|busybox", ""),
    )

    def wrapper_branch(wrapper_names: str, arg_flags: str) -> str:
        pairs = (r"-[" + arg_flags + r"]\s+\S+|" if arg_flags else "") + long_arg_flags + r"\s+\S+|"
        return (
            r"\b(?:" + wrapper_names + r")(?:\.exe)?\s+"
            r"(?:(?:" + pairs + r"-\S+|\d+(?:\.\d+)?[smhd]?|\w+=\S*)\s+){0,6}"
        )

    start = (
        r"(?:^|[|;&({\[`!]|(?:^|[;&|({])[ \t]*(?:then|do|else)\b|"
        + "|".join(wrapper_branch(n, f) for n, f in wrapper_arg_flags)
        + r"|\bsu(?:\.exe)?\s+(?:(?:-[^c\s]\S*|\w+)\s+){0,3}-c\s+"
        r"|\bcommand\s+(?:-p\s+)?"
        # The flag alternatives of flock are mutually exclusive and chroot's repeat is bounded:
        # overlapping unbounded alternatives backtrack exponentially on a long run of flags.
        r"|\bflock\s+(?:-[wE]\s+\S+\s+|-[^wE\s]\S*\s+|-[wE]\S+\s+)*\S+\s+"
        r"|\bchroot\s+(?:-\S+\s+|" + long_arg_flags + r"\s+\S+\s+){0,6}\S+\s+)"
    )
    return re.compile(
        start + r"[ \t]*(?:\w+=\S*[ \t]+)*[\"']?(?:[^\s|;&()`\"']*[/\\])?(?:" + names + r")(?:\.exe)?[\"']?(?![\w.:/\\-])"
        r"|(?:^|[|;&({`]|(?:^|[;&|({])[ \t]*(?:then|do|else)\b)[ \t]*\.[ \t]",
        re.IGNORECASE | re.MULTILINE,
    )


_HEREDOC_EXECUTOR_RE = build_executor_regex()


def _literal_heredoc_matches(text: str):
    """Matches of quoted-tag heredocs (`<<'EOF'`) whose opener line names no
    interpreter. The shell expands nothing in such a body, so a backtick code
    span or `$(` there is prose, not a command."""
    for m in QUOTED_HEREDOC_BODY_RE.finditer(text):
        opener = text[text.rfind("\n", 0, m.start()) + 1:m.start()] + m.group(0).split("\n", 1)[0]
        if not _HEREDOC_EXECUTOR_RE.search(opener):
            yield m


def _drop_quoted_heredoc_bodies(text: str) -> str:
    """`text` with the body of each literal heredoc removed."""
    out, cursor = [], 0
    for m in _literal_heredoc_matches(text):
        whole = m.group(0)
        out.append(text[cursor:m.start()] + whole.split("\n", 1)[0] + "\n" + whole.rsplit("\n", 1)[-1])
        cursor = m.end()
    return "".join(out) + text[cursor:]


def _quoted_heredoc_body_lines(command: str) -> set[str]:
    lines: set[str] = set()
    for m in _literal_heredoc_matches(command):
        lines.update(line.strip() for line in m.group(0).split("\n")[1:-1])
    return lines


def nested_command_bodies(segment: str, literal: bool = False) -> list[str]:
    """Every command line `segment` runs inside itself: wrapper bodies
    (`bash -c "..."`, `eval "..."`) and command substitutions. `literal` marks a
    segment that is a line of a quoted heredoc body, where nothing expands, so
    only the wrapper bodies (which a body piped into a shell would run) count."""
    bodies = [b for b, _foreign in wrapper_command_bodies(segment)]
    return bodies if literal else bodies + substitution_bodies(segment)


def split_gate_segments_deep(command: str, depth: int = 0) -> list[str]:
    """split_gate_segments plus, after each segment, the statements of every
    command line nested in it (up to _NESTING_LIMIT levels). For gates that must
    see `bash -c "echo a; git stash pop"` and `echo "$(git stash pop)"`, which
    the quote-aware split keeps as one opaque segment. Nested statements run in
    their own subshell, so callers that track a working directory across
    segments should walk nested_command_bodies themselves."""
    out: list[str] = []
    literal_lines = _quoted_heredoc_body_lines(command)
    for segment in split_gate_segments(command):
        out.append(segment)
        if depth < _NESTING_LIMIT:
            for body in nested_command_bodies(segment, segment.strip() in literal_lines):
                out.extend(split_gate_segments_deep(body, depth + 1))
    return out


def with_wrapper_bodies(
    segments: list[str], depth: int = 0, skip_non_bash: bool = False, splitter=None
) -> list[str]:
    """`segments` plus, after each segment that runs a shell with `-c` or
    `-Command`, the statements of that quoted argument (nested wrappers up to
    three deep). The quote-aware splits keep such an argument as one token, so
    without this a command inside `bash -c "..."` is invisible. `skip_non_bash`
    leaves out the bodies of PowerShell and cmd wrappers, for a check that is
    only about what Bash itself will run. `splitter` splits a body into
    statements (default: split_command_segments)."""
    splitter = splitter or split_command_segments
    out = []
    for segment in segments:
        out.append(segment)
        if depth >= 3:
            continue
        for body, foreign in wrapper_command_bodies(segment):
            if foreign and skip_non_bash:
                continue
            out.extend(with_wrapper_bodies(splitter(body), depth + 1, skip_non_bash, splitter))
    return out


# Commands that only print or search the text they are given. A request spelled
# out in their quoted arguments is prose, not a request: `echo "curl -X POST <url>"`.
# This is a deny-list on purpose: anything not named here keeps being read as a
# command that may send a request (a launcher, a script, a quoted exe path).
_DISPLAY_COMMANDS = {
    "echo", "printf", "write-host", "write-output", "write-warning", "write-verbose",
    "write-information", "write-error", "grep", "egrep", "fgrep", "select-string", "sls", "findstr",
}
# Not `rg` (--pre runs a command) and not `git grep` (-O runs a pager command).
_DISPLAY_GIT_SUBCOMMANDS = {"commit", "log", "tag", "notes", "show", "diff", "blame"}
_ASSIGNMENT_RE = re.compile(r"^[A-Za-z_]\w*=")


def _quoted_mask(text: str) -> tuple[list[bool], bool]:
    """(mask, balanced): True for characters inside a single- or double-quoted
    span. No escape handling (PowerShell reads "C:\\dir\\" as a closed string),
    so a quote still open at the end means the mask cannot be trusted."""
    mask, quote = [False] * len(text), None
    for i, ch in enumerate(text):
        if quote:
            mask[i] = True
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
            mask[i] = True
    return mask, quote is None


def _command_words(segment: str) -> list[str]:
    """Whitespace words of a statement without a leading call operator or
    `VAR=value` assignments, i.e. starting at the command itself."""
    words = segment.split()
    while words and (words[0] == "&" or _ASSIGNMENT_RE.match(words[0])):
        words.pop(0)
    return words


# The lookahead keeps `>&1.sh` or `>/dev/null.sh` (real file targets) from reading as harmless.
_HARMLESS_REDIRECT_RE = re.compile(r"\d*>&\d(?=\s|$)|\d*>>?\s*(?:/dev/null|\$null)(?=\s|$)")


def _is_display_segment(segment: str) -> bool:
    mask, balanced = _quoted_mask(segment)
    # Unpaired quotes mean the read cannot be trusted; a command substitution runs.
    if not balanced or "$(" in segment or "`" in segment:
        return False
    # Outside quotes, `&` (background), parentheses (a PowerShell subexpression
    # runs), and redirects (a script file written now and run later) all mean the
    # statement does more than print; only a redirect to the null device or an fd is harmless.
    bare = _HARMLESS_REDIRECT_RE.sub(" ", "".join(" " if m else c for c, m in zip(segment, mask)))
    if any(c in bare for c in "&()<>"):
        return False
    words = _command_words(segment)
    if not words:
        return False
    first = basename(words[0]).removesuffix(".exe")
    if first in _DISPLAY_COMMANDS:
        return True
    if first != "git":
        return False
    rest, i = words[1:], 0
    while i < len(rest) and rest[i].startswith("-"):
        i += 2 if rest[i] in ("-C", "-c") else 1
    return i < len(rest) and rest[i] in _DISPLAY_GIT_SUBCOMMANDS


def without_display_segments(command: str) -> str:
    """`command` with the statements that only print or search text removed, so
    a request named in `echo "curl -X POST <url> -d x"` or a commit message is
    not mistaken for one. Anything else stays. A display statement whose output
    is piped onward (`echo "..." | bash`, `| sudo bash`, `| % { iex $_ }`) stays
    too: the next stage may execute it, and no list of executors is complete."""
    # Under the two backslash readings the statements differ (`echo \"; curl ...; echo \"` is
    # one PowerShell string and three bash statements), so nothing can be called display-only.
    readings = _gate_readings(command)
    if len(readings) > 1:
        return command
    out, cursor, stripped = [], 0, False
    for segment in readings[0]:
        start = command.find(segment, cursor)
        if start < 0:
            return command  # cannot place the statement, so strip nothing
        end = start + len(segment)
        # The pipe may sit after a line break or a continuation backslash.
        after = command[end:].lstrip(" \t\r\n\\")
        piped = after.startswith("|") and not after.startswith("||")
        # A line that continues the previous one (`curl ... \` then `echo -d x`) is an argument, not a statement.
        continued = command[:start].rstrip(" \t\r\n").endswith(("\\", "`"))
        if not (piped or continued) and _is_display_segment(segment):
            # Blank the statement in place so every other statement keeps its
            # separators and line continuations (`curl <url> \` then `-d x`).
            out.append(command[cursor:start] + " " * len(segment))
            stripped = True
        else:
            out.append(command[cursor:end])
        cursor = end
    return "".join(out) + command[cursor:] if stripped else command


# Keep this the LAST statement; _hookboot retries a module that imports without it.
_SHELLPARSE_COMPLETE = True
