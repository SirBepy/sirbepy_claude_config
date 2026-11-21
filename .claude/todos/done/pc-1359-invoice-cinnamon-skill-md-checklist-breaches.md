<!-- Claim before executing: .claude/todos/.claims/ per close/ai-todos-format.md -->
<!-- duplicate-checked: pc-1346 (email wiring) and pc-1347 (schedule) are the same skill but different work; the others only share vocabulary. -->
# invoice-cinnamon SKILL.md: three bepy-skill-creator checklist breaches to decide

**Type:** skill-improvement
**Origin:** ai
**Summary:** Decide, per item, whether `skills/invoice-cinnamon/SKILL.md` follows the bepy-skill-creator FAIL checklist or gets a recorded exemption: hardcoded "Joe", an opus reviewer pin, and multi-job steps 5 and 6.

## Goal

Each of the three items below is either fixed in `skills/invoice-cinnamon/SKILL.md` or exempted with the reason written where the checklist will see it.

## Context

From `/code-check shas:fc27822 72d3edf` on 2026-11-11, all class 3 (judgment):
1. Checklist: "No hardcoded user names (e.g. \"Joe\")". SKILL.md names Joe throughout (lines ~15-83). The skill is tied to one person's company, Clockify and ePoslovanje accounts, so portability may not apply.
2. Checklist: "Every Agent tool dispatch the skill specifies pins `model: 'sonnet'`". Step 3 pins `model: opus`, `effort: high` because Joe explicitly asked for a high-effort top model as the reviewer on 2026-11-10; global CLAUDE.md allows above-sonnet when Joe asks, but the checklist has no exemption.
3. Checklist: "Each step does one thing". Step 5 redrafts, checks and sends; step 6 covers two mails, wording rules and a duplicate check. Could split step 6 into one step per mail, or move the email templates to an `emails.md` sidecar.

## Approach

Read `skills/bepy-skill-creator/SKILL.md`'s checklist, then for 1 and 2 most likely add a one-line exemption note in the skill (personal-account skill; user-mandated reviewer tier), and for 3 split step 6.

## Acceptance

`python ci/check_skill_frontmatter.py` passes and each item is resolved or exempted in writing.

## Notes

- Archived by /cleanup-todos 2026-11-21 (unattended, worth 3): invoice-cinnamon is a local-only untracked skill (commit bba8f69), other personal skills also name Joe, so the checklist breaches are largely moot; the one substantive item (split step 6) is not worth a backlog slot.
