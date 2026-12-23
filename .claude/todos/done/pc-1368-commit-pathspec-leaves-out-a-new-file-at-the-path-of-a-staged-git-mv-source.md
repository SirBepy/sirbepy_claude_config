<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
<!-- cleanup: last-checked 2026-11-21, complexity=EASY, worth=8, reconfirm-count=1, content-hash=8b193023 -->
<!-- duplicate-checked: grepped the backlog for pathspec and rename; only pc-1342 (sidecar repeats, plumbing path) which is a different fix -->
# commit-pathspec.sh drops a brand-new file that sits at the old path of a staged `git mv`

**Type:** skill-improvement
**Origin:** ai
**Created:** 2026-11-13
**Summary:** A pathspec commit that names both ends of a `git mv` plus a new file created at the source path commits the rename but silently leaves the new file untracked, so HEAD is broken until a follow-up commit.

## Why

2026-11-13, rodge push gate: `git mv assistant/queries.ts assistant/assistantData.ts`, then a new `assistant/queries.ts` written at the old path. `commit-pathspec.sh -- ... assistantData.ts ... queries.ts ...` classified the old path as `index-removed (excluded from overlap-check/foreign-hunk-check - nothing left to diff)` and committed the rename only: `[commit] committed` exit 0, `queries.ts` stayed untracked, so the commit's HEAD failed to compile (every importer of `queries.ts`). It showed only in a `git status` after the commit; a second commit fixed it.

## Approach

In `skills/commit/commit-pathspec.sh`, classify a path that is `index-removed` in the index but present as an untracked file in the working tree as `untracked` (stage it like any new file), not `index-removed`. Or, minimum, print a loud warning and end non-zero when a pathspec path is still untracked after the commit. Add the case to the script's test.

## Acceptance

A test repo with a staged `git mv a b` and a new file at `a`: `commit-pathspec.sh -- a b` commits both, and `git status --porcelain` is empty afterwards.

## Notes

- 2026-12-23: classify_path splits a path absent from the index but present in HEAD and on disk three ways: disk equals the HEAD blob = index-removed (the unchanged `git rm --cached` untrack); disk differs AND a staged rename has this path as its source = untracked, committed as a replacement (the classification line says so); anything else (an edited untrack, a heavily edited `git mv` git does not pair, a hash that cannot be computed, a symlink or filter failure) = ambiguous-removed, refused with exit 1 and the two ways out (`git add` it, or restore its HEAD content). Decided: fail closed, since re-adding an edited untrack silently undoes it (reviewer finding). Tests in test_commit_pathspec.sh (red proven with tools/red-check.ps1).
