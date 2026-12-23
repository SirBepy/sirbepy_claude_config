<!-- Claim before executing: .claude/todos/.claims/ per close/ai-todos-format.md -->
<!-- cleanup: last-checked 2026-11-21, complexity=HARD, worth=5, reconfirm-count=1, content-hash=3833b708 -->
<!-- duplicate-checked -->
# /commit: an orchestrator committing its builders' work pastes hunk-ranges output wholesale as --own-range

**Type:** skill-improvement
**Origin:** ai
**Summary:** When a session commits files its own subagents wrote, the foreign-hunk check is satisfied by piping every hunk back in, which proves nothing; give that case an honest path.

## Goal

`/commit` step 8 has a documented, checkable way to claim "every hunk in these files was written by this session's own subagents" instead of the current workaround.

## Context

- `skills/commit/SKILL.md` step 8 says of `hunk-ranges.sh`: "keep only hunks this session wrote, never pass the whole line on trust".
- 2026-11-12, `claude_usage_in_taskbar`, one orchestrator session with 12 builder dispatches and 13 commits: with 6 live session markers `commit-pathspec.sh` refused every commit as UNVERIFIED, and each time the session ran `R=$(bash hunk-ranges.sh <files> | grep '^--own-range')` and passed `$R` straight back. That is "the whole line on trust" by construction. The files really were the builders' (the orchestrator read the diffs of the risky ones: `boot.rs`, `methods/mod.rs`, `permission-modal/index.ts`), but nothing in the flow checked it for the rest.
- A builder cannot commit itself in that repo (memory `project_builder_dispatch_hits_two_blocks`), so barrier-mode commits by the orchestrator are the normal case there.

## Approach

Options, pick one in `skills/commit/SKILL.md` and `commit-pathspec.sh`:
1. A `--own-files-since <sha>` claim: the orchestrator records HEAD before dispatching a builder; a file that was clean at that sha and whose only dirtiness appeared since is accepted whole when no other live session's marker predates... (needs a way to see which session touched a file: there is none today, so this stays a declared claim, but one line instead of a pasted range list, and the commit report says "declared, not verified").
2. Have the builder emit its own hunk list in its report (it knows what it wrote) and the orchestrator pass exactly that.
3. Leave the mechanism and add a rule: before pasting, run `git diff --stat` and name in the commit report which files were diff-read and which were taken on the builder's word.

## Acceptance

- The skill text names the orchestrator case and what to do, and a run that pastes `hunk-ranges.sh` output unread is either impossible or shows up in the commit report.

## Notes

- 2026-12-23: option 1 built as a declared claim: commit-pathspec.sh --own-files <file>[,..] trusts the named files past the 2-marker UNVERIFIED gate but prints '[own-files] DECLARED, NOT VERIFIED: <files>', and SKILL.md step 8 'Committing a builder's files' tells the orchestrator to diff-read risky files and name read vs taken-on-word in the commit report. 4 new cases in test_commit_pathspec.sh (red against the old script: unknown argument; green after). Suite run under a bash 5 copy (Mac has 3.2): 5 failures, all macOS/Windows-path env cases outside this change.
