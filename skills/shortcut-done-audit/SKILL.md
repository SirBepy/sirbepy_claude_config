---
name: shortcut-done-audit
description: Scans the dev's Shortcut tickets in Backlog/To Do/In Progress for ones with matching commits, then checks each for whether it's actually done, partially done, superseded, or misattributed. Always reports first; state changes only after confirmation per ticket.
disable-model-invocation: true
argument-hint: "[states]"
---

# /shortcut-done-audit

> Find tickets assigned to the dev that say "not done" on the board but might already be done in the code - or the opposite, look done but aren't.

## Why this skill exists

- The dev ships code straight to `develop` in zng-app/zng-admin without always dragging the Shortcut card forward. Board state lags reality.
- The reverse also happens: a ticket has commits with the right ID prefix but they're unrelated work, or the real fix is stranded on an unmerged branch.
- Sibling tickets (e.g. two FE tickets on the same feature) can supersede each other's scope mid-flight — the older ticket's own acceptance criteria stop matching the app even though work "happened."
- This needs three independent lenses per ticket (returned? commented? scope match?) which is naturally a per-ticket subagent fan-out, not a single mechanical pass.

## Args

```
/shortcut-done-audit [states]
```

- `states` (optional) — comma-separated Shortcut state names to scan. Default: `Backlog,To Do,In Progress`.
- **ID mode:** if the arg is purely numeric, or a space/comma-separated list of numerics (e.g. `/shortcut-done-audit 54987` or `54987,54990`), treat it as explicit ticket ID(s) instead of state names. Jump straight to step 2b, skip the state-scan search (step 2) and the dispatch-volume gate (step 4).
- If the dev passes an unknown state name, ask via AskUserQuestion listing the actual state names from `ENG - Core Workflow` (workflow id `500018252`) rather than guessing.
- **Free-text mode:** an arg that is neither a known state name nor purely numeric is free text, never silently treat it as "no arg" and fall back to the default `Backlog,To Do,In Progress` scan.
  - If the argument, or the same message (before or after the invocation, also when the argument is empty), mentions a version, release or deploy (regex `v?\d+\.\d+\.\d+\+\d+`, or words like "release", "version", "deploy", "shipped", "deployment"), never default silently. Ask via AskUserQuestion whether to scan `Ready for deploy` (closing those out for a release is `/zirtue-release-backfill`'s job), the default states, or both.
  - Otherwise ask via AskUserQuestion which states to scan, listing the `ENG - Core Workflow` state names.

## Required tools

- `Bash` - git log/show/branch in the four repos; Shortcut REST calls through the broker.
- `Agent` (`general-purpose`, model `sonnet`) - one per candidate ticket with commits. Run in parallel (single message, multiple Agent calls), not via the Workflow tool unless the dev explicitly asks for multi-agent orchestration.

**Shortcut API access:** the broker (`api_read` / `api_write`, service `shortcut`, or `cc_api`), per `~/.claude/refs/shortcut-api.md` "Calling the API". Never read a token file. Subagents that make these calls need the same route; if `api_read` cannot be loaded in a subagent, the orchestrator fetches the data and passes it in.

## Fixed identity & constants

Dev UUID, mention name, git author, and workflow-state IDs: see `~/.claude/refs/shortcut-api.md`.

- Repos (sibling paths): `C:/Users/tecno/Desktop/Projects/zng-app`, `zng-admin`, `zng-api`, `zng-biller`. Fetch (never pull/checkout) before reading. zng-api is read-only for scope in this skill (the dev rarely authors there, but still check, a ticket could span BE too).

## Flow

### 1. Refresh repos

```bash
git -C C:/Users/tecno/Desktop/Projects/zng-app fetch --quiet
git -C C:/Users/tecno/Desktop/Projects/zng-admin fetch --quiet
git -C C:/Users/tecno/Desktop/Projects/zng-api fetch --quiet
git -C C:/Users/tecno/Desktop/Projects/zng-biller fetch --quiet
```

Stop and tell the dev if any fetch fails - don't reason against stale state.

### 2. Pull every ticket the dev owns, paginate, filter to target states

Use the `Searching stories` recipe in `~/.claude/refs/shortcut-api.md`: `query=owner:josipmui`, `page_size=25`, `-o C:/tmp/sc_page_1.json`. Follow `.next` per the ref until exhausted, don't trust `page_size` alone to mean "one page." Filter the combined result client-side to the target `workflow_state_id`s (the ref covers why: the search API rejects `workflow_state_ids` as a query/body key).

### 2b. ID mode (bare ticket ID arg)

Skip step 2's search/pagination/state-filter entirely. For each ID, fetch directly:

```bash
cc_api shortcut /api/v3/stories/<id>
```

Continue straight to step 3, scoped to just these ticket(s). Skip the dispatch-volume gate (step 4)
outright: the ticket count is already bounded by what the dev typed.

### 3. Match candidates to commits (primary + secondary signal)

For each candidate ticket ID, across all four repos (ID mode: narrow to the repo(s) the title/description
plausibly points at if obvious, otherwise search all four and let empty results fall out):

```bash
git -C <repo> log --all --oneline -E --grep="^${id}:"
```

If no prefix match, also try a broad `--grep "$id"` per repo to catch bundled references (e.g. `52627: foo (52630)`), but treat broad matches with more suspicion — confirm in the investigation step that the match is actually about this ticket, not a coincidental 5-digit number.

**Secondary signal (don't rely on commit-message prefix alone, it misses squashed merges, differently-formatted subjects, and branch/PR-only work):** while fetching each candidate's story JSON anyway (needed for step 5), check its `branches` and `pull_requests` fields too. A non-empty `branches`/`pull_requests` with zero commit-grep hits is a **soft match**: still worth investigating, note in the dispatch prompt that detection came from branch/PR metadata, not a commit message, so the subagent should treat "does the code match scope" as more open-ended (can't `git show` a specific commit, needs to `git log` the branch or diff it against `develop` instead).

Tickets with **zero** signal from both commit-grep and branches/PRs: skip, no investigation needed, they're genuinely not started.

### 3b. Check the backlog for prior art

For each candidate ticket from step 3, grep the target repo's `.claude/todos/*.md` and
`.claude/todos/done/*.md` (keep `done/` in the sweep: an archived-done hit is the strongest signal
that a "new" finding is stale) for the ticket id. Report any hits alongside the candidate list: this
is a cheap check against paying full dispatch cost to re-derive a finding that's already filed
(measured: 580k subagent tokens across 5 tickets, 3 of 4 actionable findings already had a todo).

A hit is not a reason to skip the ticket: feed it into that ticket's dispatch prompt per
`investigation-prompt.md` so the subagent confirms, extends, or contradicts it rather than assuming
the ticket is handled.

### 4. Dispatch-volume gate

Count how many tickets have signal from step 3 and need investigation. This is the actual cost driver, cap it here, not after the fact:

- **≤ 8 tickets:** dispatch one subagent per ticket (1:1), as below.
- **> 8 tickets:** stop and ask the dev via AskUserQuestion before firing anything: options along the lines of "investigate all (batched ~3 tickets/subagent to bound total agent count)", "investigate only the N most-recently-moved / highest-priority", or "cancel this run." Never silently fire 15+ parallel sonnet agents.

### 5. Dispatch investigation subagent(s)

Read `skills/shortcut-done-audit/investigation-prompt.md` now — it has the exact dispatch-prompt shape, the five core questions, and the edge cases learned from the first run. Fan out per that file's instructions: single message, multiple `Agent` calls, `model: 'sonnet'`, `subagent_type: 'general-purpose'`.

### 6. Synthesize the report

Group by verdict, most actionable first (`DONE` → `SUPERSEDED` → `PARTIALLY DONE` → `MISMATCH` → `UNCLEAR`). For each ticket: one-paragraph summary, the concrete blocking detail if any (unanswered comment, missing per-button payload, unmerged branch, etc.), and a suggested next Shortcut state, but do not apply anything yet. ID mode with a single ticket: skip the group-by-verdict synthesis, report one verdict directly.

For each finding, also state whether step 3b already had a todo for it. Separate the report into
findings that extend/confirm an existing todo (name its id) versus genuinely new ones, presenting
a known finding as new overstates the run.

Report-only, no mutations, no comments — matches the pattern in `zirtue-release-backfill`.

For each ticket, also note whether a one-off e2e script for it still sits on disk in zng-app:

```bash
ls C:/Users/tecno/Desktop/Projects/zng-app/e2e/*${id}*.js 2>/dev/null
```

Those scripts are gitignored, so `git ls-files` and `git grep` never see them: a plain `ls` is the only way to find one. Report the hit alongside the verdict; step 7 decides what happens to it.

### 7. Apply actions (only after the dev confirms, per ticket)

Once the dev responds with what he wants done (may be informal, e.g. "move X and Y to Testing, close Z as won't-do with comment '...'"), apply directly - no need for a formal multi-gate AskUserQuestion flow like the release-backfill skill, since findings are already ticket-scoped and the dev is confirming inline. Do ask a quick AskUserQuestion only when the target state is genuinely ambiguous (e.g. "close it" could mean `Complete` or `Won't do` - those have different semantic meaning and the dev should pick, don't default silently).

State-only change (no custom_fields touched - never include `custom_fields` in the PUT body unless the dev wants a field updated too, since including that key REPLACES the entire array):

```bash
cc_api shortcut /api/v3/stories/<id> -X PUT -d '{"workflow_state_id":<target_id>}'
```

Comment:

```bash
cc_api shortcut /api/v3/stories/<id>/comments -X POST -d '{"text":"<comment text>"}'
```

Only post a comment when the dev gives the exact text or explicitly says to post one - never draft-and-post in the same step (per [[feedback_dont_post_drafts]]).

### 7b. Delete the ticket's one-off e2e script, once the ticket can no longer come back

Applies only to a ticket the dev has just confirmed into `Complete` or `Won't do` in step 7, and only to a script step 6 reported on disk. A ticket moved to `Testing`, or left where it was, keeps its script: the whole point of keeping these around is that a live ticket can bounce back.

Before the delete prompt, grep the target repo's `.claude/todos/` (excluding `done/`) for the
script's basename. List any hits in the same per-ticket ask, so the dev sees "deleting this also orphans
todos 37, 151" before answering rather than after. Distinguish a hit where the filename sits in the
todo's acceptance criteria (deletion makes it unverifiable as written, flag this louder) from a
passing mention elsewhere in the todo.

Ask per ticket before deleting, the same bar as any other mutation here, then delete with the `/delete` skill's platform rule (`Remove-Item` on Windows).

Two things to say in that ask, because they decide whether the deletion is reversible:

- A script tracked in git before `3e47963` is recoverable forever with `git show 3e47963~1:e2e/<file>`. Check with `git log --oneline -1 -- e2e/<file>`: output means recoverable.
- A script created after the ignore patterns landed has **no git history at all** and is gone for good. Say so explicitly in the ask rather than letting the dev find out after.

On confirm, delete the script, then append a dated note to each orphaned todo found above, naming
the deleted file and the exact recovery command (`git show <commit>~1:<path>`, or "unrecoverable, no
git history" if the script predates `3e47963`). Append these notes yourself (the orchestrator), never
via a dispatched Agent: `hooks/agent-todo-write-guard.py` blocks any dispatched agent from writing
under `.claude/todos/`.

This rule reaches only scripts whose filename carries the ticket id. Ones named for a subject rather than a ticket (`verify-amp-a.js`, `check-v2-gate.js`) have no owning ticket to close and are swept by hand instead; 14 such files were deleted on 2026-09-24.

## Bulk triage over many stories (not the 1:1 flow above)

A board-wide "search, build a dossier per story, run an N-judge panel, tally the votes" pass (the
kind of run that produced todo 1096) is a different shape from this skill's per-ticket 1:1
investigation flow above. For that, use `skills/ticket/scripts/shortcut_triage.py`'s `search` /
`dossier` / `render` / `batch` / `consensus` subcommands instead of hand-rolling the fetch, dossier
renderer, and vote tally again.

## What this skill never does

- Never mutates a ticket (state or comment) without the dev's explicit per-ticket go-ahead.
- Never posts a comment the dev didn't give exact text for or explicitly ask to post.
- Never includes `custom_fields` in a PUT unless intentionally updating a field (would wipe the rest of the array).
- Never treats a commit-message ID prefix as proof of scope match without reading the actual diff.
- Never edits code or commits in any repo. Investigation is read-only; step 7b's deletion of a closed ticket's gitignored one-off script is the single exception, and it still needs the dev's per-ticket go-ahead.
