<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
<!-- duplicate-checked: pc-0037, 0364, 0373, 0392 and 0409 are done and about missing markers, none about auto mode refusing a rewritten call -->
# dispatch-preamble-guard's input rewrite makes auto mode refuse the Agent call

**Type:** skill-improvement
**Origin:** ai
**Summary:** A subagent dispatch that the preamble hook fills in goes through on the first try in auto mode.

## Goal

A READ-ONLY reviewer dispatch costs one call, not a refusal plus a retry.

## Context

2026-12-02, a Conductor sub in claude_conductor (session 19b6d185): an Agent call whose prompt began with `READ-ONLY DISPATCH` but carried neither the staging line nor the `run_in_background` FORBIDDEN line was refused with "The server-side auto mode classifier gave no verdict for Agent: a hook changed this call's input after auto mode reviewed it". The refusal quoted an input with the canonical preamble appended, and asked for the call to be issued again with exactly that input, which then passed. A second dispatch in the same session whose prompt already held "Leave all changes unstaged. Never run `git add`. run_in_background is FORBIDDEN: The harness auto-backgrounds any command past 120 seconds, so wait for the result." was not refused.

UNVERIFIED: that `hooks/dispatch-preamble-guard.py` (autofill, `updatedInput`, around line 201) is the hook that changed the input. Check which PreToolUse hooks on Agent emit `updatedInput`.

The retry also means the model retypes the whole prompt plus the appended preamble, thousands of output tokens.

2026-12-07, a zng-app gate sub: same refusal on 3 parallel checker dispatches, and the quoted rewritten input had non-ASCII text mangled (`STIĹ˝E SLOPÄŚINA` came back as `STIÄąËťE SLOPĂ„ĹšINA`, UTF-8 read as cp1250). So the hook also corrupts non-ASCII prompts: a checker verifying a Croatian draft reads garbled text. Fix the hook's stdin/stdout encoding too.

## Approach

Either have the autofill deny with the exact missing lines when the permission mode is auto, or make a READ-ONLY DISPATCH prompt pass unchanged (nothing to stage), and make the Conductor sub prompt's "passes the first time" sentence true.

## Acceptance

- In auto mode, an Agent call with only `READ-ONLY DISPATCH` as its preamble is not refused for a changed input.

## Notes

- 2026-12-23 (/finish-todos G4): dispatch-preamble-guard.py no longer rewrites via updatedInput. A bare READ-ONLY DISPATCH passes unchanged (a staging/commit line or a run_in_background-FORBIDDEN paraphrase still denies); any other missing marker or model is denied with the exact lines to append (fill_lines()). stdio forced to UTF-8. Tested in hooks/test_dispatch_preamble_guard.py, red-checked via tools/red-check.ps1. Trade-off: outside auto mode a bare non-read-only dispatch now costs one denial instead of a silent rewrite. Same auto-mode hazard exists in hooks/cargo-test-pipe-guard.py:343 (updatedInput on Bash), not touched here.
