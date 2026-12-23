<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
<!-- duplicate-checked -->
# kickoff.py create may bypass the Shortcut create ground-check guard

**Type:** skill-improvement
**Origin:** ai
**Summary:** A sub can create a Shortcut ticket through `kickoff.py create` without the /ticket ground-check marker; check whether the guard hook covers it and close the gap if not.

## Why

Joe, 2026-11-30: "was the ticket skill even invoked" (sc-56943 was filed by a sub that ran `kickoff.py create` and never invoked /ticket). The text rule is now in `skills/ticket/SKILL.md` and `skills/zng-kickoff/SKILL.md`, but text is the only enforcement found.

## Goal

Filing a Shortcut story through `kickoff.py create` (and rewriting a description through `kickoff.py describe`) is blocked or gated unless /ticket was run, the same as a direct API create is.

## Context

- `hooks/shortcut-create-guard.py` denies creation without a fresh ground-check marker by matching the command string (mcp stories-create, broker api_write/cc_api, URL plus POST/-d curl, python POSTs). `kickoff.py create` does its POST inside the script, so the command string likely never matches. UNVERIFIED: run `python hooks/shortcut-create-guard.py` against a `kickoff.py create ...` command payload (or read its matcher list) to settle it.
- `skills/zng-kickoff/scripts/kickoff.py` has no marker check of its own. UNVERIFIED: grep it for `consume_fresh_marker` or the marker helper the guard uses.
- 2026-11-30 commit 8000acc made both skills say `create`/`describe` are transport only and route through /ticket; no behaviour changed.
- Writable scope of that session excluded `hooks/`, so the hook was not touched.

## Approach

1. Read `hooks/shortcut-create-guard.py` and test a `kickoff.py create` payload against it.
2. If it passes unblocked: either add a matcher for the `kickoff.py create` command, or have `kickoff.py create` call the same fresh-marker check before its POST (prefer the script check, since it also covers a call from inside another script).
3. Same question for `describe`, which already requires an approval record or `--approved-at`; decide whether it needs the marker too.

## Acceptance

- A `kickoff.py create` run with no fresh /ticket ground-check marker is refused with a message naming /ticket.
- With the marker present, create still works.
- A test in the hook or kickoff test suite fails without the change.

## Notes

- Related open todo pc-1387 touches the same `skills/zng-kickoff/SKILL.md`; keep edits separate.
- 2026-12-23 (/finish-todos G2), decided hook-side only: shortcut-create-guard.py now treats kickoff.py create and describe (and python calling cmd_create/cmd_describe) as a story write needing the ground-check marker, via runs_kickoff_write in hooks/_python_http_write.py; the denial names /ticket. Tests in hooks/test_shortcut_create_guard.py (string cases plus an in-process main() run with and without a marker), red proven with tools/red-check.ps1. describe spends a marker like create (Decided). Not done, by design: the in-script marker check in skills/zng-kickoff/scripts/kickoff.py (covers a call from inside another script); it belongs with the F1 lane (pc-1356 and pc-1384 own that file and its dirty SKILL.md). Stated limit: a kickoff.py call that a wrapper script makes is only seen by that script's own checks.
