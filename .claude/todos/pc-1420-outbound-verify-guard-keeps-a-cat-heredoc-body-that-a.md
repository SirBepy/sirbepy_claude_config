<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
<!-- duplicate-checked: Read pc-1410: its item 3 asked to stop denying an inert commit-message heredoc; this is the opposite gap that its fix (a79d4f1) opened, an executed heredoc now treated as inert. pc-1278 covers commit-guard, a different hook. The shell-write-guard todos are a different hook. -->
# outbound-verify-guard keeps a cat heredoc body that a surrounding eval or pipe executes

**Type:** task
**Origin:** ai
**Summary:** The kickoff detector sees a kickoff call hidden inside a quoted-tag cat heredoc that eval or a pipe to bash runs.

## Goal

`without_inert_heredoc_bodies` in `hooks/_hooklib.py` keeps the heredoc body whenever the heredoc's output is executed: the heredoc sits inside `$(...)`, a backtick or a parenthesised group whose output feeds `eval`, `bash`, `sh` or a pipe to one of them.

## Context

Found by the push-gate correctness review of a79d4f1 (2026-12-26), which fixed pc-1410 item 3. `cat`, `git` and `gh` count as inert receivers, and the receiver is read from the text before the heredoc split at `$(`, a backtick and `( ; & |`. The reviewer reported (at e70cb4d) that `eval "$(cat <<'EOF'\npython <kickoff script> create ...\nEOF\n)"` strips to `eval "$(cat <<'EOF'\n)"`, and `(cat <<EOF ... EOF\n) | bash` strips the same way, so the kickoff detector in `hooks/outbound-verify-guard.py` (`detect_shell`) misses a call that really runs. e70cb4d rescues only unquoted tags whose body holds `$(` or a backtick. The REST and gh readers still see the full text. UNVERIFIED: the two shapes were reported by a subagent; rerun them first.

## Approach

Before treating a cat/git/gh heredoc as inert, look at what consumes its output: when the heredoc is inside a command substitution or a group whose result is passed to eval or piped into a shell, keep the body. Add both shapes above as tests in `hooks/test_outbound_verify_guard.py`.

## Acceptance

- Both shapes above are flagged by the kickoff detector in a test that fails on current master.
- An inert `cat <<'EOF' > file` and the pc-1410 item 3 commit-message heredoc stay unflagged.
- `python ci/run_all.py` passes.
