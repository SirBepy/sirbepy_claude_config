---
name: finish-todos
description: Triggers on /finish-todos only. Finishes the todo backlog through Conductor worktree subs, then reviews and gates the push.
disable-model-invocation: true
argument-hint: "[--plan-only] [todo ids]"
---

# /finish-todos

> Every todo in the backlog gets done, or gets named as waiting on the dev. The run opens with a
> backlog cleanup, one read-only scout and ONE card, then worktree subs each close a few todos in
> file-disjoint lanes, master is tested after every merge, and an independent per-commit review
> closes the run.

**Trigger:** `/finish-todos` only. Never auto-invoke.

**Needs Subchats mode ON** for this chat (its system prompt says so). If `spawn_chat` is not in
that mode, stop and tell the dev; there is no in-chat fallback. Phases 1 and 2 spawn their one sub with
`spawn_chat`; the lanes of Phases 4-6 run as ONE `run_plan` (daemon-held, so a compaction or an ended
turn never drops the thread). Load `run_plan` with `ToolSearch` if it is deferred.

## Adopted, not restated

- `refs/todo-run-contract.md`: AUTO and DEV triage (lean AUTO), the recommendation gate, the
  `## Decided` and `## Open questions` shapes, Precedence, and the unattended cleanup semantics.
  `/autopilot`'s Hard Stop list and 3-strike runaway guard apply as written there.
- `skills/cleanup-todos/SKILL.md` (Phase 1 runs it) with the contract's unattended cleanup semantics.
- `refs/ai-todos-format.md` for the backlog, claims and `complete-todo.ps1`.
- `refs/delegation-doctrine.md`: orchestrator hygiene, report quality tells, fan-out reconciliation
  (a set difference of ids, never a count).

## State lives on disk

The run's state is `.for_bepy/finish-<YYYY-MM-DD>/` in the repo (gitignored scratch):
`triage.md`, `queue.md`, `review-findings.md` (and `plan-only.md` for `--plan-only`, same shape as `triage.md`). Shapes are in `skills/finish-todos/templates.md`.
A run is resumed by the dev re-invoking `/finish-todos` after a `/respawn` (the skill cannot be
model-invoked, so a respawned chat waits for him). Parse flags first: `--plan-only` never resumes,
it plans. Otherwise `queue.md` is first written in Phase 3, after the card, with a header line
`phase: queued`; the newest `.for_bepy/finish-*/` folder (a run can cross midnight) whose `queue.md`
has no Log line starting `RUN COMPLETE` (Phase 7 writes it, also after a red stop) is the run to
resume. Continue at the phase its header names, from its Log, and ignore any todo-id arguments (the
run's lanes are already fixed); never restart the opening. A `plan-only.md` alone is not a run:
with no such folder, start over at Phase 0. Set `phase:` to `run` when Phase 4 spawns the first
sub, `closing` when Phase 5 starts (re-asking is harmless: write-back removes an answered question
from its todo), `review` at Phase 6 and `report` at Phase 7. Re-read the main `.claims/` and the
live subs (`list_peers`) before spawning anything. When `phase` is `run` or later, call
`run_plan status` FIRST: the plan, not `queue.md`, says which steps are done, ready or running, and
`queue.md`'s Log is rewritten from it. The orchestrator holds nothing the files and the run plan do not.

## Phase 0 - Preflight

A worktree sub branches from HEAD, so it cannot see uncommitted or untracked files and cannot merge
back over a dirty one. Before any spawn:

1. `git status`. Commit every dirty or untracked file under `.claude/todos/` via `/commit`: those
   are the run's to commit. Any other dirty file is the dev's: never commit it, list it in
   `triage.md` under "Left dirty" and name it in the final report. A worktree sub never sees it, and
   cannot merge back over it, so Phase 2 excludes any lane whose owned paths contain one, and
   Phase 3's card asks about it.
2. Record `START_SHA` and `EXPECTED_BRANCH` in `triage.md`'s header (Phase 3 copies them into `queue.md`).
3. Run `/test` on master at `START_SHA` and write each failing check into `triage.md`'s "Known
   baseline failures". Phase 4 compares a merged lane's failures against that list by identity, so
   a suite that was already red never parks a lane it did not break.
4. `list_peers`: if another session is active, `post_message` the run's scope once.

## Phase 1 - Cleanup

Skipped under `--plan-only`. ONE writer sub (`writes: true`, `files: [".claude/todos/**"]`,
Sonnet, high), `report_back: true`, that follows `skills/cleanup-todos/SKILL.md` with the unattended
semantics of `refs/todo-run-contract.md`:

- Dead or duplicate `**Origin:** ai` (or absent-origin) todos are archived without asking, each with
  a Notes line giving the reason.
- `**Origin:** dev` drop or merge candidates are NOT acted on. The sub returns them, each with its
  reason, and they go to Phase 3's card.
- Its brief lists the todo ids claimed in the MAIN checkout's `.claims/` (a worktree sub cannot
  see them): leave those untouched.
- It commits via `/commit` and finishes with one line: ids archived with reasons, dev-origin
  candidates with reasons.

This runs BEFORE the scout because the scout is read-only and cleanup is what archives: the scout
must see the backlog as it will stand. Wait for its merge (confirm with `git log`) before Phase 2.

## Phase 2 - Scout

ONE read-only sub (`writes: false`, Sonnet, high), `report_back: true`, over the full text of every
open todo, with an explicit tool-call and wall-clock budget and the order to report partial work
rather than overrun (scouts have died silently mid-run with no result). It returns:

- **Totals:** all open, AUTO, blocked on the dev. Exclusions that wait on the dev (a Hard Stop, a UI or
  visual judgment call, a live-verify todo that needs him) count as blocked on the dev: listed with their
  reason, no question.
- **Per todo:** AUTO or DEV (`refs/todo-run-contract.md` triage, lean AUTO), the file set, the test files that
  read those files, and a one-paragraph spec pack. Also any settled-decision lines it found in the
  todo's Notes.
- **Lane groups** over the AUTO todos: ids, titles and the verified file set of each group
  (partitioning rule below). Blocked todos are in no group.
- **Per blocked todo:** its exact question, tagged `[UX]`/`[ARCH]`/`[SEC]`/`[DATA]`/`[TOOLING]`, with
  2-4 options and a recommendation where one exists. Collect every unchecked item in a todo's
  `## Open questions` block too. Apply the contract's recommendation gate: a question with a
  defensible default is a decision (record it for `## Decided`), not a question; only taste with no
  default, a hard stop (credentials, destructive, physical action) or a large hard-to-reverse blast
  radius is blocked on the dev.
- **Deferred:** every todo with a `<!-- loop-skip: dev deferred <date> -->` comment over a
  `## Deferred questions` block is treated as blocked on the dev, its deferred question as the exact
  question. It stays on the skip list unless the card answers it (not "skip this todo").

The scout's checks, which the orchestrator re-verifies:

- **Verified paths.** It existence-checks every path it returns (`Test-Path` / `ls`) and marks each
  `verified` or `unverified`, writing `NEW:<path>` for a file the fix creates. A path it cannot
  resolve is `unverified`, never replaced with a plausible-looking one. The orchestrator then
  re-checks the union of paths itself in ONE batch before any dispatch: that is the real gate.
- **Test coverage.** For every file a fix touches it greps `tests/` and any e2e directory for the
  file's basename AND the symbols the fix moves or renames. A hit joins that todo's owned set: a test
  that reads a source path by name is exactly as exposed as the source. A dedupe or share-a-helper
  todo also owns its DESTINATION module; if that belongs to another todo's lane, the two share a lane.
- **Trust-boundary pass.** After the file partition, sweep again: do two todos touch the same trust
  boundary (a network-reachable allowlist, an auth check, a permission gate, a path or id accepted
  from a client)? Then put them in the same lane with an explicit "apply the same guard as its
  sibling, named here" line in both briefs, or write the guard verbatim into both. Never "follow the
  pattern the other one established": that wording let one of two sibling RPC todos ship without its
  input guard (2026-08-12). For a todo that adds an entry to a remote-callable allowlist, the review
  diffs its input validation against the sibling entries.

The orchestrator appends the result to `triage.md`, or to `plan-only.md` under `--plan-only` (the scout is read-only; Phase 0 never ran, so `plan-only.md` has no baseline section) and applies the exclusions below. Ids the scout did not report (a partial result) get ONE
re-scout; any still missing are parked and listed in the report.

### Exclusions

Removed from the AUTO queue regardless of triage, each reported with its own reason, never a bare
count:

- **Todos targeting the global `~/.claude` tree, when this run is in a project repo** (global rules
  forbid global work from a project session). Not applicable when the repo IS `~/.claude`.
- **`live-verify` todos that truly need it.** Name the concrete blocker: real hardware, a real
  backend process or streamed turn, an OS-level capture, or the dev's own taste or installed build. A
  title match alone is not a reason; if the project can render the view without its real backend,
  queue it AUTO with a capture step, and check the spec directory first for an answer that already
  exists.
- **Anything a Hard Stop covers:** credentials, destructive or irreversible operations, physical
  action.
- **UI or visual judgment calls** with no approved mockup to match.
- **A lane that owns a "Left dirty" file** (Phase 0), unless Phase 3's card answers "commit it".
  Report the file and the lane's ids.
- **Anything already claimed in `.claims/`.** Re-read the claims directory at every wake-up and drop
  a newly claimed todo from lanes not yet started.
- **The skip list:** every todo matching `loop-skip`, plus the dev's named exclusions.

### Lanes

When todo ids were passed as arguments, only those todos enter the scout and the lanes; every other
todo is out of scope for this run. Partition by the transitive closure of file overlap: two todos
sharing any file share a lane and run in order; lanes share no file, so they run in parallel. A todo
whose file set the scout could not pin down gets its own lane, alone, and a todo with any
`unverified` path does not dispatch. Reconcile per `refs/delegation-doctrine.md`'s fan-out
reconciliation: the union of ids across lanes, excluded todos and blocked todos, diffed against the
open set. Cut each lane into subs of 3-5 todos, sized to fit about half a sub's context window.

**`--plan-only` stops here.** Under it Phase 0 is skipped (nothing is committed, tested or written
to `queue.md`) and the scout just reads the current tree. Print the totals (all open, AUTO, blocked on the dev), the lane groups with
ids, titles and file sets, and the blocked-on-the-dev list with each exact question. Spawn nothing else
(no cleanup writer, no card, no sub), and write nothing but `plan-only.md` in the run folder (never `triage.md` or `queue.md`, which a live run's subs read).

## Phase 3 - The one card

ONE `ask_user_question` call, with these parts:

1. **Header paragraph:** "N todos cannot run without you", listing them (id and title). Zero blocked
   todos: say so in one line.
2. **Group pick:** a multiSelect question whose FIRST option is "All groups (N todos)" with the
   recommended badge, then one option per lane group (its title, ids and todo count). Groups left
   unticked stay untouched in the backlog and are named in the final report.
3. **One question per blocked todo's open question,** each with 2-4 options, a recommendation, and
   two standing options: "you decide - autopilot it" and "skip this todo".
4. **One question for the dev-origin cleanup candidates** from Phase 1: per candidate "archive" or
   "merge into <id>" with the reason, or "keep" (recommended). Plus one per "Left dirty" file that
   a lane owns: "leave it, exclude the lane" (recommended) or "commit it via /commit" (only then does
   the lane run). No standing autopilot option: a dev-origin todo is never archived, and a dirty file
   never committed, without the dev's answer, so an unanswered item stays as it is. Omit when there is
   nothing to ask.

No answer after about 30 minutes means the dev left: all groups, autopilot for every question in
part 3, and part 4 left at "keep".

Write back per todo: answered or autopiloted becomes a dated bullet under `## Notes` and the
checkbox goes (a todo whose answer unblocks it is picked up by Phase 5's second pass, since it is
in no scouted group); skipped renames the
heading to `## Deferred questions` with the `loop-skip` comment; a todo resolved this round keeps
neither heading. Answering or autopiloting a todo's deferred question also deletes its `<!-- loop-skip: dev deferred
<date> -->` comment, so it no longer matches the skip list. Approved dev-origin archives or merges are done by the orchestrator per
`skills/cleanup-todos/SKILL.md` (a Notes line, the move to `done/`). The skip list is every todo matching `loop-skip`, plus the dev's named exclusions: it
never reaches a lane. Commit the write-back (Phase 0 step 1: worktree subs branch from HEAD), then
delete any stale `review-findings.md` from an earlier run that day, write `queue.md` (copying `START_SHA` and `EXPECTED_BRANCH` from `triage.md`) with `phase: queued` and every ticked lane's chain and EVERY sub's FULL brief up front. Phase 4 turns that file into the run plan, so the briefs
are written once, here, and registered verbatim.

## Phase 4 - Run

1. Set `phase: run`. The ORCHESTRATOR claims every todo id of the ticked lanes in ONE call
   (`claim-todo.ps1 -Id <ids>`, run in the main checkout) before anything starts: a sub cannot claim
   (its default repo root is its own worktree, where a claim is invisible to peers and dies with the
   worktree, and a claim a sub wrote could not be released by the orchestrator). A todo a peer
   already claimed is dropped from its lane, never stolen.
2. Create the whole queue as ONE `run_plan create` (`title`: the run, `goal`: the dev's invocation words
   quoted). Per sub in `queue.md`: a sub step `<lane>-<n>` whose `spawn` is its stored brief verbatim
   (`writes: true`, `files` = the lane's owned paths, `report_back: true`, Sonnet at high; brief shape
   in `templates.md`), `todo_ids`, and `after` = the check step of the lane's previous sub (none for
   a lane's first sub); plus an `owner: main` step `<lane>-<n>-check` that waits for it. One more
   `owner: main` step `closing` waits for every check step (Phase 5). The daemon
   starts a sub when the steps it waits for are done, so the lanes run in parallel and a follower
   starts only after its predecessor's check is closed. Every brief names `triage.md`, the archive
   command (todos arrive already claimed), `/commit` for every commit, and "never call ask_user_question: park a fork in
   the todo's `## Open questions`". `overlaps` in the reply means two lanes name the same files: fix
   the partition (one lane, or an `after` between them) before ending the turn. The plan holds at
   most 40 steps: past that, create the first lanes and `add` the rest at a check step.
3. After `create`, end the turn. Never poll, and never schedule a prompt to poll subs: the daemon
   wakes this chat when a check step turns `ready`, when a sub stalls or dies, and once when the run
   ends. Write `queue.md`'s Log from `run_plan status` at each wake-up.
4. On each ready check step, in this order:
   - Confirm the merge landed (`git log`, not the sub's word) and that its ids are archived.
   - Run the merged lane's own tests on master and compare failures against triage.md's baseline
     list. Red: leave the check step open, keep the worktree (`continue_from` needs it), and spawn one
     fix sub with `spawn_chat` and `continue_from` the old one (a plan step's `spawn` cannot carry
     `continue_from`); its report_back re-enters this routine from the top, before the lane's
     next follower. A second red parks the lane's remaining todos: release their
     claims, write the reason into each todo's Notes, `run_plan skip` the lane's remaining sub and
     check steps (with a `note`), then continue this routine from the worktree-removal step. Never
     revert or reset master.
   - Remove the merged worktree: `git merge-base --is-ancestor sub/<id> <EXPECTED_BRANCH>`, then
     `~/.claude/tools/safe-remove-worktree.ps1 -WorktreePath <path> -RepoRoot <repo root>`.
   - Release the sub's todo ids (`claim-todo.ps1 -Release -Id <id>`, same session, so the release is
     accepted), whether the todo was archived or parked.
   - Append one log line to `queue.md` (shas, archived ids, what is left for the dev).
   - Close the check step with `run_plan done`: that starts the lane's follower.
   - Update `write_plan` with the lane's result. The send-message stop guard exempts a turn that
     updated `write_plan`, so no per-wake bubble is needed (same cadence as `/autopilot`).
5. A lane sub that ends blocked or dies is judged here, never by the daemon: `run_plan skip` its
   remaining steps with a note, or `add` a fix lane. Re-read the main `.claims/` at each wake-up and
   drop a todo a peer claimed from lanes not yet started (`skip` its sub step).

## Phase 5 - Closing question round and second pass

When `closing` turns ready (every lane's check step is done), set `phase: closing` and apply Phase 2's recommendation gate and Phase 3's write-back over the
`## Open questions` blocks the subs wrote, as ONE more `ask_user_question` call (same standing
options, same 30-minute rule). The todos the Phase 3 card unblocked are in no scouted group, so they
join this pass too. If any todo is now AUTO, commit the write-back and any other dirty todo files
(Phase 0 step 1, since worktree subs branch from HEAD), then run the scout, the lane queue and
Phase 4 once more over only those todos (no cleanup, no card): claim their ids, `run_plan add` their
sub and check steps, append their lanes and Log lines to the same `queue.md`, and keep the ORIGINAL
`START_SHA` for the review. One run is open per chat, so a second pass is always an `add`, never a
second `create`. Then `add` an `owner: main` step `review` that waits for the last of those check
steps (for `closing` itself when there is no second pass) and close `closing` with `run_plan done`,
which keeps the run open until the review. After that second pass, leave anything still open for the next run.

## Phase 6 - Independent review

Starts when the `review` step turns ready. Set `phase: review` first.

A sub's own "reviewer: ran" is not enough: the 2026-11-07 run's separate pass found 26 real issues,
two of them false auto-approves in live guards.

1. Run `skills/review-unpushed/SKILL.md` over `START_SHA..HEAD` (its Steps 1-3) and write the
   findings to `review-findings.md` (shape in `templates.md`), numbered, grouped into lanes by area.
2. Fix lanes: `run_plan add` subs per lane exactly as in Phase 4 (briefs name the finding numbers and
   `review-findings.md`), same check-step routine, plus an `owner: main` step `final-test` that waits for the last fix check
   (for `review` itself when there are no findings). Then close `review` with `run_plan done`.
   Residuals a fix lane cannot finish become `**Origin:** ai` todos.
3. When `final-test` turns ready: `/test` on master. Red stops the run and goes in the report.
   Close the step with `run_plan done`; the run's end wakes this chat for Phase 7.

## Phase 7 - Report and push

Starts on the run's end wake-up. Set `phase: report` first.

Push only if the invocation asked for it, and then only through `/gate-chat`: `spawn_chat` with
`gate: true` and a prompt quoting the dev's push request word for word. Otherwise leave the commits
unpushed and say so.

Final report, one bubble: todos closed with count, **todos still blocked on the dev (a count, then each
id and its question)**, lanes and subs used, groups left unticked, what is parked and why, every
exclusion with its reason, every decision auto-made, review findings fixed and filed, the `/test`
result, and what only the dev can do. Append the line `RUN COMPLETE <date>` to `queue.md`'s Log, then the save step in `~/.claude/refs/save-step.md`.

## Notes

- The run plan outlives the chat: after a compaction or `/respawn`, `run_plan status` is the first
  call. If no run is open and `queue.md` has no `RUN COMPLETE` line, `create` a new plan from
  `queue.md`'s briefs for the lanes `status` did not finish.
- The orchestrator never edits files itself except `queue.md`, `triage.md`, `plan-only.md`, `review-findings.md`,
  Phase 3's todo write-back and the dev-origin archives the dev approved.
- Never commits directly; `/commit` owns that, in the orchestrator and in every sub.
- Backlog source of truth: `.claude/todos/` per `refs/ai-todos-format.md`, of the session's repo.
