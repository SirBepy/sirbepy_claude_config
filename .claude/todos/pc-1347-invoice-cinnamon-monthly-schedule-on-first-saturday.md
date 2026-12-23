<!-- Claim before executing: .claude/todos/.claims/ per close/ai-todos-format.md -->
<!-- cleanup: last-checked 2026-11-21, complexity=HARD, worth=7, reconfirm-count=1, content-hash=9413cffc -->
<!-- duplicate-checked: no existing todo mentions invoice-cinnamon or eposlovanje (grep 2026-11-10). -->
# invoice-cinnamon: run it on its own on the first Saturday of each month

**Type:** skill-improvement
**Origin:** dev
**Summary:** Schedule `/invoice-cinnamon` to start by itself on the first Saturday of every month, so the invoice reaches Cinnamon before the 10th without Joe remembering.

## Goal

A recurring trigger opens a chat on the first Saturday of each month that runs `/invoice-cinnamon`, shows Joe the hours, runs the Opus review and either asks him to approve (first three months) or sends.

## Context

Joe, 2026-11-10: "I always need to send cinnamon the invoice by the 10th in the month, and they need to pay by the 20th. ideally, youd even just send them the invoice on the first saturday of the month (once we know that the clockify for the past week is for sure been done)". The October 2026 invoice was built on 2026-11-10, the deadline day itself.

Open points:
- Which scheduler fits: Conductor's `schedule` tool (one-shot prompts seen so far; UNVERIFIED whether it repeats) or the `/schedule` cloud routines (a cloud agent has no access to `~/.claude/.env` or the local data folder, so probably not).
- "Clockify for the past week is done" has no machine check yet. The Zirtue reconciliator runs leave `~/.claude/skills/clockify-reconciliator/.runs/zirtue/<date>/`; a check that the last weekday of the billed month has a run could gate the draft.
- First invoice of 2027 (January, for December 2026): `invoice.py` stops and asks for `--number`, because whether `001-1-N` restarts each year is the accountant's call. Ask before that run.

## Decided

- 2026-12-23 (Joe, /finish-todos card): schedule runs every Saturday and skips when the day of month is greater than 7 (so only the first Saturday acts). Only a main chat can create the schedule.

## Notes

- 2026-12-23: cadence settled as above; creating the schedule needs a main chat (a sub cannot schedule).
