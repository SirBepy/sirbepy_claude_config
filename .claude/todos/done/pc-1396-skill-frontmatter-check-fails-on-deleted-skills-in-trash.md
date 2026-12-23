<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
<!-- duplicate-checked -->
# The skill frontmatter check scans skills/.trash and fails on deleted skills

**Type:** task
**Origin:** ai
**Summary:** The global repo's full check run stays green when deleted skills sit in the skills trash folder.

## Goal
`python ci/run_all.py` does not fail because of files under `skills/.trash/`.

## Context
Seen 2026-12-05: `python ci/run_all.py` ended "FAIL: 1 of 9 checks failed: skill frontmatter", with 11 problems across 7 skills, every one under `skills/.trash/<id>/`. `ci/check_skill_frontmatter.py:244` globs `skills/**/SKILL.md` and excludes only `skills/synced`. `git ls-files skills/.trash` returns nothing, and `.gitignore:9` (`!skills/**`) re-includes the folder, so it is untracked but not ignored. UNVERIFIED: which tool moves deleted skills there; reading the `/delete` skill and the harness docs would settle it.

## Approach
Exclude `skills/.trash` in `ci/check_skill_frontmatter.py` the same way `skills/synced` is excluded, check the other `ci/check_*.py` globs for the same gap, and add `skills/.trash/` to `.gitignore` after the `!skills/**` line.

## Acceptance
- A test with a bad SKILL.md under `skills/.trash/` passes the check and fails without the change.
- A bad SKILL.md in a real skill folder is still reported.

## Notes
- Done 2026-12-23: check_skill_frontmatter.py skips skills/.trash, .gitignore ignores it, ci/test_check_skill_frontmatter.py covers both acceptance lines (red proven by hand against a HEAD copy: tools/red-check.ps1 errored with a null Path). The other ci/check_*.py globs have no gap: check_removed_names reads git-tracked files.
