<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
<!-- duplicate-checked: pc-0231 is the Sentry severity floor and pagination of the triage output, item 1 here is the fetch cap's baseline loss; the other hits share only push-gate vocabulary -->
# Low-severity leftovers from the 2026-12-23 push-gate review

**Type:** task
**Origin:** ai
**Summary:** Five small review findings that were not worth blocking the push: Sentry fetch cap, recall merge preamble, Kenney file:// masks, a broker regex edge, a doc overstatement.

## Goal
Triage each; fix or drop with a reason.

## Context
From the review-unpushed fan-out over origin/master..HEAD. The blocking-class findings were fixed in the gate's fix commit.
1. `scripts/Invoke-SentryTriage.ps1:83`: hitting `$pageCount -lt 10` or `$projCount -lt 1000` ends the fetch without setting `$slugFailed`, so `Merge-SentrySnapshot` drops earlier baselines past the cap and those issues show as `new` next run. Very large projects only.
2. `skills/recall/recall.py:625`: `digest-save --merge` keeps only the incoming body's preamble, so a summary line from an earlier save is lost when a later merge body has no preamble. Not a regression (earlier behaviour).
3. UNVERIFIED: `refs/kenney-ui.md` Recipe and `skills/mockup/SKILL.md` step 4 use relative PNGs as CSS `mask-image` in a standalone `file://` mockup; Chromium may fetch masks in CORS mode and render a solid square. Check with one headless-browser run; if confirmed, use data-URI masks.
4. `hooks/_broker_calls.py` `_EXEC_VAR_RE` contains `&\s*[\$(]`, which also matches the second `&` of `&& (` or `&& $x`, so a PowerShell here-string body in the same command may be scanned as a command line. Low false-positive risk.
5. `skills/disk-doctor/windows.md` Fast path says `drill` and `idle` refuse "those dirs" (the whole never-touch list), but `quick-scan.ps1:44` `$blocked` only covers D:, `.claude`, `.claude-personal`, `fvm`, Roblox, `.minecraft` and Heroes of the Storm. Read-only modes, so wording only.

## Approach
Check each against its file; fix the code or reword the doc.

## Acceptance
Each item is fixed with a test where testable, or dropped with a one-line reason in this file.
