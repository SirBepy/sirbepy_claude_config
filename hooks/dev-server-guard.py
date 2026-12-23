"""PreToolUse hook: block a long-lived dev server started raw in Bash/PowerShell.

Fires on every Bash/PowerShell call. Tokenizes the command (same shlex
convention as package-manager-guard.py) and matches a fixed list of
dev-server launch shapes: bare `vite` (including `vite preview`), `next dev`,
`next start`, `npm|pnpm|yarn run dev`, `pnpm|yarn dev`, `flutter run`,
`uvicorn`, `fastify [start]`, and `tauri dev` (any prefix: cargo/npm
run/pnpm/yarn). One-off commands (`npm test`, `npm run build`, `vite build`)
are deliberately not matched - CLAUDE.md's Process Hygiene rule exempts them.

`dart run` is deliberately NOT matched (see todo 883): unlike the shapes
above, `dart run <script>` is a script-name distinction, not a command-shape
one - the same ambiguity `npm run` has for `dev` vs `build`, but with no
fixed script name to key on across projects.

Escape condition: `skills/supervised-run/sv.ps1` never execs the dev command
in the calling shell, it POSTs it to the server_supervisor daemon (sv.ps1:147,
`Invoke-Api $cfg 'POST' '/run' $body`). So any command invoking that script
(any subcommand) is a supervisor management call, never a raw launch, and is
allowed unconditionally before the pattern scan runs.

Incident: 90+ orphan vitest processes once pegged the CPU at 100% and 90C.
`/supervised-run` (SKILL.md) already exists to prevent this; it was prose
only. Fails open on any hook error so a bug here can never block shell work.

todo 908: tokenize_command's ValueError fallback (naive `command.split()`,
no quote awareness) let a quoted `-Note` prose mentioning "next start" read
as two adjacent real tokens once an unrelated apostrophe broke shlex. A
clean shlex parse never needs the second pass below.
"""

import re
import shlex
import sys
from pathlib import Path

_HOOKS_DIR = Path(__file__).resolve().parent
if str(_HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(_HOOKS_DIR))

try:
    import _hookboot  # retries a shared module another session is mid-way through writing
    from _hooklib import read_payload, deny, tokenize_command as tokenize, basename, is_command_position, split_command_segments, split_gate_segments_deep, HERESTRING_BODY_RE, HEREDOC_BODY_RE, substitution_bodies, build_executor_regex
except Exception as e:
    sys.stderr.write(f"[dev-server-guard] FATAL: cannot import _hooklib ({e}); blocking to avoid silently disabling this guard.\n")
    sys.exit(2)

INFO_FLAGS = {"--version", "-v", "-V", "--help", "-h"}


def invokes_supervisor(tokens) -> bool:
    return any(basename(t) == "sv.ps1" for t in tokens)


# Commands whose arguments are text or paths, never a program to launch:
# `grep -n "vite" f` tokenizes to a bare `vite` token that is only a search term.
TEXT_COMMANDS = {
    "grep", "egrep", "fgrep", "rg", "ag", "findstr", "select-string", "sls",
    "echo", "write-output", "write-host", "printf", "cat", "type", "get-content",
    "git", "ls", "dir", "get-childitem", "which", "where", "get-command",
}

# Package managers followed by a verb that names a package as its argument
# (`npm install fastify`, `pip install uvicorn`, `pnpm add -D vite`,
# `npm view vite version`): the server name there is the thing being
# installed or inspected, never a program being launched.
PACKAGE_TOOLS = {
    "npm", "pnpm", "yarn", "bun", "pip", "pip3", "pipx", "uv", "poetry", "cargo", "gem",
}
PACKAGE_VERBS = {
    "install", "i", "add", "remove", "rm", "uninstall", "un", "update", "upgrade",
    "view", "info", "show", "ls", "list", "outdated", "why", "explain", "search",
    "audit", "download", "freeze", "pack",
}

_SEPARATOR_END = (";", "|", "&")


def _norm(token: str) -> str:
    # A PowerShell/shell statement separator glued to the last word (`build;`)
    # is not part of the word: `vite build; cargo ...` must read as `vite build`.
    return token.lower().rstrip("".join(_SEPARATOR_END))


def _is_separator(token: str) -> bool:
    return token.endswith(_SEPARATOR_END) or token in ("&&", "||")


def is_dev_server_command(tokens):
    """Return a short label naming the matched dev-server shape, or None."""
    lc = [_norm(t) for t in tokens]
    bases = [basename(t).rstrip("".join(_SEPARATOR_END)) for t in tokens]
    n = len(lc)
    # One forward pass: the two "is an argument of" facts are carried per statement
    # (reset at a separator token) instead of re-walking the tokens before each one,
    # which made a single huge statement quadratic. A TEXT_COMMANDS word makes every
    # later token of its statement an argument; a package tool followed by a verb makes
    # every token after that verb one.
    after_text_command = False
    after_package_verb = False

    for i in range(n):
        base = bases[i]
        nxt = lc[i + 1] if i + 1 < n else None
        if _is_separator(tokens[i]):
            skip = nxt in INFO_FLAGS or after_text_command or after_package_verb
            after_text_command = after_package_verb = False
        else:
            skip = nxt in INFO_FLAGS or after_text_command or after_package_verb
            if base in TEXT_COMMANDS:
                after_text_command = True
            if (
                i > 0
                and not _is_separator(tokens[i - 1])
                and bases[i - 1] in PACKAGE_TOOLS
                and lc[i] in PACKAGE_VERBS
            ):
                after_package_verb = True
        if skip:
            continue

        if base in ("vite", "vite.cmd") and nxt != "build":
            return "vite"
        if base == "uvicorn":
            return "uvicorn"
        if base == "flutter" and nxt == "run":
            return "flutter run"
        if base == "next" and nxt in ("dev", "start"):
            return f"next {nxt}"
        if base == "fastify" and nxt in (None, "start"):
            return "fastify"
        if base == "tauri" and nxt == "dev":
            return "tauri dev"
        if base in ("npm", "pnpm", "yarn") and nxt == "run" and lc[i + 2:i + 3] == ["dev"]:
            return f"{base} run dev"
        if base in ("pnpm", "yarn") and nxt == "dev":
            return f"{base} dev"

    return None


def _shlex_clean(command: str) -> bool:
    try:
        shlex.split(command, posix=False)
        return True
    except ValueError:
        return False


def _confirmed_at_command_position(command: str, label: str) -> bool:
    """Second pass, only trusted when `_shlex_clean` is False (todo 908):
    does `label`'s own words ("next start", "vite", ...) appear anywhere in
    the RAW command text at command position - start of a statement/pipe
    segment, not deep inside quoted prose?
    """
    pattern = re.compile(r"\b" + r"\s+".join(re.escape(w) for w in label.split()) + r"\b", re.IGNORECASE)
    return any(is_command_position(command, m.start()) for m in pattern.finditer(command))


# A body only runs when something hands it to an interpreter. Without one of these
# words outside the bodies, a heredoc is data (`cat > README.md <<EOF`, `git commit -F - <<EOF`).
_INTERPRETER_RE = re.compile(
    # A program standing where a command word does; a directory or file that merely ends in
    # its name (`git -C ~/repos/php commit`, `docs/perl.md`) is an argument (see build_executor_regex).
    build_executor_regex(
        "bash|sh|zsh|dash|ksh|fish|pwsh|powershell|cmd|iex|invoke-expression|invoke-command|start-process"
        "|scriptblock|eval|source|exec|xargs|ssh|python3?|node|ruby|perl|php|bun|deno"
    ).pattern
    # PowerShell's `& $script` call operator, only as the first word of a statement:
    # `git add .` or `cp -r src .` end in a dot that runs nothing.
    + r"|(?:^|[;|({]|&&|\b(?:then|do|else))[ \t]*&[ \t]+(?=[$(/\w\"'])",
    re.IGNORECASE | re.MULTILINE,
)


# Programs known to treat a heredoc as plain data. A heredoc handed to any OTHER program
# (an interpreter missing from _INTERPRETER_RE, say `lua`) is scanned as a script: unknown
# consumers fail closed, so adding a sink here is the only way a body escapes the scan.
_HEREDOC_DATA_SINKS = {
    "cat", "tee", "git", "gh", "glab", "echo", "printf", "cp", "mv", "sed", "awk", "grep", "egrep",
    "fgrep", "rg", "head", "tail", "wc", "sort", "uniq", "tr", "cut", "diff", "cmp", "patch", "jq",
    "curl", "wget", "base64", "xxd", "openssl", "less", "more", "read", "done", "mail", "sendmail",
    "psql", "mysql", "sqlite3", "set-content", "add-content", "out-file", "write-output", "write-host",
    "tee-object", "clip", "pbcopy",
}
# Words that only prefix the real program on an opener line.
_OPENER_PREFIX_WORDS = {
    "sudo", "doas", "env", "time", "nohup", "nice", "command", "builtin", "exec", "!",
    "if", "while", "until", "then", "do", "else", "elif",
}


def _heredoc_consumer(prefix: str) -> str:
    """Bare lower-case name of the program a heredoc opener hands its body to:
    the first real word of the last statement before `<<` on the opener line."""
    # An fd redirect (`2>&1`, `&>f`) holds an `&` that is not a statement separator.
    prefix = re.sub(r"\d*>&\d*-?|&>>?", " ", prefix)
    statement = re.split(r"\$\(|&&|\|\||[|;&(`{]", prefix)[-1]
    saw_prefix = False
    for word in statement.split():
        is_assignment = "=" in word.split("/")[0]
        if word.startswith("-") and saw_prefix:
            # A wrapper's flag may carry its own argument (`sudo -u git lua`), so the next word
            # cannot be trusted to be the program: report an unknown consumer.
            return "?"
        if is_assignment or word in _OPENER_PREFIX_WORDS:
            saw_prefix = saw_prefix or word in _OPENER_PREFIX_WORDS
            continue
        if word.startswith("-"):
            continue
        return re.split(r"[\\/]", word.strip("\"'"))[-1].lower().removesuffix(".exe")
    return ""


def _unlisted_heredoc_consumer(command: str) -> bool:
    """True when a heredoc body is handed to a program that is not a known data sink."""
    for m in HEREDOC_BODY_RE.finditer(command):
        prefix = command[command.rfind("\n", 0, m.start()) + 1:m.start()]
        if _heredoc_consumer(prefix) not in _HEREDOC_DATA_SINKS:
            return True
    return False


def _statements(command: str) -> list[str]:
    """Every statement to check, including `bash -c "..."` arguments and command
    substitutions. split_command_segments drops heredoc and here-string bodies,
    but a body fed to `bash`, `sh`, `iex` or a variable that is later
    `Invoke-Expression`d is a script that runs, so when the command names an
    interpreter outside its bodies, the gate split (which keeps heredoc bodies)
    and the body of each here-string are scanned as well."""
    # The opener line (`<<'EOF' | bash`) stays: that is where the interpreter shows up.
    outside_bodies = HERESTRING_BODY_RE.sub("", HEREDOC_BODY_RE.sub(lambda m: m.group(0).split("\n", 1)[0], command))
    if not _INTERPRETER_RE.search(outside_bodies) and not _unlisted_heredoc_consumer(command):
        statements = split_gate_segments_deep(HERESTRING_BODY_RE.sub("", HEREDOC_BODY_RE.sub("", command)))
        statements += split_command_segments(command)
        # An unquoted heredoc still expands `$(...)` and backticks, which run whatever interpreter is absent.
        for m in HEREDOC_BODY_RE.finditer(command):
            if not re.match(r"<<-?[ \t]*['\"]", m.group(0)):
                for body in substitution_bodies(m.group(0).split("\n", 1)[1]):
                    statements += split_gate_segments_deep(body)
        return list(dict.fromkeys(statements)) or [command]
    statements = list(split_gate_segments_deep(command))
    for m in HERESTRING_BODY_RE.finditer(command):
        statements += split_gate_segments_deep(m.group(0).split("\n", 1)[1].rsplit("\n", 1)[0])
    statements += split_command_segments(command)
    return list(dict.fromkeys(statements)) or [command]


def main() -> None:
    payload = read_payload()
    command = (payload.get("tool_input") or {}).get("command", "") or ""
    if not command.strip():
        sys.exit(0)

    tokens = tokenize(command)
    if not tokens:
        sys.exit(0)

    if invokes_supervisor(tokens):
        sys.exit(0)

    # Per statement: a newline is not a token separator, so `npm install\nvite`
    # would otherwise read as one install statement with `vite` as its argument.
    matched = None
    # A backslash or backtick after whitespace, right before the newline, continues
    # the statement. Without the space it ends a Windows path (`ls C:\proj\`), and
    # PowerShell then starts a new statement on the next line.
    # Both readings are scanned and either one may deny: a continuation glued to
    # the last word (`npm run dev\`) only reads right when joined, a path ending
    # in a backslash only reads right when not.
    joined = re.sub(r"(?<=\s)[\\`]\r?\n", " ", command)
    glued = re.sub(r"[\\`]\r?\n", " ", command)
    for variant in dict.fromkeys((joined, glued)):
        for segment in _statements(variant):
            matched = is_dev_server_command(tokenize(segment))
            if matched:
                break
        if matched:
            break
    if matched and not _shlex_clean(command) and not _confirmed_at_command_position(command, matched):
        matched = None
    if matched:
        deny(
            "[dev-server-guard] \"%s\" looks like a long-lived dev server started "
            "directly in the shell (matched: %s). Route it through /supervised-run "
            "instead of running it raw - a raw launch has no supervisor tracking it "
            "and can leak an orphan process."
            % (command.strip(), matched)
        )

    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        sys.stderr.write(f"[dev-server-guard] hook error, failing open: {e}\n")
        sys.exit(0)
