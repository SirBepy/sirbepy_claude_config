"""`kickoff.py` call detection for outbound-verify-guard.py (todo 1410 split).

`skills/zng-kickoff/scripts/kickoff.py comment|describe|create` posts a --body-file (and `create` a
--title) to Shortcut with a token the script reads itself, so the command carries no URL. This module
reads the shell words of a command (including strings a shell runs, variables standing for the script
and `$(...)` spans) and returns an `Outbound` for the gated calls; the guard owns the verdict tally
and `main()`. A subcommand in neither KICKOFF_PROSE_COMMANDS nor KICKOFF_PROSE_FREE_COMMANDS that is
run is gated, so a new subcommand cannot pass ungated by being forgotten.
"""

from __future__ import annotations

import re
from pathlib import Path

from _hooklib import basename
from _outbound_verify_common import MSYS_DRIVE_RE, SEPARATORS, Outbound, Unverifiable, flag_values, read_file, split_tokens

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
