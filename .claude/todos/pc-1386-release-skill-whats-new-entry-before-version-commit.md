<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
<!-- duplicate-checked: grep of this backlog and skills/release/SKILL.md for "whats-new" and "What's new" found nothing -->
# /release: write the repo's What's new entry before the VERSION commit

**Type:** skill-improvement
**Origin:** ai
**Summary:** The global /release skill never says to commit a repo's What's new entry before the VERSION commit, so a gate sub pushed claude_conductor 0.2.164 without one and had to ship 0.2.165 to add it.

## Goal
Make /release stop before step 4b (`release.py bump`) in a repo whose own docs require a release entry, until that entry is committed.

## Context
2026-11-29, claude_conductor release gate: the repo's `docs/architecture/release-shape.md` (What's new, "Release gate") says the entry goes in `src/changelog/entries.ts` before the `VERSION:` commit. The gate sub did not read it, bumped to 0.2.164 and pushed; CI published the tag before the miss was noticed, so the same version could not be redone and Joe approved a second release (0.2.165) just for the entry. The repo's own test `tests/whats-new-entry-current.test.mjs` only fails after the bump and is skipped on CI's shallow clone, so nothing stopped the push.

## Approach
In `skills/release/SKILL.md`, before the bump step: when the repo's CLAUDE.md or docs name a release-entry rule (here "What's new" in release-shape.md), read it and write the entry first. A repo can opt in with a one-line marker file (for example `.claude/pre-bump.txt`, which step 4a already reads) naming the command or doc. Enforcement gap, not a "be more careful" note.

## Acceptance
A /release run in claude_conductor without an entry for the new version stops before the bump and names the doc.
