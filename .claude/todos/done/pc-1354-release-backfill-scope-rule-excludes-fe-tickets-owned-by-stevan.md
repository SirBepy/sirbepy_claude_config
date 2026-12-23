<!-- Claim before executing: .claude/todos/.claims/ per close/ai-todos-format.md -->
<!-- cleanup: last-checked 2026-11-21, complexity=EASY, worth=6, reconfirm-count=1, content-hash=dd92cffe -->
<!-- duplicate-checked: pc-0012 (never set Complete), pc-0203 (bundled ids, all-SHAs-tagged), pc-0888 (Release rule at create time), pc-1052 (no-commit tickets, 1.1.0 tags), pc-1103 (4b preamble) are all done and none touches the owner-based scope rule. -->
# release-backfill scope rule excludes FE tickets another dev owns

**Type:** skill-improvement
**Origin:** ai
**Summary:** Make the release-backfill scope rule decide by FE vs BE work, not by who owns the card, since Joe chose to close an FE ticket Stevan owned.

## Goal

In `skills/zirtue-release-backfill/SKILL.md` step 9, the "Scope rule" drops a ticket "whose matched work is another developer's (Stevan's backend tickets, even when the dev owns the card...)". The rule should decide by what the work is (FE vs BE), so an FE ticket with shipped zng-app commits stays in scope whoever owns the card.

## Context

- 2026-11-10 run (FE 1.1.0+5): [sc-56647](https://app.shortcut.com/zirtue/story/56647) "FE: Require at least 2 characters before searching billers" was in Ready for deploy and owned by Stevan (owner id `689917a7...`). It had his commit `4eb6e2ec` plus Joe's spinner commit `0c121fd1`, both contained by tag `v1.1.0+5` in zng-app. Claude recommended "Leave it for Stevan" per the scope rule. Joe picked "Include it", and the ticket was closed on FE 1.1.0+5.
- The rule's source quote (dev, 2026-11-06) is "dont move any of stevans tickets, move just the FE stuff". The second half points at FE vs BE, but the written rule reads as owner-based. One data point so far.
- Step 4b's no-commit discovery also searches only `owner:josipmui`, so an FE ticket owned by someone else is found only when Joe's own commit names it.

## Approach

1. Reword the Scope rule: drop `BE:`-titled tickets and tickets whose shipped commits are all in zng-api; keep FE tickets with commits in zng-app / zng-admin / zng-biller, whoever owns the card. In the report, flag any kept ticket owned by someone else.
2. Optionally ask Joe once on the first such ticket of the next run, to confirm before relying on a single data point.

## Acceptance

- An FE ticket owned by another dev, in Ready for deploy, with shipped FE commits, appears in Gate A/D with an "owned by <name>" flag instead of being dropped.
- `BE:` tickets (for example sc-54525) are still dropped.
- The 2026-08-03 rejection check and the Testing ceiling (Gate E, `daa4400b`) are unchanged.

## Notes

- Done 2026-12-23: step 9 scope rule now decides by FE vs BE work (BE: title or zng-api-only commits dropped; FE commits kept with an owned-by flag); scripts/scan.py scope_decision implements it, tested in test_scan_apply.py (pc-1355).
