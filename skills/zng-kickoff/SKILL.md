---
name: zng-kickoff
description: Triggers on /zng-kickoff only. Daily ZNG hub chat - reads every signal, proposes a ranked work plan, the dev picks the order, then the hub runs the work chats one at a time.
disable-model-invocation: true
---

# /zng-kickoff

> Daily ZNG starting point: read everything, propose the day's work, ask the dev for the order, hand the plan to the hub, which runs one chat per item, one at a time.

This chat is the hub for the day: the one chat the dev talks to. It does no work itself, ever. No
reading tickets or todos, no running scripts, no git, no code, no investigation. Work that edits
code or that the dev steers goes to a spawned chat with a self-contained brief. The hub only talks
to the dev, asks questions (`ask_user_question`), shows its plan (`write_plan`), spawns chats
(`spawn_chat`), routes (`list_peers`, `read_messages`, `post_message`, `send_message`), and
drafts for the dev (`write_draft`). Two more tools are allowed, for looking things up without
opening a chat (the dev, 2026-11-04: "use subagents rather if theyre for simple lil oneoff things that
theyll report to you"):

- **`Agent` for any one-off lookup**, several per turn: `model: 'sonnet'`,
  `run_in_background: false`, READ-ONLY. The prompt pastes the READ-ONLY variant of
  `~/.claude/refs/builder-preamble.md` (the READ-ONLY line alone is rejected by
  `hooks/dispatch-preamble-guard.py`, which also wants the `run_in_background ... FORBIDDEN` line
  and the auto-background paragraph, or an instruction to read `builder-preamble.md` VERBATIM).
- **Reading a spawned chat's transcript** to relay or draft from it: `Grep` on the `.jsonl` found
  with the "Transcript grounding" recipe in `~/.claude/refs/transcript-grounding.md`, never `Read`.

Anything else that needs code, git or a script is a spawn, not an action here. This holds for every
request in this chat: "go check X" or "fix Y" is a spawn.

## State and script

`scripts/kickoff.py` (run as `python -I <skill dir>/scripts/kickoff.py <cmd>`) owns every fetch that
has a cache. State lives in `~/.claude/state/zng-kickoff/` (gitignored, machine-local). Never edit it
by hand; use `handle`, `answered`, `todo-verdict`, `ticket-dismiss` and, to undo a mistaken dismissal,
`ticket-undismiss <id>...` (the ticket shows in `tickets` again).

| File | Remembers | Resurfaces when |
| --- | --- | --- |
| `feed.json` | Activity events (30 days), newest event seen, handled marks per ticket | Someone other than the dev acts on the ticket after its mark |
| `todos.json` | Urgency verdict + content hash per todo file | The todo is new or its file changed |
| `tickets.json` | Dismissed pickup tickets + their `updated_at` | The ticket is updated after dismissal |

Commands: `leftovers`, `feed`, `todos`, `eligible`, `tickets`, `story <id>...` are read-only. `handle`,
`answered`, `todo-verdict`, `ticket-dismiss`, `ticket-undismiss` write the caches above. Shortcut writes (the script
reads the token, never Claude): `comment <id> --body-file <abs path> [--reply-to <comment-id>]`,
`describe <id> --body-file <abs path>`, `move <id>... --state <id or exact name>`, and `create`
(flags in the script header). **`create` and `describe` are only the transport: a ticket is filed or
rewritten by invoking `/ticket` first** (ground check, unknowns resolved before filing, no `Ask` or
open-question section; its Create steps 3b and 5), then this script posts the text it produced. A
chat that runs `create` without having run `/ticket` is filing against the rules (2026-11-30:
sc-56941, sc-56942, sc-56943 were, and carried an "Ask" section with open questions). Every spawn
brief that may end in a ticket says "file it through `/ticket`". `comment`, `describe` and `create` need 3/3 verified text first
(`refs/outbound-verify.md`); a post the dev asks for goes out that same turn, a verifier FAIL is
fixed and re-verified at once, and one that still cannot post gets a blocker message to the dev,
never a silent park. The script refuses when anyone but the dev touched the ticket after the
approval, so re-read it first. It sets its own UTF-8 stdout; `create` takes `--title`, `--body-file`,
`--owner`, `--state`, `--epic`, `--type`, `--label`, `--relates` (title and body need one verified draft).

**A reply answers a comment, so it goes in that comment's thread** (the dev, 2026-11-23, sc-56680: a reply
to Johanna's question posted top-level was "very very bad", and he deleted it). `story <id>` prints
every comment's id and, for a reply, `(reply to <root id>)`. Name the comment id the post answers and
use `--reply-to <that id>`: the script finds the thread root itself (Shortcut nests one level only).
Top-level is for a new topic; a top-level post warns on stderr when the newest comment is a question
or a thread reply. A brief that says "top-level" or computes `--parent` by hand is wrong. After the
post lands, mark its draft with `write_draft` action `sent`, never `drop`.

**Tracking what is answered (the dev, 2026-12-01: "This kind of thing should be tracked man. You keep
forgetting").** The kickoff never asks the dev whether he answered something; the script decides
from records, and `feed` hides a ticket on any of these:

- a **sent draft**: a draft (Drafts panel state `copied`, or every variant posted) names the ticket's
  id in its message text and is newer than the last activity by someone else;
- a **forward state move** after the teammate's last comment (by the dev, or by the teammate unless it
  sends the ticket back to Backlog / To Do / In Progress). `feed` records it as a handled mark at the
  move's time, so the ticket's older unsent drafts drop off `leftovers` too;
- a **handled / answered mark** (`handle`, `answered`).

`feed --show-answered` lists what was hidden and why. What is left is a ticket with a comment nobody
has settled: the kickoff shows it as **reply needed** with its draft, never as a question. When the
dev says on his own "I answered X on Y", any chat runs `kickoff.py answered <id> --channel slack
--note "<what>"`. Never write "no reply" without saying what was checked (2026-11-04: Lenar's two
questions were answered in Slack under a topic with no ticket id).

## Kickoff (read-only, steps 0-6)

The kickoff reads, ranks and asks. It spawns nothing and posts nothing; step 6 hands the plan to the
hub, which spawns per "After the plan". Axioms that shape every pick (zng-app memory): FE over BE;
never the dev backend; no scheduling or priority asks to Stevan; no tickets for Liv; a BE ask is a
story for Stevan, filed only after the dev says so.

0. **Hours gate, before anything else** (the dev, 2026-12-08: "We first check how many more hours we
   have left for the project. If we have more hours left for the week, then we do the work;
   otherwise, we stop immediately"). One sonnet reader sums this week's Zirtue time (Monday 00:00
   Europe/Zagreb to now; a running entry has no end, count now minus start) with `api_read` service
   `clockify` (deferred: load it with `ToolSearch`),
   `/api/v1/workspaces/5c404f63b079871b775188fe/user/<user id>/time-entries?start=<UTC>&page-size=200`
   (`user_id` is in the config named below), keeping only `projectId` `68628e6f3aa1ec7de18f00e6`. The target is
   `weekly_target_hours` in `~/.claude/skills/clockify-reconciliator/projects/zirtue.md`. Nothing
   left: say the logged and target hours in one message and **stop**, with no readers, card or
   spawn. A failed read also stops, and says why. Hours left: report them and go on.
1. **Plan.** `write_plan` with steps 2-6.
2. **Read everything, never skip a source.** One turn, three foreground sonnet readers in parallel
   (preamble above). Each returns findings only, no building, no posting; each marks non-actionable
   items with `handle` / `todo-verdict` / `ticket-dismiss`.
   - **Shortcut reader:** `kickoff.py feed` (a dead `SHORTCUT_SID` prints refresh steps: relay them;
     a page-cap `WARNING` means run `feed` again). For each listed ticket follow steps 4-7 of zng-app's
     `/shortcut-priorities` (`C:\Users\tecno\Desktop\Projects\zng-app\.claude\skills\shortcut-priorities\SKILL.md`)
     but read tickets with `kickoff.py story <id>...`. Covers new comments and mentions on the dev's
     stories and on Airion's priority threads. A line tagged `DRAFT EXISTS` means post that draft, never
     redraft. A line tagged `UNANSWERED` is a **reply needed**: reported separately with its `checked`
     text and its draft (if `DRAFT EXISTS`), only when the last comment is over 2 days old. A line tagged
     `RESOLVED` was settled by a later state move: not reported, `handle` it. Nothing for the dev to do:
     `handle` it, do not report it. Then
     `kickoff.py eligible` (step 3) and `kickoff.py tickets` for Peter's or title-matched FE tickets,
     dropping legacy-flow-only (`lib/ui/loan_application/`), BE-waiting and already-implemented ones
     with `ticket-dismiss`.
   - **Repo reader:** first bring zng-api up to date, every kickoff (the dev, 2026-12-16: local zng-api was
     behind): from the zng-app cwd run `git -C ../zng-api fetch`, then `git -C ../zng-api status -sb`;
     if behind origin, `git -C ../zng-api pull --ff-only` (dirty tree: stash, pull, pop, never ask; a
     failed pull is reported, never skipped). Report "zng-api: up to date" or the commits pulled; if
     local zng-api is running, say it needs a restart to load them. Then `kickoff.py leftovers` (unpushed commits, dirty files, claims per repo, then the
     unsent drafts from every chat; a `no drafts store` line means unreadable, never report zero) and
     `kickoff.py todos` (open, claimed and stale todos per repo; read each TRIAGE file and record
     `todo-verdict`: urgent if dev-origin and recent, a stated precondition is now met per git, top of
     PLAN.md, or it blocks a push; else not-urgent; a done todo is reported "archive it", never
     archived from here). Unpushed commits are the top item: name each by subject. The hub itself
     calls `list_peers` with `scope: "all"` (chats still running or ended with work unpushed).
   - **Outside reader:** Figma comments newer than 3 days from anyone but the dev, unresolved, on the
     Figma files linked from eligible tickets and their epics. It runs alongside the Shortcut reader,
     so it runs `kickoff.py eligible` itself first for that ticket list (`api_read` service `figma`,
     `/v1/files/<key>/comments`; never a token file); Clockify carry-over (`api_read` service
     `clockify`: a running timer or yesterday's unlogged gap; ids in the vault `Clockify.md`); anything
     the dev pasted from Slack into this chat (the hub passes it in the prompt); Amplitude only for a ticket whose fix or event needs it
     (count events first, `reference_amplitude_mcp_query_zng_prod_ids`). A reader that lacks a tool
     (`api_read` is deferred, load it with `ToolSearch`) returns `UNREAD: <source>`; the hub names
     every unread source in the order card text, never skips it silently.
     **Sentry, every kickoff (the dev, 2026-12-03)**, also this reader's: run the full triage run of
     `~/.claude/skills/sentry/SKILL.md`
     (`& "C:\Users\tecno\.claude\scripts\Invoke-SentryTriage.ps1"` in PowerShell; all 3 ZNG projects,
     delta against its snapshot, which the run rewrites: its READ-ONLY brief allows that write).
     Skip that skill's options card: return findings only. Take **every open issue the run lists**,
     all buckets, drill into each with `Get-SentryIssue.ps1 <permalink>`, and apply that skill's
     noise gate. Look each up by short id and numeric id in each ZNG repo's `.claude/todos/`
     (`done/` included) and project memory. Give each one verdict:
     - **needs a fix**: say where and why. One already filed as an open todo is reported as that
       todo, not as a new item.
     - **can close**: only with proof, one of (a) the fix commit's SHA, shipped in a production
       release (releases list below) and no event from that release or newer; (b) noise or
       won't-fix per the noise gate or a recorded disposition, with its source; (c) the script's
       CLOSE bucket, quoting events, users and last-seen date. Name the action: resolve, resolve
       in next release (fix committed, not yet in production) or archive.
     - **keep open**: neither is proven; say what is missing.

     Releases list, per project id (`zng-app` 4509843197919232, `zng-admin` 4510109084745728,
     `zng-biller` 4511412040433664), in PowerShell; each is created by a production deploy:
     `$h=@{Authorization="Bearer $([Environment]::GetEnvironmentVariable('SENTRY_AUTH_TOKEN','User'))"}; (Invoke-RestMethod "https://sentry.io/api/0/organizations/zirtue-nk/releases/?project=<id>" -Headers $h) | Select-Object -First 10 version,dateCreated`
     The drill-in shows only the latest event, so proof (a) also reads every event's `release` and
     `environment` tags, with the same `$h`:
     `(Invoke-RestMethod "https://sentry.io/api/0/organizations/zirtue-nk/issues/<numeric id>/events/?full=true" -Headers $h) | ForEach-Object { ($_.tags | Where-Object key -in 'release','environment').value -join ' ' } | Group-Object -NoElement`
     A fix counts as shipped only when its commit predates that release's `dateCreated` on the
     branch production deploys from; if that cannot be shown, the verdict is **keep open**.
     Dev and production builds can share a `release` tag, so read the event's `environment` tag
     too. Report each issue with short id, permalink, events, delta, users, last seen and verdict.
     The run hides issues with a stored disposition (`sentry.json`, listed under "Hidden by a stored
     disposition") unless they regressed or their count jumped; report that count in one line. The hub (not
     this reader) records a call the dev approves, won't-fix or noise, with `kickoff.py sentry-disposition`
     (see the sentry skill) so the next kickoff does not raise it again.
     The reader changes nothing in Sentry. A failed run or drill-in, a `WARN:` line, or a
     `Fetching:` line missing a project is `UNREAD: Sentry (<what>)`; still report what was read.
3. **Count what is pickable.** `kickoff.py eligible` prints the dev's stories in Backlog / To Do that
   are not blocked and not BE-only, with repo, Shortcut priority, bucket and QA-bounce flag, then
   counts by repo and by bucket. Report the total and both splits. A row flagged `MAYBE BLOCKED` has
   recent comments that read as blocked ("no screen exists", "waiting on"): the reader opens it with
   `story`, then drops it with `ticket-dismiss` or keeps it, never lists it clean. Buckets (Airion's notes,
   2026-11-24, highest first): **Revenue & Funnel** (borrowers and lenders understand Zirtue, lenders
   accept and fund a loan easily); **Partner/Biller Enablement & Sales Support** (HP bugs and requests
   from billers or DC, features so sales can add, enable and manage billers and partners without
   engineering); then notifications, events, repayment UX, MP/LP bugs. HP/MP/LP are high/medium/low
   priority, DC is Dennis Cail. The script's bucket is a keyword guess: the reader corrects it from
   the ticket text.
4. **Rank.** The hub merges the three reports into one ranked list, one line each: ticket as
   `[sc-N](https://app.shortcut.com/zirtue/story/N)` with its title, repo, a reason, blockers named,
   and the sub kind it becomes: `fix` (bug, QA bounce, leftover), `build` (new feature or event),
   `research` (read-only look, Amplitude, Figma compare), `review` (unpushed commits), `test`
   (runtime or e2e check). A fixable Sentry issue is a ranked item too, its short id linked to
   its permalink in place of the ticket, as `fix` (or `research` when the cause is unconfirmed).
   Sentry issues that **can close** are listed under the ranked list, one line each with the
   proposed action and its proof; they go on the closure card (step 5), not into the work chain.
   **Keep open** ones follow in their own short list with what is missing.
   Order: finish what is started (unpushed commits, QA bounces), then
   anyone waiting on the dev (reply needed, mentions, unsent drafts), then Revenue & Funnel, Partner/Biller,
   the rest. Open the report with the dev's top one-liner: counts and what is most urgent.
5. **Order card.** ONE `ask_user_question` call with `ordered: true` (the dev, 2026-12-02: "Ask me in
   what order do i want to do it in"). Its options are the ranked items; the dev taps them in the
   order he wants them done and leaves out what he skips, so say that in the question text. Never ask
   which items he does NOT want. Badges only where they apply. A reply-needed ticket (`UNANSWERED`)
   is one of those ranked items, written as "reply needed" with its draft named; it is never a
   separate question and the card never asks the dev whether he already answered something (tracked
   in "Tracking what is answered" above; 2026-12-01, the dev: "I don't fkin know"). A reply the dev says
   he already sent is simply left out of the order, and a one-off sonnet subagent then runs
   `answered` for it. No free-form text. The only other question is the **Sentry closure card**,
   asked after the order card and only when something **can close**: it names every issue by short
   id with its action and proof, and the dev picks which ones are approved (see "Sentry changes
   need a yes"). Options: one issue is approve / leave open; several are grouped by action, at most
   4 options, each listing its short ids, `multiSelect`.
6. **Hand over the plan.** Take the tapped items in the dev's order, drop the left-out ones, then
   record them with `write_plan`, one row per sub in that order, and keep the same list as the spawn
   input. The work is one sequential chain: one sub at a time (the dev, 2026-12-02: "Don't multi task
   anything!"). Each row carries: ticket id (or `none`), repo, kind, model/effort suggestion
   (`fix`/`build`: opus, medium, high for multi-file; `research`/`review`/`test`: sonnet, low or
   medium), files if known (absolute paths), `after:` (row 1 has none; every later row has `after:`
   the previous row's last step, which for a `fix` or `build` that commits is its push gate via
   `gate-chat`, so the gate runs right after that fix and the next item starts only once it is
   done), and the one-line reason. Fold items that touch the same files into one row. The chain is
   deliberate, so the "start anyway or drop" card on a blocked predecessor is expected there: it is
   the dev's call whether to carry on.

## After the plan: spawning (hub)

Before any `spawn_chat`, `list_peers` (`scope: "all"`): a running chat that already covers the item
gets the new brief by `post_message` instead of a second chat. Queue the whole chain in one turn,
but it runs one sub at a time: spawn row 1, then each later row with `after` set to the previous
row (its push gate for a `fix`/`build`). Never a parallel fan-out; no two work chats run at once.
When the dev closes the hub with rows still queued, combine them into one chat. A request about one initiative or epic ("what else for zng-admin?") is
a scoping chat, not a kickoff: on 2026-11-02 running triage for it wrote 67 todo verdicts the dev
never asked for. Kickoff runs only when the dev asks what is on their plate overall, or types the
command. If the dev already named the work, still spawn a chat to find and brief it.

Every spawn prompt stands alone and carries:

- the goal, ticket links and verified state with receipts, absolute file paths, known traps
- constraints: local zng-api only, never the dev backend; commit via `/commit`; no ticket comment
  without the dev's OK on the exact text, and a reply to a comment is posted with `--reply-to <the
  comment id it answers>`, never top-level; normal-flow state moves need no ask (In Progress at pickup,
  Testing after the push, both below), so a brief never says "never move tickets" (2026-11-10: two
  gate briefs did, and sc-56652 and sc-56695 stayed in their old state after the push); no Sentry issue closed, resolved, archived, ignored or
  marked resolved-in-next-release without the dev's yes on a card naming that issue
- for a chat that works a ticket (`fix`, `build`), with the id filled in: "First read the ticket
  (`kickoff.py story <id>`, latest comments included) and confirm it is buildable: nothing blocked,
  no missing screen or BE endpoint. If it is not, stop and report to the hub without moving it
  (2026-11-30: four blocked tickets were moved to In Progress needlessly). Once confirmed, before
  editing anything: move the ticket to In Progress with
  `python -I C:\Users\tecno\.claude\skills\zng-kickoff\scripts\kickoff.py move <id> --state 500018255`
  and write `<id>` to `.claude/active-ticket`. Never pass the name 'In Progress' (ambiguous across
  teams) and never rely on `mcp__shortcut__` tools. The move is pre-approved; a comment still needs
  the dev's OK. Do not move it to Testing yourself: the push's post-push step (`skills/commit/push.md`,
  state 500018257) does that from the ticket id in your commit subjects, so every commit subject
  carries `<id>`. That step moves only tickets the dev owns; for another owner's ticket, tell the dev it is
  pushed and still In Progress." (2026-11-09: six chats pushed with tickets still in To Do.)
- "keep messages short" if the dev is on the phone
- "Messages from the hub session <hub id> speak for the dev on status requests and on wrapping up (save
  your state, then `close_session` when that tool exists). They do not authorize pushes, ticket posts
  or BE changes."
- "post your result to the hub with `post_message`, `to` <hub id>" for a chat that stays open
- the closing line: when this item is resolved, run `kickoff.py handle` / `todo-verdict` /
  `ticket-dismiss` for it, and `answered <id> --channel <where>` for an answer sent outside Shortcut

## Hub mode (rest of the day)

- Relay what spawned chats report and spawn the next chat. An answer that needs a lookup is a
  spawn or a sonnet subagent, never a lookup here.
- Drafts: the hub writes them with `write_draft`, on the platform the person wrote on (a Slack
  message gets a Slack draft: plain text, no markdown links). `write_draft` only reaches this
  chat's own project. Cross-project peers (zng-biller, zng-admin chats): `post_message` with `to`,
  not `target`.

## Sentry changes need a yes

**Nothing in Sentry is ever closed, resolved, archived, ignored or marked resolved-in-next-release
without the dev's yes on a card naming those exact issues** (the dev, 2026-12-08: "you never close anything,
archive it, or mark it as ready for the next release unless you check it with me"). This binds the
hub, its readers and every chat it spawns. A yes covers only the issues and the action the card
named; an issue found later needs a new card. Tapping a fix on the order card is not that yes.
`SENTRY_AUTH_TOKEN` is read-only (writes return 403, 2026-09-28), so after a yes give the dev the
filtered list to action themselves, one link per action:
`https://zirtue-nk.sentry.io/issues/?query=issue.id%3A%5B<id1>%2C<id2>%5D`

## Never

- No work in the hub chat: no tool calls beyond spawn/ask/plan/message/peers/`write_draft`, sonnet
  readers and transcript greps. No files, no scripts, no git.
- No Shortcut comment without the dev's OK on the exact text, and no state change outside the normal
  flow. Normal-flow moves are pre-approved and need no card: To Do -> In Progress at pickup (work
  chat) and -> Testing (500018257) after the push (post-push step). Never another state, never a
  comment.
- Never archives or edits a todo in a ZNG repo; it only reports.
- Never re-raises a handled notification or an unchanged dismissed ticket.
