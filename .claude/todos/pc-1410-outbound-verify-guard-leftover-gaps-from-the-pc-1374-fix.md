<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
<!-- duplicate-checked: pc-1374 (done) fixed the sibling gaps; these are the ones its reviewers found and it left open -->
# outbound-verify-guard leftover gaps from the pc-1374 fix

**Type:** task
**Origin:** ai
**Summary:** Close four small gaps in `hooks/outbound-verify-guard.py` that the pc-1374 review rounds found and did not fix, and decide whether to split the kickoff detector into its own module.

## Goal
Each gap below has a test in `hooks/test_outbound_verify_guard.py` that fails without its fix.

## Context
Found by sonnet reviewers on the pc-1374 diff (2026-12-23). All four predate that diff or sit at its edge; the guard fails closed, so the first is the only one that lets a post through.

1. A variable script inside a shell string is never scanned: `K='python /x/kickoff.py'; bash -c "$K comment 1 --body-file F"` (also `eval "$K ..."`, `sh -c`). `kickoff_calls` reads a whitespace token only when it contains the literal `kickoff.py`. Fix: when the command mentions the script path in a variable, also scan nested shell strings for `$VAR <word>`.
2. `python /x/kickoff.py comment 1 --help` is denied: only `args[0]` is checked for `-h`/`--help`, so help after the story id is gated and then fails with no body file. argparse would just print help.
3. A commit-message heredoc that names the call is denied when it sits inside `$(cat <<'EOF' ... python kickoff.py comment 1 ... EOF)`: the inner `cat` head is not a reader, so it counts as a run (and the label prints twice).
4. Structure: the guard is over 1000 lines. Splitting the kickoff detector into `hooks/_outbound_verify_kickoff.py` is cheap now; `skills/grill/grill_dump.py` (1601 lines) and `skills/zng-kickoff/scripts/kickoff.py` (about 1000) run under `python -I`, so a sibling import there needs a `sys.path` insert; `grill_dump.py git_outcome` is only called by tests.

## Approach
Items 1 to 3 first, each with a red test, then decide item 4 with Joe.

## Acceptance
`python ci/run_all.py` passes on a machine with Python 3.10+ (the Mac needs `/opt/homebrew/bin/python3.13`).
