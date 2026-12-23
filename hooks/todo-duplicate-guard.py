"""PreToolUse hook (todo 363, 492): advisory duplicate check when Claude
Writes a new file directly under `.claude/todos/` (backlog root, never
`done/` or `.claims/`).

`refs/ai-todos-format.md`'s Content-duplicate guard has always been prose - every
writer (`/create-todo`, `/handoff`, the save step, `/code-check`, autopilot) is
supposed to grep the destination backlog first, but nothing enforced it.
2026-08-17: a `/code-check` run in zng-app filed a todo covering the same
finding as an already-live one, caught only by luck.

Deliberately advisory, not a hard block like shortcut-create-guard.py: two
todos can legitimately share a word or two (see the GOTCHA this repo has hit
before with guess-based hooks), so a plausible hit blocks with the candidate
listed and an explicit override marker, never a silent or unresolvable stop.

Id uniqueness (todo 492) is a separate, unconditional check: two files ever
sharing an id breaks every `-Id`-addressed tool downstream, so it is a hard
block with no override marker, unlike the content heuristic above. An id is
`<label>-<number>` (`pc-1407`; a legacy bare-numeric name reads as `pc`), keyed
as a string through hooks/_todo_ids.py so `pc-1407` and `mac-1407` never
collide while `pc-1407`, `pc-01407` and a legacy `1407-x.md` do.

Todo 851: the check does not delete a matched `*-.reserved` marker on a
passing write. A PreToolUse hook deleting files is a surprising side effect;
step 3 of the reserve-then-write contract stays the caller's job.

Todo 481: a third, non-blocking signal - a repo-allocation warning when the
todo's own body points mostly at paths outside the repo being written to.
`allow`-decision JSON, never `deny`: allocation needs judgment a text
heuristic cannot have, so a false positive here must never refuse the write.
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
    from _hooklib import read_payload, deny, allow_with_warning
except Exception as e:
    sys.stderr.write(f"[todo-duplicate-guard] FATAL: cannot import _hooklib ({e}); blocking to avoid silently disabling this guard.\n")
    sys.exit(2)

try:
    from _todo_ids import is_todo_filename, name_key, format_todo_id, parse_todo_name
except Exception as e:
    sys.stderr.write(f"[todo-duplicate-guard] FATAL: cannot import _todo_ids ({e}); blocking to avoid silently disabling this guard.\n")
    sys.exit(2)

OVERRIDE_MARKER = "<!-- duplicate-checked -->"
# Todo 834: matches the bare marker AND `<!-- duplicate-checked: reason -->`,
# since inlining the reason next to the marker is the natural move and the
# strict equality match gave no signal that FORM, not content, was rejected.
# Todos 925/930: dropped `\n` from the negated class so a reason that wraps
# onto a second line still matches - `>` stays excluded so the marker can't
# swallow past its own close into unrelated content, and `-->` still
# terminates the match since an HTML comment cannot nest.
OVERRIDE_MARKER_RE = re.compile(r"<!--\s*duplicate-checked\b[^>]*-->", re.DOTALL)
# Loose detector for "an override marker was attempted but is malformed" -
# used only to pick the right rejection message, never to allow a write.
MALFORMED_MARKER_HINT = "duplicate-checked"

# A token in more than this share of the backlog's titles+goals carries no signal.
COMMON_TOKEN_RATIO = 0.25
COMMON_TOKEN_MIN_DOCS = 3
COMMON_TOKEN_MIN_CORPUS = 8

PATH_SEP_RE = re.compile(r"[\\/]+")
TITLE_RE = re.compile(r"^#\s+(.+)$", re.MULTILINE)
TOKEN_RE = re.compile(r"[A-Za-z0-9]+")

# Common enough in todo prose to carry no signal on their own; kept short on
# purpose, the 4+ char length filter below already does most of the work.
STOPWORDS = {
    "that", "this", "from", "have", "must", "never", "always", "also",
    "only", "when", "then", "than", "into", "onto", "over", "under",
    "about", "after", "before", "while", "where", "which", "their",
    "there", "these", "those", "being", "been", "were", "will", "would",
    "could", "should", "does", "did", "each", "every", "some", "such",
    "more", "most", "less", "least", "very", "just", "todo", "todos",
}

# Category vocabulary that /code-check's structural findings share by nature
# ("split X", "extract a shared Y", "consider a render panel"): a long backlog
# holds dozens of such titles about unrelated files, so these words say which
# KIND of todo it is, never which SUBJECT. They neither count toward a hit nor
# pad the ratio's denominator.
STRUCTURAL_VOCAB = {
    "split", "module", "file", "shared", "existing", "consider", "extract",
    "render", "panel", "priority", "duplicate", "helper",
}
# A filename-shaped token (`message_drafts`, `api.rs`, `commit-guard.py`) is a
# subject marker, so it is never structural even if built from such words.
FILENAME_RE = re.compile(r"[A-Za-z0-9]+(?:[._-][A-Za-z0-9]+)+")
FILENAME_MIN_LEN = 5


def todos_target_dir(file_path: str) -> Path | None:
    """The `.claude/todos` directory if `file_path` is a new backlog file
    written directly inside it (a todo filename per _todo_ids: `pc-1407-x.md`
    or a legacy `1407-x.md`), else None. A
    `done/` or `.claims/` child never matches, since it has an extra path
    segment between `todos` and the filename.
    """
    if not file_path:
        return None
    p = Path(file_path)
    if not is_todo_filename(p.name):
        return None
    segments = [s.lower() for s in PATH_SEP_RE.split(str(p.parent)) if s]
    if len(segments) < 2 or segments[-2] != ".claude" or segments[-1] != "todos":
        return None
    return p.parent


RELATIVE_PARENT_RE = re.compile(r"\.\.[\\/]([A-Za-z0-9_.-]+)[\\/]")


def _whole_name_re(name: str) -> re.Pattern:
    """Word-boundary match that also treats `-` as part of the identifier, so
    a repo named "hubbub" does not match inside "hubbub-game-music-guesser".
    """
    return re.compile(rf"(?<![\w-]){re.escape(name)}(?![\w-])")


def outside_repo_names(content: str, repo_root: Path) -> set[str]:
    """Other-repo names this todo's body points at: an explicit `../name/`
    path, or a bare mention of a sibling directory that is itself a git repo.
    """
    names = set(RELATIVE_PARENT_RE.findall(content or ""))
    try:
        for child in repo_root.parent.iterdir():
            if child.name == repo_root.name or not child.is_dir():
                continue
            if (child / ".git").exists() and _whole_name_re(child.name).search(content or ""):
                names.add(child.name)
    except OSError:
        pass
    return names


def allocation_warning(content: str, repo_root: Path) -> str | None:
    """Advisory text (todo 481) when `content`'s own paths point mostly
    outside `repo_root`: the incident this guards against is a mis-filed
    todo getting EXECUTED from the wrong session. Per refs/ai-todos-format.md's
    allocation rule, not a reason to block on its own.
    """
    if not content or not repo_root.name:
        return None
    outside = outside_repo_names(content, repo_root)
    if not outside:
        return None
    here = len(_whole_name_re(repo_root.name).findall(content))
    if len(outside) <= here:
        return None
    return (
        f"[todo-duplicate-guard] This todo's own paths point mostly outside "
        f"{repo_root.name} ({', '.join(sorted(outside))}). Per refs/ai-todos-format.md's "
        "allocation rule, a todo belongs in the backlog of the repo it changes - "
        "consider filing it there instead."
    )


def extract_title(content: str) -> str:
    m = TITLE_RE.search(content or "")
    return m.group(1).strip() if m else ""


def salient_tokens(title: str) -> list[str]:
    seen = set()
    out = []
    for raw in TOKEN_RE.findall(title or ""):
        low = raw.lower()
        if len(low) < 4 or low in STOPWORDS or low in seen:
            continue
        seen.add(low)
        out.append(low)
    return out


def is_filename_shaped(token: str) -> bool:
    return len(token) >= FILENAME_MIN_LEN and bool(FILENAME_RE.fullmatch(token))


def is_structural(token: str) -> bool:
    return token in STRUCTURAL_VOCAB and not is_filename_shaped(token)


def match_tokens(title: str) -> list[str]:
    """`salient_tokens` plus each filename-shaped token kept whole: the word
    tokenizer splits `message_drafts` into `message` and `drafts`, losing the
    one thing that identifies two todos as covering the same file.
    """
    out = salient_tokens(title)
    seen = set(out)
    for raw in FILENAME_RE.findall(title or ""):
        low = raw.lower()
        if is_filename_shaped(low) and low not in seen:
            seen.add(low)
            out.append(low)
    return out


def matched_tokens(tokens: list[str], text: str) -> list[str]:
    return [t for t in tokens if re.search(r"\b" + re.escape(t) + r"\b", text, re.IGNORECASE)]


def is_plausible_hit(tokens: list[str], matched: list[str]) -> bool:
    """Requires real overlap, not a shared word or two: at least 3 salient
    tokens in common, or (for short titles) at least 2 covering >=60% of the
    new title's tokens. Structural vocabulary is dropped from both sides first,
    so a hit always rests on at least two subject-bearing tokens.
    """
    tokens = [t for t in tokens if not is_structural(t)]
    matched = [t for t in matched if not is_structural(t)]
    if len(tokens) < 2 or len(matched) < 2:
        return False
    if len(matched) >= 3:
        return True
    return len(matched) / len(tokens) >= 0.6


def comparable_text(content: str) -> str:
    """Title plus Goal, never the whole body: matching full text made every long
    todo a hit on shared vocabulary (5 false positives on 2 real writes, 2026-08-19).
    """
    title = extract_title(content)
    goal = ""
    m = re.search(r"(?ms)^##[ \t]+Goal[ \t]*\r?\n(.*?)(?=^##[ \t]|\Z)", content or "")
    if not m:
        m = re.search(r"(?mi)^[ \t]*Goal[ \t]*:[ \t]*(.+)$", content or "")
    if m:
        goal = m.group(1)
    return f"{title}\n{goal}"


def find_hits(todos_dir: Path, target_name: str, tokens: list[str]) -> list[tuple[Path, list[str]]]:
    # Only real backlog files compare: PLAN.md is the ordered lane, not a todo,
    # and it names nearly every id in the backlog, so it matched everything.
    candidates = [
        f for f in sorted(todos_dir.glob("*.md"))
        if f.name.lower() != target_name and is_todo_filename(f.name)
    ]
    done_dir = todos_dir / "done"
    if done_dir.is_dir():
        candidates += [f for f in sorted(done_dir.glob("*.md")) if is_todo_filename(f.name)]

    texts = []
    for f in candidates:
        try:
            texts.append((f, comparable_text(f.read_text(encoding="utf-8", errors="ignore"))))
        except OSError:
            continue

    # Domain terms ("skill", "dispatch", "marker") killed signal here and no English
    # stopword list catches those; document frequency finds them per-repo. Needs a
    # real corpus: under ~8 candidates the ratio drops below a single document.
    if len(texts) >= COMMON_TOKEN_MIN_CORPUS:
        floor = max(COMMON_TOKEN_MIN_DOCS, len(texts) * COMMON_TOKEN_RATIO)
        common = {
            t for t in tokens
            if sum(1 for _, txt in texts if matched_tokens([t], txt)) > floor
        }
        tokens = [t for t in tokens if t not in common] or tokens

    hits = []
    for f, txt in texts:
        matched = matched_tokens(tokens, txt)
        if is_plausible_hit(tokens, matched):
            hits.append((f, matched))
    return hits


def extract_id(name: str) -> str | None:
    """Padding-free `<label>-<number>` key of a backlog filename or
    `<id>-.reserved` marker (so "pc-0007-x.md", "pc-7-y.md" and a legacy
    "07-z.md" are all `pc-7`; `mac-7` is a different id). A string key, not an
    int: the label is half of the identity.
    """
    return name_key(name)


def find_id_collision(todos_dir: Path, target_name: str, target_id: str) -> Path | None:
    """Path of a differently-named file or reservation marker that already
    claims `target_id` (an `extract_id` key), else None. A same-name match in
    `todos_dir` itself is an in-place rewrite, not a collision - same
    precedent as `find_hits`. A `<target_id>-.reserved` marker in `todos_dir`
    is the caller's own reservation, not a collision either:
    `reserve-todo-id.ps1`'s atomic no-overwrite rename guarantees at most one
    marker per id ever exists, so a marker sharing `target_id` can only be the
    write this same id was reserved for.
    """
    candidates = [f for f in sorted(todos_dir.glob("*.md")) if is_todo_filename(f.name)]
    done_dir = todos_dir / "done"
    if done_dir.is_dir():
        candidates += [f for f in sorted(done_dir.glob("*.md")) if is_todo_filename(f.name)]
    candidates += sorted(todos_dir.glob("*-.reserved"))

    for f in candidates:
        if f.parent == todos_dir and f.name.lower() == target_name:
            continue
        if f.parent == todos_dir and f.name.lower().endswith("-.reserved") and extract_id(f.name) == target_id:
            continue
        if extract_id(f.name) == target_id:
            return f
    return None


def allow(warning: str | None) -> None:
    """Exit 0, optionally surfacing `warning` as a non-blocking `allow`
    decision via _hooklib's shared helper (todo 910).
    """
    if warning:
        allow_with_warning(warning)
    sys.exit(0)


def main() -> None:
    payload = read_payload()
    if (payload.get("tool_name") or "") != "Write":
        sys.exit(0)

    tool_input = payload.get("tool_input") or {}
    file_path = tool_input.get("file_path") or ""
    todos_dir = todos_target_dir(file_path)
    if todos_dir is None:
        sys.exit(0)

    repo_root = todos_dir.parent.parent
    content = tool_input.get("content") or ""
    warning = allocation_warning(content, repo_root)

    target_name = Path(file_path).name
    target_id = extract_id(target_name)
    if target_id is not None:
        collision = find_id_collision(todos_dir, target_name.lower(), target_id)
        if collision is not None:
            info = parse_todo_name(target_name)
            shown_id = format_todo_id(info.label, info.number)
            deny(
                f"[todo-duplicate-guard] Id {shown_id} is already claimed by "
                f"{collision.name}. Ids must be unique across .claude/todos/, done/, "
                f"and *-.reserved markers - run `tools/reserve-todo-id.ps1 "
                f"-RepoRoot {repo_root}` to reserve a free one instead of picking by hand."
            )

    if OVERRIDE_MARKER_RE.search(content):
        allow(warning)

    tokens = match_tokens(extract_title(content))
    if len(tokens) < 2:
        allow(warning)

    hits = find_hits(todos_dir, target_name.lower(), tokens)
    if not hits:
        allow(warning)

    hit_lines = "; ".join(f"{f.name} (shares: {', '.join(m)})" for f, m in hits[:5])
    if MALFORMED_MARKER_HINT in content:
        # Todos 925/930: the author clearly attempted an override marker (the
        # phrase is present) but it did not match - say so explicitly instead
        # of the generic rejection, which is byte-identical to "no marker at
        # all" and gives no signal that FORM, not content, is the problem.
        deny(
            f"[todo-duplicate-guard] Found `{MALFORMED_MARKER_HINT}` in this file's content, but "
            "not as a well-formed override marker - it must be its own HTML comment starting with "
            f"`<!-- {MALFORMED_MARKER_HINT}` and closed with `-->` on the same or a later line, "
            f"e.g. `<!-- {MALFORMED_MARKER_HINT}: the two hits are different surfaces -->`. "
            f"Possible duplicate of existing todo(s): {hit_lines}. Fix the marker's HTML-comment "
            "syntax to proceed, or if it is not actually distinct, resolve per refs/ai-todos-format.md's "
            "Content-duplicate guard instead."
        )
    deny(
        f"[todo-duplicate-guard] Possible duplicate of existing todo(s): {hit_lines}. "
        "Per refs/ai-todos-format.md's Content-duplicate guard, read the hit(s) in full and "
        "resolve to fold-in / drop-as-stale / drop-as-declined instead of filing this. "
        f"If it is genuinely distinct and only shares vocabulary, add {OVERRIDE_MARKER} "
        "anywhere in the new file's content to proceed - a reason can go inside the same "
        "comment, e.g. `<!-- duplicate-checked: the two hits are different surfaces -->`."
    )


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        sys.stderr.write(f"[todo-duplicate-guard] hook error, failing open: {e}\n")
        sys.exit(0)
