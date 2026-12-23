"""PreToolUse gate: block `git push` in any repo until HEAD carries a pushable
marker from `push-gate.py mark`.

The marker is written after /commit's Pre-push gate (/code-check, then /e2e or
its "no suite" note), or after Joe says yes to pushing past a red or impossible
check. The reason text is self-attested, but `mark` also reads this session's
own transcript and refuses unless /test and /e2e (plus /flutter-e2e in a
Flutter repo) were loaded through the Skill tool since the last push that went
through; "e2e: no suite" in the reason waives the e2e half, and
`--skip-skill-check "<dev's approval>"` is the explicit escape. A transcript
that cannot be found or read only warns.

Keyed by HEAD sha, so any new commit needs a fresh pass. `git push` detection
is push-read-gate.py's own, loaded by path so the two gates never disagree
about what counts as a push.

Target-repo resolution (todo 1044) walks the command the same way
is_git_push_invocation does, since a naive "first `-C` in the command" or
"payload cwd always" both have a real bypass:
- `git -C <cleared> status && git push` must NOT inherit the first git
  call's `-C` - real git scopes `-C` to its own invocation only, so the
  gate now reads `-C` off the invocation that reaches `push`, never an
  earlier, unrelated one.
- `cd <cleared> && git push` must NOT be checked against the pre-`cd` payload
  cwd - a `cd`/Set-Location segment earlier in the same command pins the
  effective cwd for every segment after it, mirroring
  git-workdir-guard.py's own `pinned_cd` (same bypass, same fix shape).

Fails open on any hook error: a bug here must never block every push.

CLI, for skills and scripts:
  python push-gate.py mark [path] --reason "..." [--skip-skill-check "..."]
                                                   records HEAD as pushable
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

_HOOKS_DIR = Path(__file__).resolve().parent
if str(_HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(_HOOKS_DIR))

MARKER_DIR = _HOOKS_DIR / ".push-ok"
GIT_TIMEOUT_SECONDS = 10

try:
    import _hookboot  # retries a shared module another session is mid-way through writing
    from _hooklib import read_payload, deny, git_repo_root, git_common_dir, strip_quotes, split_gate_segments, is_program
except Exception as e:
    sys.stderr.write(f"[push-gate] hook error, failing open: cannot import helpers ({e})\n")
    sys.exit(0)

VALUE_FLAGS = {
    "-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path",
    "--config-env", "--super-prefix", "--attr-source",
}
CD_WORDS = {"cd", "cd.", "chdir", "pushd", "sl", "set-location", "push-location"}
UNPLACEABLE_GIT_TOKEN_RE = re.compile(r"^(?:--(?:git-dir|work-tree|super-prefix)(?:=|$)|GIT_(?:DIR|WORK_TREE)=)", re.IGNORECASE)
PIPE_OR_BACKGROUND_RE = re.compile(r"(?<!\|)\|(?!\|)|(?<!&)&(?!&)")
GIT_ENV_RE = re.compile(r"GIT_(?:DIR|WORK_TREE)\b", re.IGNORECASE)
ABS_PATH_RE = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\|/[^/\s])")


def _load_push_detector():
    spec = importlib.util.spec_from_file_location("push_read_gate", _HOOKS_DIR / "push-read-gate.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.is_git_push_invocation


def _tokenize_segment(segment: str) -> list[str]:
    try:
        return [strip_quotes(t) for t in shlex.split(segment, posix=False)]
    except ValueError:
        return []


def _pinned_cd(tokens: list[str]) -> str | None:
    """Absolute path of a cd/Set-Location/Push-Location in this segment, if
    any - scans the 3 tokens after the cd-word so a flag in between (e.g.
    `Set-Location -Path X`) doesn't hide the value. Mirrors
    git-workdir-guard.py's pinned_cd exactly; duplicated rather than imported
    since that file is a sibling guard, not a shared library."""
    for i, tok in enumerate(tokens):
        if tok.lower() not in CD_WORDS:
            continue
        for cand in tokens[i + 1 : i + 4]:
            if ABS_PATH_RE.match(cand):
                return cand
    return None


def _git_push_dash_c(tokens: list[str]) -> tuple[bool, str | None]:
    is_push, dash_c, _args = _git_push_walk(tokens)
    return is_push, dash_c


def _git_push_walk(tokens: list[str]) -> tuple[bool, str | None, list[str]]:
    """(is_push, dash_c_value, push_args) for one segment's tokens: walks past
    global git flags the same way is_git_push_invocation does, but also
    remembers a `-C` value seen along the way - and only returns it when THIS
    walk's git invocation reaches `push`, so an earlier, unrelated
    `git -C X status` in the same chained command is never mistaken for the
    push's own `-C`. push_args are the tokens after `push`."""
    for i, tok in enumerate(tokens):
        if not is_program(tok, "git"):
            continue
        j = i + 1
        dash_c = None
        while j < len(tokens) and tokens[j].startswith("-"):
            if tokens[j] == "-C" and j + 1 < len(tokens):
                dash_c = strip_quotes(tokens[j + 1])
                j += 2
            elif tokens[j] in VALUE_FLAGS and "=" not in tokens[j]:
                j += 2
            else:
                j += 1
        if j < len(tokens) and tokens[j] == "push":
            return True, dash_c, tokens[j + 1 :]
    return False, None, []


# Flags that leave a delete-only push delete-only. Anything else (--all,
# --mirror, --tags, --follow-tags, an unknown or abbreviated long flag) makes
# the push undecidable here, so it stays gated. Single-dash clusters are
# checked char by char against SHORT_FLAG_CHARS.
SAFE_LONG_FLAGS = {
    "--delete", "--force", "--force-with-lease", "--force-if-includes", "--dry-run",
    "--quiet", "--verbose", "--no-verify", "--verify", "--progress", "--no-progress",
    "--porcelain", "--atomic", "--thin", "--no-thin", "--set-upstream",
}
SAFE_LONG_FLAG_PREFIXES = ("--force-with-lease=", "--force-if-includes=", "--repo=")
VALUE_LONG_FLAGS = {"--repo", "--push-option", "--receive-pack", "--exec"}
SHORT_FLAG_CHARS = set("dfnqvu46")
REDIRECT_RE = re.compile(r"^\d*[<>]")
PUSH_WORD_RE = re.compile(r"\bpush\b", re.IGNORECASE)
PLAIN_REF_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._/@-]*$")


def is_delete_only(args: list[str]) -> bool:
    """True only when the push args (tokens after `push`) delete remote refs
    and send nothing else: `--delete`/`-d` with plain branch names, or
    refspecs that all start with `:`. Fails closed: any unknown flag, mixed
    refspec, force-with-refspec or missing refspec returns False."""
    delete_flag = False
    has_repo_flag = False
    positionals: list[str] = []
    i = 0
    while i < len(args):
        tok = args[i]
        i += 1
        if REDIRECT_RE.match(tok):
            continue
        if tok.startswith("--"):
            name = tok.split("=", 1)[0]
            if tok == "--delete":
                delete_flag = True
            elif name == "--repo":
                has_repo_flag = True
                if "=" not in tok:
                    i += 1
            elif name in VALUE_LONG_FLAGS:
                if "=" not in tok:
                    i += 1
            elif tok not in SAFE_LONG_FLAGS and not tok.startswith(SAFE_LONG_FLAG_PREFIXES):
                return False
        elif tok.startswith("-") and len(tok) > 1:
            if not set(tok[1:]) <= SHORT_FLAG_CHARS:
                return False
            if "d" in tok[1:]:
                delete_flag = True
        else:
            positionals.append(tok)
    refspecs = positionals if has_repo_flag else positionals[1:]
    if not refspecs:
        return False
    if delete_flag:
        return all(PLAIN_REF_RE.match(r) for r in refspecs)
    return all(r.startswith(":") and PLAIN_REF_RE.match(r[1:]) for r in refspecs)


def all_pushes_delete_only(command: str) -> bool:
    """True when every `git push` in `command` is delete-only. The segment walk
    must account for every `push` word in the command, so a push it can't see
    (a `$(...)` subshell, a quoted nested command) keeps the command gated.
    A stray `push` word elsewhere only over-gates, which is the safe side."""
    pushes = []
    for segment in split_gate_segments(command):
        is_push, _dash_c, args = _git_push_walk(_tokenize_segment(segment))
        if is_push:
            pushes.append(args)
    if not pushes or len(pushes) != len(PUSH_WORD_RE.findall(command)):
        return False
    return all(is_delete_only(args) for args in pushes)


def is_dry_run(args: list[str]) -> bool:
    """True when the push args (tokens after `push`) carry `--dry-run` or a short cluster with
    `n` (`-n`, `-nv`), so the push sends nothing. A value flag's operand is skipped, so
    `--push-option -n` is a server option and not a dry run."""
    i = 0
    while i < len(args):
        tok = args[i]
        i += 1
        if tok == "--dry-run":
            return True
        if tok.startswith("--"):
            if tok.split("=", 1)[0] in VALUE_LONG_FLAGS and "=" not in tok:
                i += 1
        elif tok.startswith("-") and len(tok) > 1 and set(tok[1:]) <= SHORT_FLAG_CHARS and "n" in tok[1:]:
            return True
        elif tok == "-o":
            i += 1
    return False


def all_pushes_upload_nothing(command: str) -> bool:
    """True when every `git push` in `command` is delete-only or a dry run, with the same
    accounting as all_pushes_delete_only: a `push` word the segment walk cannot see keeps
    the command a real push."""
    pushes = []
    for segment in split_gate_segments(command):
        is_push, _dash_c, args = _git_push_walk(_tokenize_segment(segment))
        if is_push:
            pushes.append(args)
    if not pushes or len(pushes) != len(PUSH_WORD_RE.findall(command)):
        return False
    return all(is_delete_only(args) or is_dry_run(args) for args in pushes)


def git_dash_c_path(command: str) -> str | None:
    """The `-C <path>` attached to the specific `git ... push` invocation in
    `command`, if any - never an earlier, unrelated `git -C` call in the same
    chained command. posix=False keeps Windows backslashes intact."""
    for segment in split_gate_segments(command):
        tokens = _tokenize_segment(segment)
        is_push, dash_c = _git_push_dash_c(tokens)
        if is_push:
            return dash_c
    return None


def resolve_push_target(command: str, payload_cwd: str) -> str:
    """The effective repo path for the `git push` in `command`: that push
    invocation's own `-C`, else the path pinned by a `cd`/Set-Location
    segment earlier in the same command, else the shell's live cwd."""
    effective_cwd = payload_cwd or "."
    for segment in split_gate_segments(command):
        tokens = _tokenize_segment(segment)
        if not tokens:
            continue
        is_push, dash_c = _git_push_dash_c(tokens)
        if is_push:
            return dash_c or effective_cwd
        cd_pin = _pinned_cd(tokens)
        if cd_pin:
            effective_cwd = cd_pin
    return effective_cwd


def push_targets(command: str, payload_cwd: str) -> list:
    """The effective path of EVERY `git push` in `command`, in order, with the same -C and cd
    handling as resolve_push_target. None marks a push whose directory cannot be placed: no cwd
    recorded, a cd to a non-absolute path, or several `-C` flags. An empty list means a push word
    the walk cannot see."""
    effective_cwd: str | None = payload_cwd or None
    targets: list[str | None] = []
    for segment in split_gate_segments(command):
        tokens = _tokenize_segment(segment)
        if not tokens:
            continue
        is_push, dash_c = _git_push_dash_c(tokens)
        if is_push:
            # --git-dir/--work-tree and GIT_DIR=/GIT_WORK_TREE= point git at a repo the cwd does not name.
            if tokens.count("-C") > 1 or any(UNPLACEABLE_GIT_TOKEN_RE.match(t) for t in tokens):
                targets.append(None)
            elif dash_c and ABS_PATH_RE.match(dash_c):
                targets.append(dash_c)
            elif dash_c:
                targets.append(os.path.join(effective_cwd, dash_c) if effective_cwd else None)
            else:
                targets.append(effective_cwd)
            continue
        # popd/Pop-Location restore a directory this walk never recorded, so the cwd becomes unknown.
        if any(t.lower() in CD_WORDS or t.lower() in ("popd", "pop-location") for t in tokens):
            effective_cwd = _pinned_cd(tokens)
    return targets


def _same_repo(a: str, b: str) -> bool:
    """True when two repo paths are the same repo: the same worktree, or two worktrees of one
    repository (they push to the same remote, so a push from either is a push of this repo)."""
    if os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b)):
        return True
    common_a, common_b = git_common_dir(a), git_common_dir(b)
    return bool(common_a and common_b and os.path.normcase(os.path.realpath(common_a)) == os.path.normcase(os.path.realpath(common_b)))


def pushes_into_repo(command: str, payload_cwd: str, root) -> bool:
    """True unless every push in `command` provably goes into a different repo than `root`.
    Fails closed: a push whose repo cannot be resolved, a subshell or backtick the cd tracking
    cannot scope, a command whose pushes the walk cannot place, or any error counts as a push
    into `root` (it only costs a skill reload)."""
    try:
        # A subshell, a pipeline or background `&` runs a cd in another process, and GIT_DIR set in an
        # earlier segment or `$env:GIT_*` redirects git: none of those can be scoped to one push.
        if not root or "(" in command or "`" in command or PIPE_OR_BACKGROUND_RE.search(command) or GIT_ENV_RE.search(command):
            return True
        targets = push_targets(command, payload_cwd)
        if not targets or len(targets) != len(PUSH_WORD_RE.findall(command)):
            return True
        for target in targets:
            target_root = git_repo_root(target) if target else None
            if not target_root or _same_repo(target_root, str(root)):
                return True
        return False
    except Exception:
        return True


def head_sha(path) -> str | None:
    try:
        proc = subprocess.run(
            ["git", "-C", str(path), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout.strip() or None


def is_pushable(sha: str) -> bool:
    return bool(sha) and (MARKER_DIR / sha).exists()


def mark_pushable(path, reason: str, note: str = "") -> str:
    sha = head_sha(path)
    if not sha:
        raise SystemExit(f"ERROR: {path} has no HEAD commit to mark")
    MARKER_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
    suffix = f" [{note}]" if note else ""
    (MARKER_DIR / sha).write_text(f"{stamp} {reason}{suffix}\n", encoding="utf-8")
    return sha


# --- skill-load evidence for `mark` ------------------------------------------
# `--reason` is free text Claude writes itself, so on 2026-10-13 a session ran
# the checks by hand, never loaded /test or /e2e, wrote "code-check passed ..."
# and pushed. `mark` therefore also reads this session's own transcript and
# refuses unless the skills the Pre-push gate names were loaded after the last
# push that actually went through.

NO_SUITE_RE = re.compile(r"e2e\W{0,3}no suite|no e2e suite", re.IGNORECASE)
COMMAND_NAME_RE = re.compile(r"<command-name>\s*/?([^<\s]+)\s*</command-name>")
PUSH_REFUSAL_MARKERS = ("[push-gate]", "[push-read-gate]", "[commit-window-guard]")
# A gate chat (skills/gate-chat/SKILL.md) is spawned after /commit's step 1,
# so the commit-time /test ran in the parent chat; the gate itself runs the CI
# unit tests, not /test. Its first prompt names the pipeline by "step 2" (the gate-chat skill's
# own wording) or, as a Conductor gate sub's hand-written prompt does, by an imperative "Run the
# push pipeline in /commit's Push pipeline section". The imperative keeps a prompt that merely
# mentions the section ("fix the typo in /commit's Push pipeline section") from waiving /test.
GATE_CHAT_PROMPT_RE = re.compile(
    r"Push pipeline\s+from\s+step 2|\brun\s+(?:the\s+)?push pipeline\b[^\n]{0,80}\bpush pipeline section\b",
    re.IGNORECASE,
)


def find_transcript(session_id: str) -> Path | None:
    """This session's transcript under any `~/.claude*/projects/*/`, or None."""
    if not session_id or not re.fullmatch(r"[A-Za-z0-9-]+", session_id):
        return None
    try:
        for projects in sorted(Path.home().glob(".claude*/projects")):
            for hit in projects.glob(f"*/{session_id}.jsonl"):
                return hit
    except OSError:
        return None
    return None


def _skill_names(entry: dict) -> list[str]:
    names = []
    content = (entry.get("message") or {}).get("content")
    if entry.get("type") == "assistant" and isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") == "Skill":
                skill = (block.get("input") or {}).get("skill")
                if isinstance(skill, str):
                    names.append(skill.strip().lstrip("/").lower())
    elif entry.get("type") == "user":
        text = content if isinstance(content, str) else "\n".join(
            b.get("text", "") for b in (content or []) if isinstance(b, dict) and b.get("type") == "text"
        )
        names.extend(m.group(1).lower() for m in COMMAND_NAME_RE.finditer(text))
    return names


def _result_text(entry: dict) -> tuple[str, bool]:
    """(joined text, is_error) of every tool_result block in a user entry."""
    texts, is_error = [], False
    for block in (entry.get("message") or {}).get("content") or []:
        if not isinstance(block, dict) or block.get("type") != "tool_result":
            continue
        is_error = is_error or bool(block.get("is_error"))
        body = block.get("content")
        if isinstance(body, str):
            texts.append(body)
        elif isinstance(body, list):
            texts.extend(b.get("text", "") for b in body if isinstance(b, dict))
    return "\n".join(texts), is_error


def _first_prompt_text(entries: list) -> str:
    """Text of the first real user prompt (a string, or text blocks with no tool_result)."""
    for entry in entries:
        if entry.get("type") != "user" or entry.get("isMeta"):
            continue
        content = (entry.get("message") or {}).get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list) and content and not any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
            return "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return ""


def transcript_evidence(transcript_path, root=None) -> tuple[set[str], bool] | None:
    """(skills loaded after the last push that went through, is_gate_chat), or
    None when the transcript cannot be read. A push counts only when its tool
    result came back without an error or a push-hook refusal, so a denied
    `git push` before this `mark` never erases the skills loaded for it. With `root`
    (the repo being marked), a push that provably went into another repo does not count either."""
    try:
        entries = []
        with open(transcript_path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entries.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
        detector = _load_push_detector()
        push_ids: dict[str, int] = {}
        boundary = -1
        for i, entry in enumerate(entries):
            content = (entry.get("message") or {}).get("content")
            if entry.get("type") == "assistant" and isinstance(content, list):
                for block in content:
                    if not isinstance(block, dict) or block.get("type") != "tool_use":
                        continue
                    if block.get("name") not in ("Bash", "PowerShell"):
                        continue
                    command = (block.get("input") or {}).get("command") or ""
                    if (
                        isinstance(command, str)
                        and detector(command)
                        and not all_pushes_upload_nothing(command)
                        and pushes_into_repo(command, entry.get("cwd") or "", root)
                    ):
                        push_ids[block.get("id") or ""] = i
            elif entry.get("type") == "user" and isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_result" and block.get("tool_use_id") in push_ids:
                        text, is_error = _result_text(entry)
                        if not is_error and not any(m in text for m in PUSH_REFUSAL_MARKERS):
                            boundary = max(boundary, i)
        skills: set[str] = set()
        for entry in entries[boundary + 1:]:
            skills.update(_skill_names(entry))
        return skills, bool(GATE_CHAT_PROMPT_RE.search(_first_prompt_text(entries)))
    except Exception:
        return None


def _skill_loaded(skills: set[str], name: str) -> bool:
    return any(s == name or s.endswith(":" + name) for s in skills)


def required_skills(root, reason: str, is_gate_chat: bool) -> list[str]:
    """The skills the Pre-push gate must have loaded for this mark. A repo
    with no fast-check stack has nothing for /test or /e2e to run, and a
    reason saying "e2e: no suite" waives the e2e half, which /commit's gate
    already documents."""
    try:
        from _testing_floor_lib import detect_stack
        if not detect_stack(Path(root)):
            return []
    except Exception:
        pass
    required = [] if is_gate_chat else ["test"]
    if not NO_SUITE_RE.search(reason):
        required.append("e2e")
        try:
            pubspec = Path(root) / "pubspec.yaml"
            # /e2e runs a committed e2e/run-all.js suite itself and does not load /flutter-e2e.
            if (
                pubspec.is_file()
                and "flutter:" in pubspec.read_text(encoding="utf-8", errors="replace")
                and not (Path(root) / "e2e" / "run-all.js").is_file()
            ):
                required.append("flutter-e2e")
        except OSError:
            pass
    return required


def check_skill_evidence(root, reason: str, transcript=None):
    """(missing, warning): `missing` lists skills not loaded since the last
    push; `warning` is set when the transcript could not be found or read, in
    which case nothing can be proven and the mark proceeds (a gate that bricks
    pushes made outside a Claude session is worse than an unverified mark)."""
    if transcript is None:
        transcript = find_transcript(os.environ.get("CLAUDE_CODE_SESSION_ID", ""))
    if transcript is None:
        return [], "no transcript found for this session (CLAUDE_CODE_SESSION_ID unset or unmatched); skill loads not verified"
    evidence = transcript_evidence(transcript, root)
    if evidence is None:
        return [], f"transcript {transcript} unreadable; skill loads not verified"
    skills, is_gate_chat = evidence
    return [s for s in required_skills(root, reason, is_gate_chat) if not _skill_loaded(skills, s)], None


def cli(argv) -> int:
    parser = argparse.ArgumentParser(prog="push-gate.py")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_mark = sub.add_parser("mark")
    p_mark.add_argument("path", nargs="?", default=".")
    p_mark.add_argument("--reason", required=True)
    p_mark.add_argument(
        "--skip-skill-check",
        metavar="WHY",
        help="mark without the /test and /e2e load check; WHY names the dev's approval (pushing past a red or impossible check)",
    )
    p_mark.add_argument("--transcript", help="transcript to read instead of this session's own (tests)")
    args = parser.parse_args(argv)

    note = ""
    if args.skip_skill_check is not None:
        if not args.skip_skill_check.strip():
            print("ERROR: --skip-skill-check needs a reason naming the dev's approval", file=sys.stderr)
            return 2
        note = f"skill check skipped: {args.skip_skill_check.strip()}"
    else:
        root = git_repo_root(args.path) or args.path
        missing, warning = check_skill_evidence(root, args.reason, args.transcript)
        if missing:
            names = ", ".join(f"/{m}" for m in missing)
            print(
                f"ERROR: not marked. This session never loaded {names} since the last push, and --reason is free text. "
                f"Load {'it' if len(missing) == 1 else 'them'} through the Skill tool and run "
                f"{'it' if len(missing) == 1 else 'them'}, then mark again. Reason \"e2e: no suite\" waives /e2e; "
                "if the dev approved pushing past a red or impossible check, pass --skip-skill-check \"<his approval>\".",
                file=sys.stderr,
            )
            return 2
        if warning:
            print(f"WARNING: {warning}", file=sys.stderr)
    sha = mark_pushable(args.path, args.reason, note)
    print(f"marked {sha[:7]} pushable: {args.reason}")
    return 0


def main() -> None:
    payload = read_payload()
    command = (payload.get("tool_input") or {}).get("command", "") or ""
    if not _load_push_detector()(command):
        sys.exit(0)
    # A delete-only push uploads no commits, so /code-check and /e2e have
    # nothing to check and no clearance mark is needed.
    if all_pushes_delete_only(command):
        sys.exit(0)

    target = resolve_push_target(command, payload.get("cwd") or "")
    # Same fallback as commit-window-guard: a target Python cannot resolve is
    # judged by the shell's own cwd repo rather than waved through.
    root = git_repo_root(target) or git_repo_root(payload.get("cwd") or "")
    if not root:
        sys.exit(0)
    sha = head_sha(root)
    if not sha or is_pushable(sha):
        sys.exit(0)

    deny(
        f"[push-gate] HEAD {sha[:7]} of {Path(root).name} has not been cleared for push. "
        "Follow /commit's Push pipeline (skills/commit/SKILL.md) in order; this hook checks "
        "its Pre-push gate: /code-check over @{u}..HEAD, then /e2e (or its no-suite rule), then: "
        f"python C:/Users/tecno/.claude/hooks/push-gate.py mark \"{root}\" --reason \"<what passed>\". "
        "If a check cannot pass, ask Joe through the ask_user_question tool whether to push "
        "anyway, and mark with a reason naming the failure only if he says yes."
    )


if __name__ == "__main__":
    if len(sys.argv) > 1:
        sys.exit(cli(sys.argv[1:]))
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        sys.stderr.write(f"[push-gate] hook error, failing open: {e}\n")
        sys.exit(0)
