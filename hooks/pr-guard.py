"""PreToolUse hook: block raw `gh pr create` / `gh pr edit` outside /create-pr.

Fires on every Bash/PowerShell call. Detects a mutating `gh pr` subcommand via
token-aware parsing (not string search), so `gh pr view`, `gh pr list`, and
similar read-only calls always pass through untouched. The /create-pr skill
writes a uniquely-suffixed marker file (`.pr-marker-<suffix>`) immediately
before each real `gh pr create`/`gh pr edit` call; this hook only lets the
call through if at least one fresh matching marker exists, then deletes
exactly the oldest fresh one - this way two concurrent sessions each get
their own marker and can't consume each other's. Fails open on any hook
error so a bug here can never permanently wedge every PR in every repo.

`gh pr comment` / `gh pr review` are deliberately NOT gated here - they are
/code-review --comment's own mechanism for posting inline review comments,
a separate workflow from /create-pr's body tiering/anti-bloat/preview gate
that this todo targets, so blocking them would break that skill for no
bypass-prevention benefit.

Override: set CLAUDE_PR_HOOK_BYPASS=1 in this session's environment
(settings.json "env", or exported before launching claude) to bypass if
/create-pr is broken - an inline prefix on the command itself does not reach
this hook.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

_HOOKS_DIR = Path(__file__).resolve().parent
if str(_HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(_HOOKS_DIR))

try:
    import _hookboot  # retries a shared module another session is mid-way through writing
    from _hooklib import read_payload, deny, consume_fresh_marker, FRESHNESS_SECONDS, is_program, shell_word_variants, command_word
except Exception as e:
    sys.stderr.write(f"[pr-guard] FATAL: cannot import _hooklib ({e}); blocking to avoid silently disabling this guard.\n")
    sys.exit(2)

MARKER_DIR = _HOOKS_DIR
MARKER_GLOB = ".pr-marker*"
OVERRIDE_ENV = "CLAUDE_PR_HOOK_BYPASS"
# Must be set in this session's environment (settings.json "env", or exported
# before launching claude); an inline `VAR=1 <cmd>` prefix never reaches this
# hook, since PreToolUse reads the command string before any shell parses it.
MUTATING_ACTIONS = {"create", "edit"}

# Every GitHub account the dev pushes under; gh-account-switch.sh picks one per
# repo remote, so an edit can arrive authenticated as any of them.
OWNER_LOGINS = {"josipmuzic", "JosipMuzicZirtue", "JosipMuzicFibo", "SirBepy"}

# Flags that consume a separate following token as their value, e.g.
# `gh --repo owner/name pr create ...`.
VALUE_FLAGS = {"-R", "--repo", "--hostname"}

# Separate tokens shell_word_variants leaves between two statements.
_STATEMENT_OPERATORS = {";", "&", "&&", "|", "||", ")"}

# A redirect word (`2>&1`, `>out`, `<`, `&>log`) and the bare operator whose file is the next word.
_REDIRECT_WORD_RE = re.compile(r"^(?:\d*[<>]|&>)")
_BARE_REDIRECT_RE = re.compile(r"(?:\d*(?:>>?|<{1,3})|&>>?)")


def gh_pr_action(command: str) -> tuple[str, str | None] | None:
    """Return `(action, target)` if `command` invokes `gh pr <action>`, else None.

    Token-based: walks past global flags (skipping their values for flags
    like -R) to find "pr", then past pr's own flags to find the action word,
    so quoted text or paths containing "pr create" never match. `target` is
    the positional after the action (PR number/URL/branch), None if absent.
    """
    # A chained call must not hide a stricter one: `create` always needs a marker, an
    # `edit` of the dev's own PR does not, so `gh pr edit 5; gh pr create` reports the
    # create. Then the first mutating call, then the first call of any kind.
    actions = _all_pr_actions(command)
    if actions is None:
        return None
    for wanted in (lambda a: a[0] == "create", lambda a: a[0] in MUTATING_ACTIONS, lambda a: True):
        for action in actions:
            if wanted(action):
                return action
    return None


def _all_pr_actions(command: str) -> list[tuple[str, str | None]] | None:
    """Every `(action, target)` of a `gh pr` call in `command`, over every word
    split, or None when no reading tokenizes."""
    try:
        # Both readings of an unquoted backslash: `C:\gh\gh.exe` keeps it (posix
        # shlex ate it, so the program no longer read as gh), bash's `cre\ate`
        # drops it. Also joins `gh \<newline>pr create`.
        variants = shell_word_variants(command)
    except ValueError:
        # Unbalanced quotes etc. - can't safely tokenize; don't block on a guess.
        return None
    return [a for tokens in variants for a in _pr_actions(tokens)]


# `gh pr edit` flags that consume the next word, so `--milestone 3 99` reads 99 as the
# target and not 3. A flag missing here is read as a switch and its value becomes a
# target, which only makes the ownership check stricter.
_EDIT_VALUE_FLAGS = {
    "-t", "--title", "-b", "--body", "-F", "--body-file", "-m", "--milestone", "-B", "--base",
    "--add-label", "--remove-label", "--add-assignee", "--remove-assignee",
    "--add-reviewer", "--remove-reviewer", "--add-project", "--remove-project",
    "-R", "--repo",
}


def _glued_repo(tok: str) -> str | None:
    """The repo named by a one-word repo flag: `--repo=o/r` or the short `-Ro/r`."""
    if tok.startswith("--repo="):
        return tok.split("=", 1)[1]
    if tok.startswith("-R") and not tok.startswith("--") and len(tok) > 2:
        return tok[2:]
    return None


def _edit_operands(operands: list[str]) -> tuple[list[str], str | None]:
    """`(targets, repo)` of a `gh pr edit` operand list: every word that is not a flag
    or a flag's value, and the `-R`/`--repo` value if one is given."""
    targets: list[str] = []
    repo = None
    i = 0
    while i < len(operands):
        tok = operands[i]
        if _glued_repo(tok):
            repo = _glued_repo(tok)
        elif tok.startswith("-"):
            if tok in _EDIT_VALUE_FLAGS and i + 1 < len(operands):
                if tok in ("-R", "--repo"):
                    repo = operands[i + 1]
                i += 1
        elif _REDIRECT_WORD_RE.match(tok):
            # shell_word_variants leaves a redirect as ordinary words; it is never a PR target.
            if _BARE_REDIRECT_RE.fullmatch(tok):
                i += 1  # the word after a bare `>` / `<` is the redirect's file
        else:
            targets.append(tok)
        i += 1
    return targets, repo


def edit_calls(command: str) -> list[tuple[str | None, str | None]]:
    """`(target, repo)` of every `gh pr edit` target in `command`, deduplicated in
    order; a call with no target contributes `(None, repo)`, the current branch's PR.
    Each one must be the dev's own PR for the marker-less edit path to apply."""
    try:
        variants = shell_word_variants(command)
    except ValueError:
        return []
    calls: list[tuple[str | None, str | None]] = []
    for tokens in variants:
        for action, operands, outer_repo in _pr_calls(tokens):
            if action != "edit":
                continue
            targets, repo = _edit_operands(operands)
            for target in targets or [None]:
                call = (target, repo or outer_repo)
                if call not in calls:
                    calls.append(call)
    return calls


def _pr_actions(tokens: list[str]):
    """Every `(action, target)` of a `gh pr` call in `tokens`, in order."""
    for action, operands, _repo in _pr_calls(tokens):
        if action == "edit":
            targets, _ = _edit_operands(operands)
            yield action, (targets[0] if targets else None)
        else:
            yield action, (operands[0] if operands and not operands[0].startswith("-") else None)


def _pr_calls(tokens: list[str]):
    """Every `(action, operands, repo)` of a `gh pr` call in `tokens`, in order:
    `operands` are the words after the action up to the end of the statement, `repo`
    the `-R`/`--repo` value given before the action."""
    for i, tok in enumerate(tokens):
        if not is_program(command_word(tok), "gh"):
            continue
        repo = None
        j = i + 1
        while j < len(tokens) and tokens[j].startswith("-"):
            if tokens[j] in VALUE_FLAGS and "=" not in tokens[j]:
                if tokens[j] in ("-R", "--repo") and j + 1 < len(tokens):
                    repo = tokens[j + 1]
                j += 2
            else:
                repo = _glued_repo(tokens[j]) or repo
                j += 1
        if j < len(tokens) and command_word(tokens[j]) == "pr":
            k = j + 1
            while k < len(tokens) and tokens[k].startswith("-"):
                # `-R` is persistent on `gh pr`, so `gh pr -R o/r create` takes a value too.
                if tokens[k] in VALUE_FLAGS and "=" not in tokens[k]:
                    if tokens[k] in ("-R", "--repo") and k + 1 < len(tokens):
                        repo = tokens[k + 1]
                    k += 2
                else:
                    repo = _glued_repo(tokens[k]) or repo
                    k += 1
            if k < len(tokens):
                action = command_word(tokens[k])
                # A statement terminator after the action ends the call: what follows is another command.
                rest = tokens[k + 1:]
                end = next((n for n, t in enumerate(rest) if t in _STATEMENT_OPERATORS), len(rest))
                operands = [] if action != tokens[k] else rest[:end]
                yield action, operands, repo


def cd_target(command: str) -> str | None:
    """Return the path from a leading `cd <path>` in `command`, if any."""
    try:
        tokens = shell_word_variants(command)[0]
    except ValueError:
        return None
    for i, tok in enumerate(tokens):
        if tok == "cd" and i + 1 < len(tokens) and not tokens[i + 1].startswith("-"):
            return tokens[i + 1]
    return None


def pr_is_owned(target: str | None, cwd: str | None, command: str, repo: str | None = None) -> bool:
    """True when the PR `target` names was opened by one of OWNER_LOGINS.

    Editing the dev's own PR (retitle, add a Fixes line, fix a sentence a
    reviewer flagged) is not what /create-pr's body gate exists to police.
    Anything unprovable - lookup fails, no auth, someone else's PR - is False,
    so the marker requirement still applies.
    """
    # gh ships as a shim CreateProcess won't find on PATH alone, and the payload
    # does not always carry cwd, so resolve both rather than assuming either.
    gh = shutil.which("gh") or shutil.which("gh.exe")
    if not gh:
        return False
    args = [gh, "pr", "view", "--json", "author", "--jq", ".author.login"]
    if target:
        args.insert(3, target)
    if repo:
        # The PR lives in the repo the command names, not the one the cwd is in.
        args += ["--repo", repo]
    for candidate in (cwd, cd_target(command), os.getcwd()):
        if not candidate or not os.path.isdir(candidate):
            continue
        try:
            out = subprocess.run(
                args, cwd=candidate, capture_output=True, text=True, timeout=20
            )
        except Exception:
            continue
        if out.returncode == 0 and out.stdout.strip() in OWNER_LOGINS:
            return True
    return False


def main() -> None:
    payload = read_payload()
    command = (payload.get("tool_input") or {}).get("command", "") or ""

    parsed = gh_pr_action(command)
    action, target = parsed if parsed else (None, None)
    if action not in MUTATING_ACTIONS:
        sys.exit(0)

    if os.environ.get(OVERRIDE_ENV):
        sys.exit(0)

    # Marker check first: it is a local mtime read, while pr_is_owned() spends up
    # to 20s per candidate cwd on a `gh pr view`. A /create-pr edit already has a
    # marker, so the common path must never pay that.
    if consume_fresh_marker(MARKER_DIR, MARKER_GLOB, FRESHNESS_SECONDS):
        sys.exit(0)

    # `gh pr edit 5; gh pr edit 99` is one call: owning the first PR must not cover the second.
    if action == "edit" and all(
        pr_is_owned(t, payload.get("cwd"), command, repo=r) for t, r in (edit_calls(command) or [(target, None)])
    ):
        sys.exit(0)

    deny(
        f"[pr-guard] Raw `gh pr {action}` is blocked. Use the /create-pr "
        "skill instead - it writes the authorisation marker this hook "
        f"checks, after its tiering/anti-bloat rules and preview/approval "
        f"gate. If /create-pr itself is broken, set {OVERRIDE_ENV}=1 in this "
        f"session's environment (settings.json \"env\", or exported before "
        f"launching claude) - an inline prefix on the command itself does not "
        f"reach this hook."
    )


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        sys.stderr.write(f"[pr-guard] hook error, failing open: {e}\n")
        sys.exit(0)
