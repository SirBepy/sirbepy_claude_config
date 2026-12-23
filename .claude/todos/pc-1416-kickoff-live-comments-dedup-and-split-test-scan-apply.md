<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
<!-- duplicate-checked: pc-1387 is about comment state handling, this is a helper dedup; pc-1272 is about red-check wording -->
# kickoff.py live_comments helper has two inline copies, and test_scan_apply.py mixes two modules

**Type:** task
**Origin:** ai
**Summary:** Use `live_comments(story)` where kickoff.py still repeats its expression, and optionally split the 494-line release-backfill test file.

## Goal
Collapse the duplicate expression onto the helper; split the test file only if it keeps growing.

## Context
Found by the push-gate code-check over origin/master..HEAD (2026-12-23).
- `skills/zng-kickoff/scripts/kickoff.py:1091` adds `live_comments(story)` (sorted non-deleted comments by `created_at`). The same inline expression remains at `kickoff.py:826` (`cmd_eligible`) and `kickoff.py:926` (`print_story`). Not applied in the gate: `test_kickoff.py` was not confirmed to reach those two lines.
- `skills/zirtue-release-backfill/scripts/test_scan_apply.py` is 494 lines: apply tests (`RejectionTest`, `MergeTest`, `ApplyGuardsTest`, `ClientRetryTest`) and scan tests (`ScopeTest`, `DiscoveryTest`, `ScanEndToEndTest`, `DeployBranchTest`) share `FakeShortcut`. Low value.

## Approach
Replace both inline copies with `live_comments(s)` (move the helper above its first use), run `python skills/zng-kickoff/scripts/test_kickoff.py`. Split the test file into `test_apply.py` and `test_scan.py` with `FakeShortcut` in a shared helper only if wanted.

## Acceptance
`test_kickoff.py` passes and a grep for the inline expression finds only the helper; the split, if done, keeps all 48 tests running.
