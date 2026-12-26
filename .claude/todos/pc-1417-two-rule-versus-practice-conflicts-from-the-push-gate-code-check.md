<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
<!-- duplicate-checked: the hits only share push-gate/code-check vocabulary, none is about the token-file rule or the skill-creator names rule -->
# Two rule-versus-practice conflicts the push-gate code-check found

**Type:** task
**Origin:** ai
**Summary:** Decide whether skill scripts may read the Shortcut token file, and whether SKILL.md files may name Joe, then make the written rule and the code agree.

## Goal
Either bring the code in line with the rule or amend the rule to match the settled practice.

## Context
Found by the push-gate code-check over origin/master..HEAD (2026-12-23). Both are judgment calls (class 3), never auto-applied.
1. `skills/zirtue-release-backfill/scripts/rb_lib.py:20,87-93` (`ENV_FILE`, `load_token`) reads `~/.claude/.env`, and `rb_lib.Shortcut` is a second hand-written Shortcut REST client beside `skills/zng-kickoff/scripts/kickoff.py:73,128`. Root `CLAUDE.md` (Shell Commands) says "never read a token file ... use the cc_conductor tools api_read/api_write", and `skills/zirtue-release-backfill/SKILL.md:35` repeats it while `:87` says the script reads the .env. The rule targets Claude, and kickoff.py and hooks already read it too.
2. `skills/bepy-skill-creator/SKILL.md` FAIL checklist says "No hardcoded user names (e.g. "Joe")", yet 36 of 95 SKILL.md files already contain "Joe" (mostly incident attributions), and this push adds about 10 more lines.

## Approach
1. Pick: route the scripts through `cc_api.py`, or state in CLAUDE.md that skill scripts (not Claude) may read the token file, and share one client between rb_lib and kickoff.py.
2. Pick: amend the checklist to allow dated incident attributions, or rewrite the new lines to "the dev".

## Notes
- 2026-12-26 (pc-1375 G2 batch 2, per Joe's card answer "Route the scripts through cc_api.py"): `rb_lib.py` and `add_release_values.py` now call Shortcut through `skills/_shared/cc_broker.py` and no longer read `.env`, and `skills/zirtue-release-backfill/SKILL.md:87` says so. Still open for item 1: `skills/zng-kickoff/scripts/kickoff_core.py` `env()` (tracked in pc-1375 as batch 3), and the shared-client half (kickoff keeps its own client).

## Acceptance
CLAUDE.md, the two SKILL.md files and the skill-creator checklist no longer contradict the scripts; `python ci/run_all.py` still passes.
