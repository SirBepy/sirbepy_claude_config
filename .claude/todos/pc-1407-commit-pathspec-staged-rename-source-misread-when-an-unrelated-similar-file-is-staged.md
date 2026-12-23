<!-- duplicate-checked: the hits cover lint-staged, archive batches, prefilter and coverage; none covers rename detection misreading an untrack -->
# commit-pathspec treats `git rm --cached f` plus an unrelated similar staged file as a rename

**Type:** task
**Origin:** ai
**Summary:** `staged_rename_source` in `skills/commit/commit-pathspec.sh` (about lines 71-81) runs `git diff --cached -M` over the whole index, so a `git rm --cached f` next to an unrelated `git add g` (g similar enough to f for rename detection) reads as a rename of f; if f is also edited on disk it is classified `untracked` and re-added, silently undoing the untrack.

## Why

The `ambiguous-removed` refusal exists to stop exactly this undo. The window is narrow (needs a similar new file staged at the same time as the untrack and an edit to f), found by the push-gate review of commit e154be7 on 2026-12-23, not a push blocker.

## Approach

Require, for a rename row to count as a replacement of f, that the rename's new path exists on disk and is absent from HEAD; otherwise keep f in `ambiguous-removed`. Add a fixture to `skills/commit/test_commit_pathspec.sh` (stage `git rm --cached f`, stage a near-copy `g`, edit f; expect the refusal) and prove it red with `tools/red-check.ps1`.

## Notes

- 2026-12-23: filed by the push-gate sub for lane g's commits; reviewer reported it as low severity, accepted for the push.
