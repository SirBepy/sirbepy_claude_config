<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
<!-- duplicate-checked: the guard's hits are about other skills and only share common words; none is about time estimates -->
# Find or build a skill that makes Claude better at estimating time

**Type:** task
**Origin:** dev
**Summary:** Look for existing skills, or write one, that makes Claude's time estimates more accurate.

## Why

Joe, 2026-12-07, on a direction-talk card in the never-say-it-twice project: "Lets not abandon anything / You're notoriously known to be bad at time estimates / Speaking of / Add a to-do for me in the ~/.claude that we should look for skills or make our own that makes you better at estimating time".

## Goal

Either an audited third-party skill or an own skill that grounds Claude's duration estimates in something measured (past runs, timestamps in transcripts or sub histories) instead of guessing.

## Approach

1. Search for existing skills or plugins; audit any candidate with `/supply-chain-audit` before adopting.
2. If none fits, write one with `/bepy-skill-creator`.

## Acceptance

- A decision (adopt or build) put to Joe, and the chosen skill in place or declined.

## Decided

- 2026-12-23 (Joe, /finish-todos card): search existing skills first; audit any candidate with /supply-chain-audit before adopting.

## Notes

- 2026-12-23: Joe's card answer is the approach: existing skills first, /supply-chain-audit on any candidate, build only if none fits.
