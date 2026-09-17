<!-- Claim before executing: .claude/todos/.claims/ per close/ai-todos-format.md -->
# `prefilter-gate.sh` exits 0 while broken, so every macOS commit skips all three scans

**Type:** infra
**Origin:** ai

## Goal
A commit gate that cannot run must BLOCK the commit. `prefilter-gate.sh` currently fails open on
macOS, so the comment-noise, em-dash and secret scans have been silently skipped on every commit
made from Joe's Mac.

## Context
2026-09-18, during a `/disk-doctor` commit in `~/.claude`:

    $ bash ~/.claude/skills/commit/prefilter-gate.sh skills/disk-doctor/macos.md .claude/todos/868-....md
    prefilter-gate.sh: line 27: declare: -A: invalid option
    prefilter-gate.sh: usage: declare [-afFirtx] [-p] [name[=value] ...]
    prefilter-gate.sh: line 42: /Users/josipmuzic/.claude: syntax error: operand expected
    PREFILTER_EXIT=0

The bash-4 dependency itself is already filed (857, 860, 864). **This todo is about the exit
code, which those three do not mention.** `declare -A` (line 27) and the arithmetic at line 42
both fail, the script falls off the end, and the last command's status becomes the script's - 0.

That matters because `/commit` step 8 mandates chaining:

    bash ~/.claude/skills/commit/prefilter-gate.sh <files> && git commit -m "..." -- <files>

The `&&` is the whole safety mechanism, and a false 0 sails straight through it. So the chain is
not "gate, then commit" on this machine, it is "print two errors, then commit unconditionally".
Secret-scan is the one prefilter `/commit` marks as never-auto-resolvable (step 5a: "STOP, do not
auto-fix"), and it is among the three being skipped.

Note the contrast with `hooks/_hooklib.py`, fixed in this same session: when IT could not import,
every dependent guard printed `FATAL: ... blocking to avoid silently disabling this guard` and
refused to run. That is the correct shape. `prefilter-gate.sh` does the opposite.

Mac environment for reference: `GNU bash 3.2.57(1)-release (arm64-apple-darwin25)`, the stock
Apple build; there is no Homebrew bash on this machine (see the `mac-has-only-bash-3-2` memory).

## Approach
Fail closed first, THEN port. The two are separable and the first is a few lines.

- Add `set -euo pipefail` to `prefilter-gate.sh`, plus an explicit `exit` of the accumulated
  status at the end, so a `declare -A` failure or a syntax error can never surface as 0.
- Add an explicit bash-major-version check at the top: if `${BASH_VERSINFO[0]}` is under 4, exit
  non-zero with a one-line plain-English message naming the version found. That turns today's
  cryptic two-line error into a real, actionable block instead of a limp.
- Apply the same two treatments to `overlap-check.sh`, which `/commit` step 8 also chains and
  which has the same bash-4 dependency per todo 857.
- Only after those, do the actual bash 3.2 port (the associative-array removal) tracked by
  857/860/864 - dedupe against them rather than duplicating the work here.

Do NOT "fix" this by telling `/commit` to check the output text instead of the exit code. Step 8
already had that gap closed once (todo 356) precisely because reading output after the fact is
what let a flagged diff reach a commit.

## Acceptance
- `bash skills/commit/prefilter-gate.sh <any files>` under bash 3.2 exits NON-ZERO and prints a
  message naming the bash version requirement.
- Same for `skills/commit/overlap-check.sh`.
- A test asserts the non-zero exit when the gate cannot run, so it cannot regress to exiting 0.
- `/commit` step 8's `&&` chain verifiably stops before `git commit` on a machine where the gate
  cannot run.

## Already fixed (2026-09-18, same session, do not redo)
`hooks/_hooklib.py` and six guards (`dev-backend-guard`, `flutter-workdir-guard`, `pr-guard`,
`shell-content-write-guard`, `todo-duplicate-guard`, `ui-screenshot-reminder`) used PEP 604
`str | None` at import time, which macOS's stock Python 3.9.6 evaluates eagerly and rejects with
`TypeError: unsupported operand type(s) for |`. That took `ci/run_all.py` from 16 of 21 hook
suites failing to 21/21 passing. Fix was `from __future__ import annotations` in each file.
Open question left behind: the repo has never stated a minimum Python version, and that ambiguity
is what allowed PEP 604 in. Decide the floor and enforce it (a CI check, or a version guard in
`_hooklib`) so this cannot recur.
