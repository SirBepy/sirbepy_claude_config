<!-- Claim before executing: .claude/todos/.claims/ per close/ai-todos-format.md -->
<!-- cleanup: last-checked 2026-11-21, complexity=EASY, worth=7, reconfirm-count=1, content-hash=e3b0c442 -->
<!-- duplicate-checked: hits cover mv sources, lint-staged, coverage and foreign hunks; none covers an unborn HEAD -->
# commit-pathspec refuses the root commit of a freshly initialised repo

**Type:** task
**Origin:** ai
**Summary:** `skills/commit/commit-pathspec.sh` cannot make a repo's first commit: on an unborn branch `git rev-parse --abbrev-ref HEAD` prints `HEAD`, so the branch guard refuses ("expected main, HEAD is on HEAD (never overridable)") and `--expect-sha` has nothing to resolve.

## Why

Every new project's first commit has to fall back to a hand-run `git add` + `git commit`, which `/commit` step 8 says not to do and `by-hand.md` does not cover for an unborn HEAD.

## Context

2026-11-13, save_christmas scaffold session f22c9df3. `git init -b main`, then `commit-pathspec.sh --expect-branch main --expect-sha HEAD -m ... -- <23 untracked paths>`: prefilter gate clean, then the branch-guard refusal above. Fix shape: detect an unborn branch (`git symbolic-ref --short HEAD` succeeds while `git rev-parse --verify HEAD` fails), compare the branch guard against the symbolic-ref name, accept a sentinel such as `--expect-sha none` for the HEAD guard, and skip overlap/foreign-hunk checks (no history to blame).


## Notes

- 2026-12-23: commit-pathspec.sh detects an unborn HEAD (rev-parse --verify fails): branch guard reads symbolic-ref, --expect-sha none is the HEAD-guard sentinel (refuses on a branch with commits, a real sha refuses on an unborn one), overlap-check and foreign-hunk-check skipped, a staged mode change on a root commit exits 2 instead of dropping the bit. Tests in test_commit_pathspec.sh (red proven with tools/red-check.ps1). SKILL.md step 8 documents none.