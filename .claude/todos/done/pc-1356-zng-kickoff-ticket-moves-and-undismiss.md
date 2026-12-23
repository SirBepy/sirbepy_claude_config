<!-- cleanup: last-checked 2026-11-21, complexity=HARD, worth=6, reconfirm-count=1, content-hash=8e8f2415 -->
# zng-kickoff: let chats move tickets themselves, add an un-dismiss command

<!-- duplicate-checked: hits cover unsent drafts, a story subcommand, and peer relays; none covers ticket state moves or undismiss -->

**Type:** skill-improvement
**Origin:** ai
**Summary:** Make /zng-kickoff's work-chat and gate briefs move Shortcut tickets (In Progress at pickup, Testing after push) without asking, and give kickoff.py a way to undo a mistaken ticket-dismiss.

## Why

On 2026-11-10 the zng-app hub (session 7daf0832) wrote gate briefs that said "never move tickets". That followed the skill's Never list: "Never posts a Shortcut comment or changes ticket state without the dev's OK". Both gates pushed and left sc-56652 and sc-56695 in their old state. Joe asked: "why would i move it? why not you?" The zng-app memory `feedback_claude_moves_tickets_after_push.md` now records the rule: normal-flow state moves need no per-ticket ask, and comments still need approval. zng-app todo pc-0270 covers the same complaint from the pickup end (tickets never moved to In Progress).

On the same day, the triage subagent ran `kickoff.py ticket-dismiss 56621 --reason "x"` by accident. kickoff.py has no undismiss command, and the state file must not be hand-edited. The ticket stayed hidden from `tickets` until a later chat re-dismissed it with a real reason.

## Goal

- The SKILL.md Never list and the spawn-prompt constraints treat two things differently. A state change in the normal flow is allowed: To Do -> In Progress at pickup, and -> Testing (id 500018257) after push. A comment still needs its exact text approved.
- `kickoff.py ticket-undismiss <id>` (or `ticket-dismiss --undo`) removes a dismissal.

## Context

- Skill: C:\Users\tecno\.claude-personal\skills\zng-kickoff\SKILL.md (Never section, spawn-prompt constraint list, triage step 5)
- Script: C:\Users\tecno\.claude-personal\skills\zng-kickoff\scripts\kickoff.py
- State: ~/.claude/state/zng-kickoff/tickets.json

## Approach

Edit the Never bullet and the spawn constraints bullet. Add a subcommand next to `ticket-dismiss` that deletes the entry. Add a test if kickoff.py has tests.

## Acceptance

- A fresh hub's gate and work-chat briefs move tickets without a card.
- `kickoff.py ticket-undismiss 56621` makes the ticket show up in `tickets` again.

## Notes

- Done 2026-12-23: kickoff.py ticket-undismiss added (state file only, tested; red-check confirmed); SKILL.md Never list and spawn constraints now pre-approve normal-flow moves (In Progress at pickup, Testing after push) and keep comments gated. The pickup move and post-push Testing move text were already in the skill; this pins them as standing exceptions and forbids 'never move tickets' in briefs.
