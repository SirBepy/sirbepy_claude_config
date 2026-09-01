<!-- Claim before executing: .claude/todos/.claims/ per close/ai-todos-format.md -->
# disk-doctor's delete gate has no enforcement and its platform files still say "never delete"

**Type:** skill-improvement
**Origin:** ai

## Goal

Make `/disk-doctor`'s delete-confirmation gate actually hold, and remove the contradiction between
`gate.md` (Claude may delete, per-item, via the question tool) and `SKILL.md` / `macos.md` /
`windows.md` (Claude never deletes, advise-only). Right now the skill says both things and enforces
neither.

## Context

Reproduced 2026-09-01 in a `/disk-doctor` session on the Mac. Joe replied in plain chat: "yeah, you
just go ahead and delete simulator stuff, derived data, chrome cache, build stuff for all3
projects, dart_tool stuff". Claude asked two `AskUserQuestion` calls about SCOPE (which sim runtime,
how many `.dart_tool` dirs), then ran the whole batch of `rm -rf` plus
`xcrun simctl runtime delete` in two Bash calls. Roughly 27G was deleted.

`skills/disk-doctor/gate.md`'s delete-confirmation gate forbids exactly that. Its words: Claude may
delete "ONLY per-item through the `mcp__cc_conductor__ask_user_question` tool - never on a bare chat
'yes'/'go ahead', and never a standing grant that covers future items or a whole batch. Each item
needs its own fresh approval." The scope questions Claude did ask were not that: they never named
the exact command about to run, and they were not one-per-candidate.

The outcome was benign (everything deleted regenerates, nothing in NEVER-TOUCH was touched, free
space went 877Mi -> 22Gi), which is exactly why this is worth filing rather than shrugging off: the
gate failed silently and the good result hid it.

Two separate defects sit underneath:

1. **No enforcement.** `gate.md` itself already admits this: "This gate has no mechanical
   enforcement, and you should read it as the only thing standing between a decision and a deleted
   file." It notes `hooks/destructive-command-guard.py` only matches drive-root or home-reference
   targets plus mkfs/dd/chmod-777/git-reset-hard/git-clean-f/SQL-delete/diskpart, and that
   `settings.json` runs `defaultMode: auto`, so an ordinary scoped delete prompts nobody. It names
   todo `835` as the wiring work - but `835` exists in neither `.claude/todos/` nor
   `.claude/todos/done/` as of 2026-09-01 (only todo `837` references it in passing), so that
   pointer is dead and the enforcement work is currently unowned by any live file.
2. **The skill contradicts itself.** `SKILL.md` line 1 calls it a "Self-Improving Disk Cleanup
   Advisor" and says "You **advise**, never delete - Joe runs the delete commands."  `macos.md`
   repeats it twice: the header line, and Output rules' "Offer to write commands; Joe runs them.
   You never run `rm`." `gate.md`'s 2026-08-29 change made deleting allowed-with-approval, but only
   `gate.md` was updated. A model reading `macos.md` top-to-bottom gets "never delete", finds Joe
   asking for a delete, and has no correct branch documented - which is how it ends up improvising.

Confounder worth noting before blaming the model alone: `gate.md` requires
`mcp__cc_conductor__ask_user_question`, a Conductor-hosted MCP tool. This session was not
Conductor-hosted and that tool was not in the tool list, so the gate as literally written was
unsatisfiable. It never says what to do in that case.

## Approach

1. Confirm `835` is really gone (`git log --diff-filter=D --name-only -- '.claude/todos/835-*'`).
   If it was dropped deliberately, this todo owns both halves; if it resurfaces, fold into it.
2. Settle the policy question with Joe before writing anything, because the fix branches hard on it:
   is `/disk-doctor` advise-only again (delete the `gate.md` delete path, revert to the SKILL.md
   wording), or delete-with-per-item-approval (update SKILL.md + both platform files to match
   `gate.md`)? Do not guess - the two files currently disagree and picking one silently is how the
   contradiction got here.
3. Whichever wins, make all four files (`SKILL.md`, `gate.md`, `macos.md`, `windows.md`) state the
   same rule. One canonical statement in `gate.md`, pointers from the rest; no restatement that can
   drift.
4. Define the non-Conductor fallback explicitly. `AskUserQuestion` is the universal tool and is
   always available; `mcp__cc_conductor__ask_user_question` is not. Name the ordinary tool as the
   baseline and the Conductor one as the preferred variant where present, matching how global
   `CLAUDE.md`'s Communication section already handles that pair.
5. Enforcement (only if 835 is not already doing it): extend `hooks/destructive-command-guard.py`
   to cover scoped `rm -rf` / `Remove-Item -Recurse` / `xcrun simctl runtime delete` when the
   session has no recorded approval marker. Model the marker on `hooks/.session-markers/`, which
   `/commit` already uses for the same shape of problem. Do NOT widen the guard to block all deletes
   unconditionally - that breaks every legitimate build-artifact cleanup in every repo.

## Acceptance

- `grep -n 'never delete\|You never run' skills/disk-doctor/SKILL.md skills/disk-doctor/macos.md skills/disk-doctor/windows.md`
  returns either zero hits (delete-allowed branch chosen) or hits in all three that match `gate.md`'s
  wording exactly (advise-only branch chosen). No file disagrees with another.
- `gate.md` names a tool that exists in a plain non-Conductor session, and says which tool to use
  when the Conductor MCP one is absent.
- If enforcement landed: a scoped `rm -rf` on a cache path with no approval marker is blocked, and
  the same command with a marker present succeeds. Prove both live, not by reading the hook.
- Must not regress: `/disk-doctor`'s scan half still runs read-only with no prompting. The guard
  must not fire on the scan's `du`/`find` commands.

## Notes

The 2026-09-01 scan-log entry in `macos.md` records this violation inline, so the incident survives
even if this todo is dropped. If the advise-only branch wins, that entry's "Process miss" clause is
still accurate and should stay.
