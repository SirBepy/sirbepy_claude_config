<!-- Claim before executing: .claude/todos/.claims/ per close/ai-todos-format.md -->
<!-- cleanup: last-checked 2026-11-21, complexity=EASY, worth=7, reconfirm-count=1, content-hash=ff75fbe5 -->
<!-- duplicate-checked -->
# coverage-tests check does not recognise Rust `*_tests.rs` sibling files

**Type:** task
**Origin:** ai
**Summary:** `commit-pathspec.sh`'s test-coverage check refuses a pathspec whose tests live in `foo_tests.rs` files, because it only knows `*_test.*` (singular).

## Goal
A pathspec that includes a `<name>_tests.rs` file counts as touching a test file.

## Context
2026-11-10, claude_usage_in_taskbar commit 4db1ec87: nine files under `src-tauri/src/when_done/` including `engine_tests.rs`, `idle_tests.rs`, `scope_tests.rs` were refused with `[coverage-tests-check] REFUSED: ... touches no test file`, and needed `--force coverage-tests`. That repo pulls these in with `#[cfg(test)] #[path = "idle_tests.rs"] mod tests;`, so the line-anchored `#[cfg(test)]` self-cover rule only helps the parent file, not a pathspec that lists the sibling alone. Related earlier gap: done/pc-1138-coverage-tests-check-misses-verify-probes.md.

## Approach
Add `*_tests.*` to the basename patterns in the classifier the check uses (see done/pc-1137 for the single shared classifier), plus a test case.

## Acceptance
`commit-pathspec.sh` on a pathspec with a `x_tests.rs` file passes the coverage-tests check without `--force`.

## Notes

- 2026-12-23: added *_tests.* to is_test_path and find_recent_local_test's glob list in commit-pathspec.sh, docs in SKILL.md and by-hand.md; tests in test_commit_pathspec.sh (red proven with tools/red-check.ps1).
