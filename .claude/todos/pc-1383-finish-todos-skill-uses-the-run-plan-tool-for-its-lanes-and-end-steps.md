<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
<!-- duplicate-checked: grepped the backlog for run_plan and finish-todos; none covers it. Split out of claude_conductor todo pc-1804 step 7 (needs Joe's OK to edit ~/.claude) -->
# /finish-todos uses the run_plan tool for its lanes and end steps

**Type:** skill-improvement
**Origin:** dev
**Summary:** `skills/finish-todos/SKILL.md` makes one `run_plan` call per run instead of chaining lanes with `after` and keeping the plan in the main chat's head, so a compaction or an ended turn never drops the thread.

## Why

Joe, 2026-11-20 (claude_conductor pc-1804): a /finish-todos run stalled because the main chat ended its turn after one wave: nothing woke it on a clean sub finish, family state listed only live subs and `write_plan` is turn-scoped, so a compaction dropped the thread. The Conductor app now holds the plan itself (`run_plan` MCP tool, claude_conductor steps 1-6 of pc-1804, proven live 2026-11-21).

## What exists (claude_conductor, merged)

- `run_plan {action: create|status|add|done|skip|stop, title, goal, steps: [{id, title, owner: sub|main, after: [ids], todo_ids, spawn: {...the spawn_chat brief...}}]}`. A sub step starts by itself when the steps it waits for are done; a main step (review fix-up, release) turns `ready` and wakes the chat; the run's end wakes the chat once; the plan text rides the compaction focus and the respawn handover. One run is open per main chat. Details: `docs/architecture/subchats.md` run plan bullet in the claude_conductor repo.
- The dashboard's Run card is off by default (Joe 2026-11-21, pc-1825 folds its content into the merged Plan card); the daemon side works without it.

## Goal

`/finish-todos` creates the whole queue as one run: each todo lane a sub step (its `spawn` brief written now), the per-commit review and the test/gate steps as later steps (the review as a gate sub, decided 2026-11-20), and the chat's own judgement steps (triage of review findings, release) as `owner: main` steps. After a wave the skill ends its turn and waits for the daemon's wake instead of polling.

## Approach

1. Read `skills/finish-todos/SKILL.md`, `queue.md`'s shape in `templates.md`, and the claude_conductor tool description (`src-tauri/src/mcp/tool_schemas_subchat.rs`, `run_plan_schema`).
2. Replace the by-hand `after` chaining and the wave loop with `run_plan create`; keep `queue.md` as the human-readable mirror, written from the tool's `status` view, and read `run_plan status` first after a `/respawn` or compaction.
3. Keep the rule that a lane that ends blocked is judged by the main chat (`skip` or `add` a fix lane), and that a `done` main step is closed with `run_plan done`.
4. Run `/rate-it` on the edited text against the old one before committing; behavior outside the run plan must not change.

## Acceptance

A `/finish-todos` run over 3+ todos is started with one `run_plan create`; the main chat can be compacted or respawned mid-run and the skill resumes from `run_plan status` without a manual wake.

## Open questions

Written by /finish-todos on 2026-12-23. The next run opens with these.

- [ ] [TOOLING] The claude_conductor repo (`src-tauri/src/mcp/tool_schemas_subchat.rs`, `run_plan_schema`) is not on the Mac, so the tool's real schema could not be read. Do this todo on the PC (or clone the repo here) and read that file first.

## Notes

- Needs Joe's OK in that session before editing `~/.claude` (global CLAUDE.md: no global work from a project session).
