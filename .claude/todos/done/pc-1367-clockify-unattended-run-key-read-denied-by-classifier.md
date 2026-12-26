<!-- Claim before executing: .claude/todos/.claims/ per close/ai-todos-format.md -->
<!-- cleanup: last-checked 2026-11-21, complexity=HARD, worth=6, reconfirm-count=1, content-hash=7d5e74de -->
<!-- duplicate-checked: grep of backlog and done/ clockify todos for "classifier" found only done/pc-1189 (render_week denied as Real-World Transactions), a different call. -->
# Clockify reconciliator: unattended run cannot read its API key, the auto-mode classifier denies it

**Type:** skill-improvement
**Origin:** ai
**Summary:** The scheduled 23:55 run's Clockify fetch (key read from `~/.claude/.env` plus the API call) is denied as `[Unauthorized Access]`, so step 4 runs blind until the dev answers the card.

## Goal

The scheduled run fetches the week's Clockify entries before the step 9 card, so the proposal is checked against existing entries.

## Context

2026-11-12 Zirtue run (zng-app session 89ad29d1, fired 23:55 Thu): two attempts, a node one-liner and a PowerShell `Invoke-RestMethod`, both reading `CLOCKIFY_API_KEY` from `C:\Users\tecno\.claude\.env` and calling `GET /workspaces/{ws}/user/{user}/time-entries`, were denied by the auto-mode classifier with `[Unauthorized Access]`. `$env:CLOCKIFY_API_KEY` was unset in the session. The run presented a commit/chat-based plan with the Thu entries unchecked and Mon-Wed totals taken from the Wed run's transcript. After Joe picked Apply on the card, the identical PowerShell call passed and the writes succeeded.

## Approach

Options: a permission rule allowing the Clockify fetch command shape; a small script in `skills/clockify-reconciliator/scripts/` that reads the key itself (one allowlisted command instead of an inline .env read); or SKILL.md step 4 text telling an unattended run to present the plan as "entries unchecked" and fetch after the card answer, as this run did.


## Notes

- 2026-12-26: SKILL.md prereqs, step 1 and step 4 send every CLOCKIFY_API_KEY call through the Conductor broker (api_read/api_write, else cc_api.py); reading .env is forbidden, service_not_bound aborts with the broker_services line. zng-app has clockify bound. Other key vars (Fibo) use the session env var. Not exercised against a live scheduled run.