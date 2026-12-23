<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
<!-- duplicate-checked: split out of pc-1385 on 2026-12-23; no other open todo names these findings -->
# /finish-todos resume and baseline contradictions, and the kickoff.py module split

**Type:** task
**Origin:** ai
**Summary:** Two findings pc-1385 parked: the `/finish-todos` text contradictions (owned by the lane that rewrites that skill) and splitting `kickoff.py` and its test file at their section banners.

## Goal

Fix the `/finish-todos` contradictions below once the lane that owns `skills/finish-todos/` has landed, and split the zng-kickoff script and tests so no file is over about 700 lines.

## Context

Parked from pc-1385 because `skills/finish-todos/SKILL.md` and `templates.md` were being rewritten by another lane (the run_plan work, pc-1383) when pc-1385 ran, so editing them there would only conflict. Re-read each line below before acting: the line numbers are from 2026-11-26 and the file has changed.

/finish-todos (`skills/finish-todos/SKILL.md`, `templates.md`):
- The `--plan-only` result says it keeps the baseline section, but `--plan-only` skips Phase 0, and Phase 0 is what records the baseline. Make the two agree (either record the baseline read-only under `--plan-only` or say the section is absent).
- Resume rule: Phase 5 (closing question round, second pass) leaves no marker, so a crash there resumes at Phase 4 and can re-ask the closing card. The rule also runs before flag parsing, so `--plan-only` with an unfinished run folder resumes that run instead of planning.
- `templates.md` says the scout reads "the tree at <START_SHA>", but Phase 1's cleanup merges land before Phase 2, so the scout reads a later tree.

zng-kickoff (`skills/zng-kickoff/scripts/kickoff.py`, 1320 lines; `test_kickoff.py`, 1422 lines):
- Split `kickoff.py` at its section banners (leftovers, drafts, feed, todos, tickets, eligible, writes plus the stale guard) and `test_kickoff.py` to match. The tests patch module attributes (`kickoff.api_get`, `kickoff.env`), so a split needs a shared module that the others import by attribute, not `from x import y`, or every patch target moves.

## Approach

Do the `/finish-todos` text fixes in one commit after pc-1383 lands. Do the kickoff split as its own commit with the full `test_kickoff.py` run before and after (137 tests at 2026-12-23).

## Acceptance

Each bullet is fixed, or recorded in `.claude/todos/dropped-findings.log` with its reason.

## Notes

- 2026-12-23: the three /finish-todos bullets (baseline under --plan-only, resume rule and Phase 5 marker, scout tree) were fixed with pc-1378 in skills/finish-todos; only the kickoff.py split is left.
