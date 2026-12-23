"""PreToolUse hook: block writing file CONTENT through the shell.

Fires on Bash/PowerShell tool calls. Windows PowerShell 5.1 prepends a
UTF-8 BOM to Set-Content/Out-File/redirect output even with -Encoding
utf8, which breaks strict parsers (serde_json, gh secret set, TOML/YAML
readers) and silently mangles non-ASCII bytes. Three incidents on record:
gh secret set (2026-07), taskbar-widgets settings.json (2026-08-05), a
mockup HTML file (2026-08-09). Use the Write tool instead, or
[System.IO.File]::WriteAllText($path, $text) when a script must do it.

Detection is regex-based on the raw command string, not a real shell
parser, so it is deliberately conservative: quoted string content is
masked before redirect operators are matched, to avoid tripping on `>`
inside a string, a comparison, or a JS arrow function. Masking runs under
both bash and PowerShell quote-escape rules and blocks if either flags a
hit; iex/Invoke-Expression is special-cased since it evaluates its masked-
out string argument as real code. The /commit skill's own marker write is
allowlisted explicitly. Fails open on error.

Scratch targets (a temp dir, `.for_bepy/`, cargo scratch/target dirs) are exempt
for redirects, tee and the write cmdlets: they capture a command's output for
the session to read back, never deliverable content (see is_scratch_target for
the exact rules and why laundering through `cp`/`mv` stays blocked). Under the
Bash tool the PowerShell quoting pass is skipped unless the command launches
powershell/pwsh. Both changes came from a week of transcripts (2026-11-18..25):
~600 scratch-log denials and ~50 `>` inside `python -c "..."` strings.

`git show <ref>:<path> > <scratch>` writes git's own blob bytes, not
shell-authored content, so the BOM rationale above never reaches it
(todo 792). Corpus check against 62,270 unique commands harvested from
this machine's transcripts (C:\\tmp\\p2-corpus, 2026-09-04): ~104 unique
commands match a bare git-blob redirect, nearly all diffing a pre-refactor
version into a scratch path outside the repo; zero were a disguised
config/authored-content write. Carved out narrowly below: bare `git show`/
`git cat-file` with no pipes or substitutions, redirecting `>` (never
`>>`) to a path outside the current repo.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

_HOOKS_DIR = Path(__file__).resolve().parent
if str(_HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(_HOOKS_DIR))

try:
    import _hookboot  # retries a shared module another session is mid-way through writing
    from _hooklib import read_payload, deny as _lib_deny, git_repo_root, is_command_position, QUOTED_HEREDOC_BODY_RE
except Exception as e:
    sys.stderr.write(f"[shell-content-write-guard] FATAL: cannot import _hooklib ({e}); blocking to avoid silently disabling this guard.\n")
    sys.exit(2)

# Guard-marker writes are the one sanctioned Set-Content: blocking them would
# lock /commit and /create-pr out of their own PreToolUse gates entirely.
# ".session-markers" covers /commit's session marker, split into its own
# directory from ".commit-marker*" by todo 341 (2026-08-16).
MARKER_HINTS = (".commit-marker", ".pr-marker", ".session-markers")

CONTENT_CMDLET_RE = re.compile(r"\b(Set-Content|Out-File|Add-Content)\b", re.IGNORECASE)
TEE_RE = re.compile(r"\btee\b\s+(?:-a\s+)?(\S+)", re.IGNORECASE)

# todo 956: sed/perl in-place edits go straight to disk with no redirect
# operator at all, so REDIRECT_RE below never sees them; caught separately.
# `sed -i`/`perl -i` are lowercase-only real flags (perl's `-I` is an unrelated
# include-path option, so the `i` below is deliberately NOT re.IGNORECASE).
# GNU's long form is matched on its own; the short-cluster form covers a bare
# `-i`, a glued GNU suffix (`-i.bak`), and perl's very common bundled
# `-pi`/`-npi` order-independent of other single-letter flags. Anchored to a
# token boundary (preceded by start-of-segment or whitespace, a single `-`
# never `--`) so it does not fire inside `--ignore-case`/`--interactive` or a
# filename like `input-independent.txt` that merely contains "-i...".
INPLACE_CMD_RE = re.compile(r"\b(sed|perl)\b", re.IGNORECASE)
INPLACE_LONG_RE = re.compile(r"--in-place(?:=\S+)?(?=\s|$)")
INPLACE_SHORT_RE = re.compile(r"(?:(?<=\s)|^)-(?!-)[a-zA-Z]*i[a-zA-Z]*(?:\.\S+)?(?=\s|$)")
# `ed` has no in-place flag - any scripted invocation (the only kind a
# non-interactive Bash/PowerShell call can make) edits and writes the file
# directly from within the editor, so bare invocation is enough to block.
ED_CMD_RE = re.compile(r"\bed\b", re.IGNORECASE)

# Deliberate decision (todo 956 Approach step 3): unlike the narrow git-blob-
# redirect carve-out above (todo 792, reading immutable already-committed
# bytes), an in-place edit MUTATES whatever file it targets, so there is no
# outside-repo exemption here - a target outside the repo is still a live
# edit through the shell, which is exactly the mechanism the global ban
# covers, not a repo-scoped one.
# `=>`, `->`, `!>`, `<>` are operators, never redirects, regardless of shell dialect
# (Dart/JS arrows, comparisons); `>=` is the trailing-side twin, so a lone `>` right
# before `=` is excluded too (todo 476).
REDIRECT_RE = re.compile(r"(?<![=\-!<])(\d)?(>{1,2})(?!=)(&\d)?\s*(\S*)")

# A quoted-tag heredoc (`<<'TAG'`, `<<"TAG"`, `<<-'TAG'`) passes its body to the
# command's stdin byte-for-byte, no shell interpretation, so it is stripped before
# any other scan runs (todo 476). An unquoted `<<TAG` still expands `$vars`, so it
# stays in scope for the other checks.
def strip_heredocs(command: str) -> str:
    return QUOTED_HEREDOC_BODY_RE.sub("HEREDOC_BODY", command)


NULL_TARGETS = {"$null", "/dev/null", "nul", "null", "", "/dev/stdout", "/dev/stderr", "/dev/tty"}

# Scratch targets: a redirect or write cmdlet whose target is a temp dir or the
# project's `.for_bepy/` scratch folder is capturing a command's output for the
# session to read back, never deliverable content, so the BOM incidents above
# (a secret, a settings file, a mockup that shipped) cannot reach it. A week of
# transcripts (2026-11-18..25) held ~600 of these denials, each one a wasted call
# followed by the same command retried through the Write tool. Anchored at the
# start of the target so `repo/tmp/x` and `x/.for_bepy` lookalikes stay denied;
# `..` segments and substitutions are rejected so a scratch prefix cannot be
# walked out of. A quoted target is masked to QSTR before this runs, so it stays
# denied (the unquoted form is the common one for a log capture).
_SCRATCH_PREFIX = (
    r"(?:[a-z]:|/[a-z])?/tmp/"
    r"|/var/tmp/"
    r"|(?:\$env:temp|\$env:tmp|\$tmp|\$temp|\$tmpdir|\$\{tmpdir\}|%temp%|%tmp%)/"
    r"|(?:[a-z]:|/[a-z])?/users/[^/]+/appdata/local/temp/"
    r"|~/appdata/local/temp/"
    r"|(?:[a-z]:|/[a-z])?/users/[^/]+/cargo-scratch/"
    r"|(?:[a-z]:|/[a-z])?/cargo-target/"
)
SCRATCH_RE = re.compile(r"^(?:" + _SCRATCH_PREFIX + r")")
FOR_BEPY_RE = re.compile(r"(?:^|/)\.for_bepy/")
DOTDOT_RE = re.compile(r"(?:^|/)\.\.(?:/|$)")


def is_scratch_target(raw: str) -> bool:
    t = (raw or "").strip("\"'").replace("\\", "/").lower()
    t = re.sub(r"/{2,}", "/", t)
    if not t or DOTDOT_RE.search(t) or "$(" in t or "`" in t:
        return False
    return bool(SCRATCH_RE.match(t) or FOR_BEPY_RE.search(t))


# Value-taking flags of Out-File/Add-Content/Set-Content, so the positional path
# is not mistaken for the flag's value (`Out-File -Encoding utf8 C:\tmp\x`).
_CMDLET_VALUE_FLAGS = {"-encoding", "-width", "-value", "-inputobject", "-delimiter", "-stream"}
_CMDLET_PATH_FLAGS = {"-filepath", "-path", "-literalpath"}
_CMDLET_END_RE = re.compile(r"[;|\n)]|&&")


def cmdlet_target(masked: str, end_idx: int) -> str:
    """The path argument of the write cmdlet whose name ends at `end_idx`, or
    "" when none is found (which then reads as not-scratch, so it stays denied)."""
    m = _CMDLET_END_RE.search(masked, end_idx)
    tokens = masked[end_idx : m.start() if m else len(masked)].split()
    first_positional = ""
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        low = tok.lower()
        if low in _CMDLET_PATH_FLAGS and i + 1 < len(tokens):
            return tokens[i + 1]
        if low in _CMDLET_VALUE_FLAGS:
            i += 2
            continue
        if not tok.startswith("-") and not first_positional:
            first_positional = tok
        i += 1
    return first_positional


def tee_targets(masked: str, end_idx: int) -> list[str]:
    m = _TEE_SPAN_END_RE.search(masked, end_idx)
    tokens = masked[end_idx : m.start() if m else len(masked)].split()
    targets: list[str] = []
    skip_next = False
    for t in tokens:
        if skip_next:
            # The word after a bare `>`/`<` is that redirect's own target; REDIRECT_RE judges it.
            skip_next = False
            continue
        if _TEE_REDIRECT_TOKEN_RE.match(t):
            skip_next = _TEE_REDIRECT_TOKEN_RE.fullmatch(t) is not None
            continue
        if not t.startswith("-"):
            targets.append(clean_target(t))
    return targets

# A redirect operator glued or not to its target (`2>`, `>`, `>>`, `&>`, `<`, `2>/tmp/x`).
_TEE_REDIRECT_TOKEN_RE = re.compile(r"^(?:\d*(?:>{1,2}|<(?!>))|&>>?|\*>>?)")
# Ends a tee's argument span. The `&` of `2>&1` / `>&2` is part of a descriptor duplication, so it
# stays inside the span (a target after it is still tee's); `&&` and a background `&` end it.
_TEE_SPAN_END_RE = re.compile(r"[|;(){\n]|(?<![<>])&(?!>)")

HERESTRING_RE = re.compile(r"@'.*?'@|@\".*?\"@", re.DOTALL)
# Bash escapes " with \; PowerShell never does (backtick or doubled "" instead). One
# regex masking lets the other dialect's real code hide as "string content", so both
# are checked and either flagging a hit blocks (fail closed).
DQUOTE_RE_BASH = re.compile(r'"(?:[^"\\]|\\.)*"')
DQUOTE_RE_PWSH = re.compile(r'"(?:`.|""|[^"])*"')
SQUOTE_RE = re.compile(r"'[^']*'")
# First word of the whole command: bash/sh/git, or a path ending in commit-pathspec.sh
# (optionally quoted), run directly.
BASH_FAMILY_START_RE = re.compile(
    r"""^\s*(?:(?:bash|sh|git)(?:\.exe)?\s|["']?[^\s"']*commit-pathspec\.sh["']?(?:\s|$))""",
    re.IGNORECASE,
)
# A file-moving verb at command position, optionally behind sudo/xargs/env-style
# wrappers (`sudo cp`, `x | xargs install`), or `git mv` / `git apply`. Anchored on
# command position so `npm install > /tmp/x.log` and `grep -rn install src > /tmp/x`
# keep their scratch exemption: there `install` is an argument, not the verb.
# This guards a habit (a model reaching for `cp` after a scratch capture), not a
# hostile caller: `bash -c 'cp ...'`, `python -c` and `sh` pipes are accepted holes.
MOVE_CMD_RE = re.compile(
    r"(?:^|[;&|({\n]|\b(?:then|do|else)\b)\s*"
    r"(?:(?:(?:sudo|xargs|env|nohup|time|command|exec|nice|timeout|doas|stdbuf|setsid)\s+"
    r"(?:-\S+\s+(?:\{\}\s+)?)*|\w+=\S*\s+))*"
    r"\\?(?:\S*[/\\])?"
    r"(?:git\s+(?:mv|apply)|cp|mv|copy|move|rsync|ln|rename-item|copy-item|move-item|ren|install|dd|tar|"
    r"xcopy|robocopy|ditto|unzip|patch)(?![\w./\\-])",
    re.IGNORECASE,
)
PWSH_LAUNCH_RE = re.compile(r"\b(?:powershell|pwsh)(?:\.exe)?\b", re.IGNORECASE)
IEX_RE = re.compile(r"\b(iex|Invoke-Expression)\b", re.IGNORECASE)

# \S* in REDIRECT_RE/TEE_RE swallows trailing shell separators glued to the
# target (e.g. `/dev/null;`), so they must be trimmed before NULL_TARGETS.
TRAILING_SEP_RE = re.compile(r"[;&|)]+$")


def clean_target(raw: str) -> str:
    return TRAILING_SEP_RE.sub("", (raw or "").strip("\"'"))


# Splits a command into statements the same way COMMAND_START_RE recognizes
# a new command start, so the git-blob-read check only ever inspects the
# statement immediately feeding the redirect, never an earlier one.
STATEMENT_BOUNDARY_RE = re.compile(r"[|;&(){\n]")

# Bare `git show`/`git cat-file -p|blob <ref>:<path>`, nothing else: no `$()`,
# backtick, pipe, or extra redirect in the segment, so nothing but git's own
# blob bytes can reach the target this statement feeds.
GIT_BLOB_READ_RE = re.compile(
    r"^\s*git\s+(?:show|cat-file\s+(?:-p|blob))\b[^|;&$`<>\n]*\s\S+:\S+\s*$"
)


def _statement_before(masked: str, idx: int) -> str:
    bounds = [m.end() for m in STATEMENT_BOUNDARY_RE.finditer(masked[:idx])]
    start = bounds[-1] if bounds else 0
    return masked[start:idx]


def _statement_after(masked: str, idx: int) -> str:
    """The rest of the current statement starting at `idx`, up to the next
    boundary char - the same scoping `_statement_before` gives the git-blob
    carve-out, mirrored forward so an in-place flag is only matched against
    ITS OWN sed/perl invocation, never a later chained command (todo 956)."""
    m = STATEMENT_BOUNDARY_RE.search(masked, idx)
    end = m.start() if m else len(masked)
    return masked[idx:end]


def _has_inplace_flag(segment: str) -> bool:
    return bool(INPLACE_LONG_RE.search(segment) or INPLACE_SHORT_RE.search(segment))


def _repo_root(cwd: str) -> Path | None:
    # todo 910: was its own 5s timeout, diverging from _hooklib's shared 10s
    # with no reason on record. Unified onto git_repo_root/10s; this call
    # only runs behind the rare git-blob-redirect carve-out below.
    root = git_repo_root(cwd)
    if root is None:
        return None
    try:
        return Path(root).resolve()
    except OSError:
        return None


def _target_outside_repo(target: str, cwd: str) -> bool:
    """True only when `target` resolves outside the repo containing `cwd`.
    An unresolvable repo root counts as "not proven outside" (fail closed):
    the carve-out below only fires when this is True.
    """
    repo_root = _repo_root(cwd)
    if repo_root is None:
        return False
    try:
        target_path = Path(target)
        if not target_path.is_absolute():
            target_path = Path(cwd) / target_path
        target_path = target_path.resolve()
    except OSError:
        return False
    return target_path != repo_root and repo_root not in target_path.parents


def is_git_blob_redirect(masked: str, idx: int, fd: str | None, op: str, target: str, cwd: str) -> bool:
    """True when the `>` at `idx` is fed solely by a bare git blob read and
    lands outside the current repo (todo 792). `fd` must be absent (no `2>`
    stderr capture) and `op` a single `>` (never `>>`, which could blend
    blob bytes into an existing file's content).
    """
    if fd or op != ">":
        return False
    if not GIT_BLOB_READ_RE.match(_statement_before(masked, idx)):
        return False
    return _target_outside_repo(target, cwd)


def deny(reason: str) -> None:
    _lib_deny(
        "[shell-content-write-guard] " + reason,
        suffix=(
            " Use the Write tool instead, or "
            "[System.IO.File]::WriteAllText($path, $text) when a script "
            "genuinely must write through the shell."
        ),
    )


def _combined_quote_re(dquote_re: re.Pattern) -> re.Pattern:
    return re.compile(
        "|".join(p.pattern for p in (HERESTRING_RE, dquote_re, SQUOTE_RE)),
        re.DOTALL,
    )


def mask_quoted(command: str, dquote_re: re.Pattern) -> str:
    """Replace quoted/here-string regions with a fixed no-symbol token so
    a `>` or `-` inside string content can never look like an operator,
    while a quoted redirect target still counts as a present token.

    One combined alternation, scanned left to right in a single pass:
    whichever quote character opens first consumes its own matching close
    atomically, so a `"` living inside a single-quoted span (or vice versa)
    can never pair across the other quote type's boundary. Three
    independent sequential passes (todo 845) let an odd quote count inside
    one span pair with a stray quote elsewhere in the command, masking a
    real `>` in between.
    """
    return _combined_quote_re(dquote_re).sub("QSTR", command)


def _has_iex(masked: str) -> bool:
    return any(is_command_position(masked, m.start()) for m in IEX_RE.finditer(masked))


def _moves_files(masked: str) -> bool:
    return MOVE_CMD_RE.search(masked) is not None


def _check_masked(masked: str, cwd: str, redirects: bool = True) -> str | None:
    # A scratch carve-out only holds while nothing in the same command moves a file
    # out of it: `printf ... > /tmp/x && cp /tmp/x MEMORY.md` is the same content
    # write laundered through the scratch dir.
    scratch_ok = not _moves_files(masked)

    def scratch(target: str) -> bool:
        return scratch_ok and is_scratch_target(target)

    for m in CONTENT_CMDLET_RE.finditer(masked):
        if is_command_position(masked, m.start()) and not scratch(cmdlet_target(masked, m.end())):
            return f"PowerShell content-write cmdlet `{m.group(1)}` writes file content through the shell."

    tee = TEE_RE.search(masked)
    if tee and any(
        t.lower() not in NULL_TARGETS and not scratch(t) for t in tee_targets(masked, tee.start(1))
    ):
        return "`tee` writes file content through the shell."

    for m in INPLACE_CMD_RE.finditer(masked):
        if is_command_position(masked, m.start()) and _has_inplace_flag(_statement_after(masked, m.end())):
            return f"`{m.group(1)} -i` (in-place edit) writes file content through the shell."

    for m in ED_CMD_RE.finditer(masked):
        if is_command_position(masked, m.start()):
            return "`ed` edits and writes the file directly through the shell."

    for m in REDIRECT_RE.finditer(masked if redirects else ""):
        fd, op, amp, target = m.groups()
        if amp:
            continue  # fd duplication like 2>&1, not a file write
        target_clean = clean_target(target)
        if target_clean.lower() in NULL_TARGETS or scratch(target_clean):
            continue
        if is_git_blob_redirect(masked, m.start(), fd, op, target_clean, cwd):
            continue
        return f"`{op}` redirect writes file content to `{target_clean or '(quoted target)'}` through the shell."

    return None


def _is_bash_family_invocation(command: str) -> bool:
    """True when the command's first word launches a POSIX-side program
    (bash/sh/git, or the commit-pathspec.sh script directly). Its quoted
    arguments follow bash escaping, where `\\"` is string content."""
    return bool(BASH_FAMILY_START_RE.match(command))


def find_violation(command: str, cwd: str = "", tool_name: str = "") -> str | None:
    lowered = command.lower()
    if any(hint in lowered for hint in MARKER_HINTS):
        return None

    command = strip_heredocs(command)
    masked_bash = mask_quoted(command, DQUOTE_RE_BASH)
    # PowerShell has no backslash escape for `"`, so under its rules the `\"` in
    # `-m "text \"</body>\" more"` closes the span early and exposes the `>`.
    # When a bash-family command also parses with every quote paired under bash
    # rules (no `"` left in the bash-masked text), bash's reading is the real
    # one, so the pwsh pass is skipped. An unpaired quote, or any other first
    # word (echo, powershell, pwsh, ...), keeps the dual pass: that is the
    # `echo "foo\" ; Set-Content x "bar"` shape the pass exists to catch.
    # The PowerShell tool is the exception for everything except redirects: its
    # shell parses the whole line under PowerShell rules whatever the first
    # word is, so `git commit -m "a \" ; Set-Content f x ; echo \""` really
    # runs the Set-Content. Redirects stay skipped there, because that is the
    # `</body>` false-deny shape the skip exists for.
    bash_reading_holds = _is_bash_family_invocation(command) and '"' not in masked_bash
    # The Bash tool's shell is bash, so PowerShell quoting only matters when the
    # command itself launches powershell/pwsh. Without that, the pwsh pass just
    # mis-pairs a `\"` inside `python -c "..."`/`cd x && ...` and exposes a `>` or
    # `<` that is string content (~50 false denials a week). An unnamed tool_name
    # (direct find_violation calls) keeps the dual pass.
    bash_tool_without_pwsh = tool_name == "Bash" and not PWSH_LAUNCH_RE.search(command)
    skip_pwsh = (tool_name != "PowerShell" and bash_reading_holds) or bash_tool_without_pwsh
    masked_pwsh = masked_bash if skip_pwsh else mask_quoted(command, DQUOTE_RE_PWSH)

    # iex/Invoke-Expression evaluates its string argument as real code, so a
    # write cmdlet masked away as "just a string" is actually live. Check
    # the raw, unmasked command instead of trusting either masking here.
    if _has_iex(masked_bash) or _has_iex(masked_pwsh):
        m = CONTENT_CMDLET_RE.search(command)
        if m:
            return (
                f"`{m.group(1)}` appears inside a string passed to iex/"
                "Invoke-Expression, which evaluates it as live code."
            )

    return _check_masked(masked_bash, cwd) or _check_masked(masked_pwsh, cwd, redirects=not bash_reading_holds)


def main() -> None:
    payload = read_payload()
    command = (payload.get("tool_input") or {}).get("command", "") or ""
    if not command.strip():
        sys.exit(0)

    cwd = payload.get("cwd") or ""
    reason = find_violation(command, cwd, payload.get("tool_name") or "")
    if reason:
        deny(reason)
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        sys.stderr.write(f"[shell-content-write-guard] hook error, failing open: {e}\n")
        sys.exit(0)
