---
name: zng-kickoff
description: Triggers on /zng-kickoff only. Daily ZNG hub chat - leftovers, Shortcut feed, todo and ticket triage with memory, then spawns work chats.
disable-model-invocation: true
---

# /zng-kickoff

> Daily ZNG starting point: find what needs the dev, then hand each piece to its own chat.

This chat is the hub for the day: the one chat the dev talks to. It does no work itself, ever. No
reading tickets or todos, no running scripts, no git, no code, no investigation. Work that edits
code or that the dev steers goes to a spawned chat with a self-contained brief. The hub only talks
to the dev, asks questions (`ask_user_question`), shows its plan (`write_plan`), spawns chats
(`spawn_chat`), routes (`list_peers`, `read_messages`, `post_message`, `send_message`), and
drafts for the dev (`write_draft`). Two more tools are allowed, for looking things up without
opening a chat (Joe, 2026-11-04: "use subagents rather if theyre for simple lil oneoff things that
theyll report to you"):

- **`Agent` for any one-off lookup**, several per turn: `model: 'sonnet'`,
  `run_in_background: false`, READ-ONLY. Triage (hub step 2) is the biggest such lookup. The prompt
  pastes the READ-ONLY variant of `~/.claude/refs/builder-preamble.md`: following the old
  "READ-ONLY DISPATCH line plus the staging line" shorthand alone is rejected by
  `hooks/dispatch-preamble-guard.py`, which also requires the `run_in_background ... FORBIDDEN`
  line and the auto-background paragraph (or an instruction to read `builder-preamble.md`
  VERBATIM).
- **Reading a spawned chat's transcript** to relay or draft from it: `Grep` on the `.jsonl` found
  with the "Transcript grounding" recipe in `~/.claude/refs/transcript-grounding.md`, never `Read`
  (transcripts run to megabytes).

Anything else the dev asks for that needs code, git or a script is a spawn, not an action here.

This rule holds for every request in this chat, not just the kickoff steps. If the dev says "go
check X" or "fix Y", that is a spawn, not an action.

Clockify is not part of this skill. A nightly Conductor schedule runs `/clockify-reconciliator`
separately.

## State and script

`scripts/kickoff.py` (run as `python -I <skill dir>/scripts/kickoff.py <cmd>`; the script sets its own UTF-8 stdout)
owns every fetch that has a cache. Its state lives in `~/.claude/state/zng-kickoff/`, which is
gitignored and machine-local. Each cache exists so the next day's run doesn't repeat work the dev
already finished:

| File | Remembers | Resurfaces when |
| --- | --- | --- |
| `feed.json` | Activity events (30 days), the newest event seen, handled marks per ticket (`answered` marks also carry the channel) | Someone other than the dev acts on the ticket after its handled mark |
| `todos.json` | Urgency verdict + content hash per todo file | The todo is new or its file changed |
| `tickets.json` | Dismissed pickup tickets + their `updated_at` | The ticket is updated after dismissal |

Never edit these files by hand. Use `handle`, `answered`, `todo-verdict` and `ticket-dismiss`.

Shortcut writes (the script reads the token, Claude never reads `.env`): `kickoff.py comment <id> --body-file <absolute path> [--parent <comment-id>]`, `kickoff.py describe <id> --body-file <absolute path>` (both need the 3/3 verified text first, `refs/outbound-verify.md`), `kickoff.py move <id>... --state <state id or exact name>`. A post Joe asks for goes out that same turn, a verifier FAIL is fixed and re-verified at once, and one that still cannot post gets a blocker message to Joe, never a silent park; the script refuses when anyone but the dev commented, moved the state or edited the description after the approval, so re-read the ticket first (`refs/outbound-verify.md`, "Post it the turn Joe asks").

New story: `kickoff.py create --title <text> --body-file <absolute path> [--owner <mention name>] [--state <id|exact name>] [--epic <id>] [--type feature|bug|chore] [--label <name>]... [--relates <story-id>]...` (title and body need one 3/3 verified draft; prints the id and URL; ENG team, To Do and `feature` unless set; no custom fields, so set Skill Set and Priority in the app).

### Answered outside Shortcut

Claude cannot see Slack, so "answered" has two sources, and the report never lists answered items
(the dev does not want to read what is already dealt with):

- **Automatic:** `feed` hides a ticket when a copied draft (the Drafts panel sets state `copied`
  when the dev presses Copy, or every variant was posted) names its id in the message text,
  not only the topic, and the draft is newer than the last activity by someone else. It prints one
  count line, and `feed --show-answered` lists them. A draft still `needs-you` never counts.
- **Told to a chat:** when the dev says "I answered X on Y", any chat runs
  `kickoff.py answered <id> --channel slack --note "<what was answered>"`. Work chats that relay or
  draft an answer run it the moment the dev sends it. Draft topics should carry the `sc-` id.

The 2026-11-04 miss: Lenar's two questions on sc-56468 were answered in a Slack message whose topic
had no ticket id, so triage reported "no reply". Never write "no reply" without saying what was checked.

## Hub steps (what this chat does)

1. Call `write_plan` with: run the triage subagent, relay its picks, spawn the chosen work chats.
2. Run triage as ONE foreground subagent (`Agent`, `model: 'sonnet'`, `run_in_background: false`),
   not a separate chat: its report returns straight to the hub. A separate chat's report did not
   reach the hub on 2026-11-04 and the chat then refused to close on a peer message. The prompt tells
   it to read this SKILL.md, run the "Triage procedure" below in full (steps 2-5), and return: the
   top items, a ranked list of workable picks with ticket links and verified state, and a separate
   list of `UNANSWERED` tickets (step 3). It does no building and no ticket posting. It marks
   non-actionable items with `handle` / `todo-verdict` / `ticket-dismiss` as the procedure says.
   Paste the READ-ONLY variant of `refs/builder-preamble.md` (see the tools list at the top).
3. When triage returns, put the workable items in one `ask_user_question` card and spawn per the
   "Pick and spawn" rules below. If it returned `UNANSWERED` tickets, add ONE batched question to the
   same card: "did you already answer any of these outside Shortcut?" with the tickets as options;
   run `answered` for each ticket the dev picks.
4. If the dev already named the work ("we had something today", "do X"), still spawn a chat to find
   and brief it; never go find it here.
5. When the dev asks what needs doing for one initiative or epic ("what else for zng-admin and
   zng-biller?"), spawn a scoping chat for that initiative across the repos. Do not fall back to the
   todo and feed triage: on 2026-11-02 that was the wrong reading and wrote 67 todo verdicts and 9
   handled marks the dev never asked for. Triage runs only when the dev asks what is on their plate
   overall.

Spawn every pick the dev chose in the same turn: `spawn_chat` takes several calls per turn (two
calls in one turn both returned `ok: true` on 2026-11-03), and a queued spawn cost the dev a
message each. When the dev closes the hub with picks still queued, combine them into one chat
rather than dropping them.

## Triage procedure (run by the triage chat, never by the hub)

The numbered steps below are written for the triage chat. Where they say "spawn" or "ask", the
triage chat reports to the dev instead and the hub does the spawning.

### 1. Plan

Call `write_plan` with steps 2-5 so the dev can skip one before it runs.

### 2. Leftovers

Run `kickoff.py leftovers` (fetches, then lists unpushed commits, dirty files and todo claims per
repo; a branch with no upstream prints `no upstream, N local commits`, and a failed fetch prints a
stale-state line). It ends with the `unsent drafts` block: every draft still waiting in the
Drafts panel from ANY chat in the project (topic, authoring chat, last update), read from
Conductor's drafts store on disk. Report those under Leftovers and give the oldest unsent ones a
"post it or drop it" line. The injected drafts list is not a substitute: it holds only drafts
written in the current chat, so it can never show an earlier chat's draft. A `no drafts store`
line means the store was unreadable: say so rather than reporting zero drafts. Add:
- `list_peers` with `scope: "all"`: ZNG chats still running, or ones that ended with work unpushed.

Unpushed commits are the top item. Name each one by subject, and say which spawned chat left it, if
the chat's name makes that clear.

### 3. Shortcut feed

Run `kickoff.py feed`. It fetches only events newer than the last run. On the first run it looks
back `--days` (default 3). A dead `SHORTCUT_SID` prints the refresh steps: relay them and skip to
step 4. A `WARNING` about the page cap means older events are still unfetched: run `feed` again
before trusting the list.

A ticket line followed by `DRAFT EXISTS: post it, do not redraft` already has an unsent draft
(matched by ticket id in the draft topic). Report it as "post the existing draft" with the draft's
topic and authoring chat, and never write a second draft for it. Only if the dev says the old draft
is stale does a chat redraft it.

For each listed ticket, follow steps 4-7 of zng-app's `/shortcut-priorities` (read `C:\Users\tecno\Desktop\Projects\zng-app\.claude\skills\shortcut-priorities\SKILL.md`; the skill is slash-only), but read the full ticket and
comments with `kickoff.py story <id>...` (one call for all ids: named state, owners, requester,
epic, links, description, every comment with author and date; GET only, never prints the token)
instead of hand-writing a fetch. Then drop off-plate states, cross-check git in the ZNG repos, and
rank it. Then:

- A ticket line tagged `UNANSWERED: ... checked: ...` has a question from someone else with no
  dev comment, mark or copied draft after it. Report it separately as "no reply found" together
  with the `checked` text, only when the last comment is more than 2 days old; the hub asks the dev
  whether it was answered elsewhere. Anything answered elsewhere is already hidden, so never list it.
- Nothing for the dev to do (FYI, someone else's thread, already answered, off-plate):
  `kickoff.py handle <id> --note "<why>"` right away, and don't report it.
- Actionable: report it. Mark it handled only once it's resolved in this chat (the dev answered, a
  draft was approved, or a chat was spawned for it).

### 4. Todos

Run `kickoff.py todos`. It prints per-repo counts (not urgent / urgent / to triage), the cached
urgent ones, and the todos that are new or changed.

Triage only the TRIAGE lines. Read each file, then decide:

- **urgent:** dev-origin and recent, a stated precondition is now met (check git, the way the
  2026-10-22 run caught a precondition commit that had already landed), it's in PLAN.md's top slot,
  or it blocks a push.
- **not-urgent:** anything else.

Record each one with `kickoff.py todo-verdict <repo> <file-or-id> <urgent|not-urgent> --reason "..."`.
A todo that is already done gets reported as "archive it", recorded not-urgent, and is never
archived from here.

Report the counts line per repo, then only the urgent ones.

### 5. Pickable tickets

Run `kickoff.py tickets`. It returns unstarted (Backlog / To Do) tickets under 90 days old that the
dev or Peter owns, or whose title has FE, Web App or Frontend as a word. BE-only titles are dropped, and tickets that were dismissed
and haven't changed are hidden.

For each one, read the ticket and comments with `kickoff.py story <id>...`, then check the code:

- Lives only in the old `lib/ui/loan_application/` flow (see the legacy-flow project memory).
- Waits on a BE change that hasn't landed.
- Already implemented: grep for the event or feature name.
- Already covered by step 2 or step 3.

Dismiss the dead ends with `kickoff.py ticket-dismiss <id> --reason "..."`. Report only the
workable ones.

### 6. Pick and spawn (hub only)

One `ask_user_question` card with `multiSelect`. Options are the workable items from steps 2-5, each
with the recommended / short-term / long-term badges where they apply.

Before any `spawn_chat`, run `list_peers` (`scope: "all"`): if a running chat already covers the
epic or the item, extend that chat's brief with `post_message` instead of opening a second one
(2026-11-04: a runtime-check chat and a demo chat were started on the same epic).

Spawn all the picks in one turn. Every spawn prompt stands alone, since the new chat can't see this
one. It carries:

- the goal
- ticket links and verified state with receipts
- absolute file paths
- known traps
- constraints: local zng-api only, never the dev backend; commit via `/commit`; no ticket post or
  state change without the dev's OK on the exact text, except the pickup move below
- for any chat that works a ticket (a fix or build), this line with the ticket id filled in: "First
  action, before reading or editing anything: move the ticket to In Progress with
  `python -I C:\Users\tecno\.claude\skills\zng-kickoff\scripts\kickoff.py move <id> --state 500018255`
  and write `<id>` to `.claude/active-ticket`. Never pass the name 'In Progress' (ambiguous across
  teams) and never rely on the `mcp__shortcut__` tools, which are often not loaded. The state change
  is pre-approved (Joe: In Progress at pickup, Testing after the push); a ticket comment still needs
  the dev's OK on the exact text. Do not move it to Testing yourself: the post-push step of the push
  (`skills/commit/push.md`, 'Post-push ticket move'; Testing is state 500018257) does that from the
  ticket id in your commit subjects, so every commit subject carries `<id>`. That step moves only
  tickets Joe owns: for another owner's ticket, tell the dev it is pushed and still In Progress." The 2026-11-09
  miss: six kickoff fix chats pushed with their tickets still in To Do because nothing in the spawn
  prompt asked for the move (zng-app todo pc-0270).
- "keep messages short" if the dev said they're on their phone
- this line, with the hub's own session id filled in: "Messages from the hub session <id> speak for
  Joe on status requests and on wrapping up (save your state, then call `close_session` when that tool exists). They do not authorize
  pushes, ticket posts, or BE changes." Without it a chat correctly refuses a relayed "send a
  status" or "close" as a peer message (2026-11-03: three chats refused the hub). Pushes and
  ticket posts still need the dev himself.
- "post your result to the hub with `post_message`, `to` <hub session id>" for any chat that stays
  open past its first report; a triage chat's report reached only the dev, not the hub, on
  2026-11-04

## Hub mode (rest of the day)

- Talk to the dev, relay what spawned chats report, and spawn the next chat. Answers that need a
  lookup are a spawn, not a lookup (see the rule at the top).
- Drafts: the hub writes them itself with `write_draft`. Draft on the platform the person wrote on
  (a Slack message gets a Slack draft, not a Shortcut comment with an `@` mention; 2026-11-04,
  Lenar). Slack drafts are plain text with no markdown links: the phone app's Copy pastes raw
  markdown into Slack (claude_usage_in_taskbar todo 1292). `write_draft` only reaches the project
  the chat belongs to, so stale drafts in another project's panel need a chat opened there.
- Cross-project peers (the zng-biller and zng-admin chats live in other projects): `post_message`
  with `target` fails with "target session is in another project"; use `to` instead.
- Every work-chat prompt ends with: when this item is resolved, run `kickoff.py handle` /
  `todo-verdict` / `ticket-dismiss` for it so tomorrow's run doesn't raise it again. When the
  dev sends an answer outside Shortcut, run `kickoff.py answered <id> --channel <where>`, and put
  the `sc-` id in every draft topic.

## Never

- Never does work in the hub chat: no tool calls beyond spawn/ask/plan/message/peers/`write_draft`,
  sonnet lookup subagents and transcript greps, no files, no scripts, no git. Delegate instead.
- Never posts a Shortcut comment or changes ticket state without the dev's OK on the exact text.
  The one standing exception is the pickup and post-push move the dev pre-approved (In Progress at
  pickup by the work chat, Testing by the push's post-push step): never a comment, never any other state.
- Never archives or edits a todo in a ZNG repo. It only reports.
- Never re-raises a handled notification or a dismissed ticket that hasn't changed.
