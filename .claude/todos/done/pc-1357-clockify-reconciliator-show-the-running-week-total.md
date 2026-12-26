<!-- Claim before executing: .claude/todos/.claims/ per close/ai-todos-format.md -->
<!-- cleanup: last-checked 2026-11-21, complexity=EASY, worth=6, reconfirm-count=1, content-hash=3ea28e0a -->
<!-- duplicate-checked: hits pc-0008/0034/0073/0082/0085 are all done/ and cover zero-entry days, audit mode, HubStaff scope, memory check, Playwright orphans, not plan totals -->
# clockify-reconciliator: show the running week total on every proposal

**Type:** skill-improvement
**Origin:** dev
**Summary:** Every step 9 proposal states the week so far plus this run's additions as one sum, e.g. "Mon 7h 25m + Tue 4h 45m = 12h 10m".

## Why

Joe, 2026-11-11, answering the Zirtue Tue 2026-11-10 approval card: "going forward tho, id wish you also showed me the full amount that its going to be... like monday times plus tuesday times equals??"

## Goal

A daily (`today`) run's plan message and card show each day's total for the week so far and the week total after the writes, not only the new day's total.

## Context

- `skills/clockify-reconciliator/SKILL.md` step 9a "Full-week gate" forbids target language on a narrow window, and the "Narrow-window default widening" already fetches Mon-to-now for the visual. The running sum is not target language, so it fits under the existing gate: show the sum, still no "of 20h" figure unless the gate passes.
- The 2026-11-10 run's plan said "Mon is already logged (7h 25m)" and "4h 05m total" separately; Joe wanted the addition spelled out.
- Stopgap until this lands: zng-app project memory `feedback_clockify_show_running_week_total` (in `memory/rest/`), which step 4a's glob picks up.

## Approach

In step 9 (and 9a's send_message `text` rule), add: the plan headline carries `<day> <h m> + ... = <week h m>` built from the widened fetch plus the proposed blocks; the approval card question repeats the resulting week total. Same in step 13's report with applied numbers.

## Acceptance

- A `today` run's plan and card show the per-day sum and week total.
- The target figure still appears only when the full-week gate passes.

## Notes

- 2026-12-26: SKILL.md step 9 gained the "Running week total" rule (Mon + ... = week, repeated on the approval question), step 9a text carries the sum, step 13 recomputes it from applied entries; target figure still gated on the full-week gate. The zng-app stopgap memory feedback_clockify_show_running_week_total is now redundant.
