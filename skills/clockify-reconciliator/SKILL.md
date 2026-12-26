---
name: clockify-reconciliator
description: Adds descriptions to description-less Clockify entries for a configured project, splitting large blocks into 1-3h chunks using git commits from configured repos.
disable-model-invocation: true
argument-hint: <project-name> [lookback]
---

# /clockify-reconciliator

> Fill empty Clockify descriptions from git commits.

## Inputs

- `<project-name>` (optional if cwd resolves to exactly one config, see Step 1): matches `~/.claude/skills/clockify-reconciliator/projects/<project-name>.md`.
- `[lookback]` (optional): overrides default window. Accepted values:
  - `today` - today only (dev timezone)
  - `yesterday` - yesterday only (dev timezone)
  - `past-N-weeks` or `past-N-days` - rolling window ending now
  - `YYYY-MM-DD..YYYY-MM-DD` - explicit date range
  - Default if omitted: current work week (Mon to today, dev timezone).
- `--precheck` (optional, only the scheduled 23:55 run passes it): ends the run at step 1a when a run already covered the run's date (step 1a). A manual run never carries it, so manual runs never skip.
- `--friday` (optional, only the scheduled Friday 15:30 run passes it): the no-card week run that ends in HubStaff's screenshot going to Cinnamon. When present, read `friday.md` in this folder and follow it; it overrides step 9's approval card and step 10a's skip behavior. A manual run never carries it.

## Prereqs

- Clockify access: with no `api_key_env` (or `api_key_env: CLOCKIFY_API_KEY`), the Conductor API broker (`clockify` bound in the project's `broker_services`), see step 1. A config naming another var (e.g. Fibo's `CLOCKIFY_API_KEY_PERSONAL`) needs that var set in the session environment, since the broker holds only `CLOCKIFY_API_KEY`.
- If project config has `hubstaff_org_id` set: `HUBSTAFF_REFRESH_TOKEN` must be present in `~/.claude/.env`. If missing, skip HubStaff comparison and warn. None of the HubStaff steps run unless step 10a's week-is-full gate passes, so these are prereqs for a full-week run only.
- For the screenshot preflight auto-login: `HUBSTAFF_EMAIL` and `HUBSTAFF_PASSWORD` in `~/.claude/.env`. If either is missing, fall back to manual login (wait for the dev in the Playwright window) instead of auto-filling.
- Project config file exists. If missing, print the template below and abort.

## Project config template

Path: `~/.claude/skills/clockify-reconciliator/projects/<name>.md`

```
clockify_workspace_id: <id>
clockify_project_id: <id>
clockify_project_name: <display>
user_id: <clockify user id>
api_key_env: CLOCKIFY_API_KEY   # optional, default CLOCKIFY_API_KEY - set to a different var name for accounts other than the default Cinnamon one
repos:
  - /abs/path/to/repo-1
  - /abs/path/to/repo-2
ticket_regex: (sc-\d+)   # optional, default (sc-\d+)|(#\d+)
weekly_target_hours: 30  # optional - drives the hero ring in step 9a. Omit and no target renders.
meeting_keywords: [standup, sync, planning, retro, grooming, "1:1", call]  # optional, this is the default list
hubstaff_org_id: <id>       # optional - enables HubStaff comparison step
hubstaff_user_id: <id>      # required if hubstaff_org_id is set - interpolated into the HubStaff URLs/filters
hubstaff_project_label: <label>  # optional - HubStaff project name for hs_addtime.cjs's --project-label
hubstaff_reason_label: <label>   # optional - HubStaff reason for hs_addtime.cjs's --reason-label, default "Forgot to start/stop timer"
```

## Steps

### 1. Load config

If `<project-name>` was omitted: grep the `repos:` lists in every config under
`~/.claude/skills/clockify-reconciliator/projects/*.md` for the current cwd (or a parent of it).
Exactly one match: use it silently, state which config was resolved and why in the run's first
output line. Zero or multiple matches: ask via AskUserQuestion.

Read the named file. Abort with clear error listing missing required fields.

**Resolve the Clockify transport here, before any API call:** the key is the env var named by `api_key_env` if the config sets it, else `CLOCKIFY_API_KEY`. Getting this wrong does not error loudly - the default key against another account's workspace returns 403 or an empty entry list, which looks exactly like "nothing to reconcile", so state which key you resolved in the run's first output line.

- **Key `CLOCKIFY_API_KEY` (every config without `api_key_env`): the broker, never the key itself.** Every Clockify call in this run goes through the `cc_conductor` tools: reads with `api_read` (`service: "clockify"`, `path: "/api/v1/workspaces/{ws}/user/{user}/time-entries?..."`), the step 10 writes with `api_write` (POST `/api/v1/workspaces/{ws}/time-entries`, PUT `/api/v1/workspaces/{ws}/time-entries/{id}`, both in the broker's seed policy). Where those tools are not loaded, `python <Conductor repo>/scripts/cc-api/cc_api.py clockify <path>` is the same call. Never read `~/.claude/.env` or put the key in a command: the scheduled 23:55 run had exactly that denied by the auto-mode classifier as `[Unauthorized Access]` on both a node and a PowerShell attempt (2026-11-12, Zirtue), so its plan went out with the day's entries unchecked. An `ok:false` naming `service_not_bound` carries the exact `broker_services` line: abort and give the dev that line, do not fall back to the file.
- **Any other key (`api_key_env` set to e.g. `CLOCKIFY_API_KEY_PERSONAL`):** the broker does not hold it. Use that env var from the session environment as the `X-Api-Key` header. If it is unset, abort and name it; never read it out of a token file.

### 1a. Already-ran check (only when the invocation contains `--precheck`)

The dev, 2026-10-30: "if I've already run Clockify for the day, don't bother running it again... even
if it's not full... I can still keep that chat open until all the other hours are finalized." The
rule is run history, on purpose: it does not try to prove the day is fully covered (a design that
did, scored 6/10 in /iterate-it, was rejected as heavier than the ask).

The scheduled run fires at 23:55, so the day it covers is the one ending at that
firing. Compute the run's date in `Europe/Zagreb`: today's local date, EXCEPT before 06:00 local,
where it is yesterday's date (a firing delayed past midnight is still that day's run, and the
manual run marked the previous date; checking the new date would miss that marker and repeat the
run). Then look for
`~/.claude/skills/clockify-reconciliator/.runs/<project-name>/<YYYY-MM-DD>` (a marker step 3 writes).

- Marker exists: print one line, `Skipped: already ran for <date> (marker says <its contents>)`,
  and end the run. No other step runs, no card is asked. A skipped run counts as finished, so a
  `/then-close` in the scheduled prompt closes the chat.
- No marker: continue at step 2 as normal.
- Anything unreadable (missing directory is the normal "no marker" case, not an error): run normally.
  A wrong run costs one extra card, a wrong skip costs unlogged hours, so doubt always means run.

`check-ran.py <project>` in this folder applies the same marker test for Conductor's schedule guard
(exit 0 and `already ran for <date>` skips the firing before a chat opens); this step stays as the
fallback for a firing the guard let through.

Without `--precheck`, skip this step.

### 2. HubStaff steps are deferred, not run here

Nothing HubStaff-related runs at the top of a run, the screenshot preflight included. Every HubStaff
step (preflight, comparison, weekly screenshot) sits behind step 10a's week-is-full gate and runs
after the Clockify writes.

The dev, 2026-09-25: "pls update the skill so that hubstaff only fires when we fill up all the hours of
the week". Reconstructing a week takes several runs, and HubStaff only has to mirror Clockify once
Clockify is final, so a preflight on every intermediate run is noise. The old ordering put the
preflight first precisely so an auth failure surfaced before the long part of the run; that tradeoff
is now deliberately given up in exchange for not firing at all on a partial week. Do not "helpfully"
restore an early preflight.

### 3. Resolve window

**The dev's timezone is `Europe/Zagreb`.** It is stated here, at skill level, not per project - the dev is in one place, so a copy in every `projects/*.md` would only be a second thing to keep in sync. Every "dev's timezone" and "local" below means that zone. Record the zone NAME and let the runtime resolve the offset: Croatia is UTC+1 in winter and UTC+2 in summer, so any hardcoded numeric offset is wrong half the year.

Clockify's API stores and returns entry times in UTC. Convert explicitly in BOTH directions - `Europe/Zagreb` local to UTC when writing an entry in step 9, UTC to `Europe/Zagreb` when reading one in step 4 - rather than deriving the offset from whatever entries already exist. That derivation (diff a known local time against its stored UTC timestamp) is a legitimate FALLBACK, and it worked on 2026-08-16, but it is unavailable on exactly the day it matters most: a day whose first entry is the one being written has nothing to diff against. The failure mode is silent - right duration, wrong hour, which looks normal in a weekly total.

**A converted timestamp is the easiest value to relabel.** `git log --pretty=format:%aI` already prints
the author's LOCAL wall-clock time with its offset applied (`2026-10-16T14:32:39+02:00` means 14:32:39
IS the Zagreb time); subtracting the offset gives `12:32:39` UTC, and carrying that bare `12:32:39`
forward as if it were still local writes an entry two hours before the commit it covers. That
happened on 2026-10-16/17 (Zirtue): one correct conversion for a cross-check, then the converted
number reused as "local" through a subagent dispatch, a dev question and the Clockify write, caught
only because the dev pushed back. Two rules close it:

- **Tag every carried timestamp.** Any timestamp in working notes that survives past the step it was
  read in is written `LOCAL=14:32:39` or `UTC=12:32:39`, never a bare clock value. The same tag goes
  on a time shown to the dev or pasted into a subagent prompt.
- **Re-derive, never reuse.** Before a subagent dispatch (step 7a), a question to the dev, or a
  Clockify write (step 10), recompute each timestamp from its original source: `%aI` for a commit, the
  raw `Z`-suffixed field for Clockify, Shortcut and HubStaff. A value carried in context from an
  earlier conversion is not a source.

If `[lookback]` given, parse it. Else: Monday 00:00 of current week to now, in dev's timezone.

For a single-day lookback (`today`, `yesterday`, or an explicit single `YYYY-MM-DD`), the window is always a full local calendar day, true midnight-to-midnight: `<day> 00:00:00` to `<day+1> 00:00:00`, dev's timezone. `today` = the current calendar date; `yesterday` = current calendar date minus 1 calendar day. Compute the calendar date first, then take that date's midnight-to-midnight span - never derive the boundary as "now minus 24h", and never use a rounded/approximate cutoff (e.g. `22:00`) in place of true midnight. This window feeds both the Clockify entry fetch (step 4) and the git-log bounds (step 6). See `~/.claude/projects/c--Users-tecno-Desktop-Projects-zng-app/memory/rest/feedback_verify_date_calculations.md` for the 2026-07-28 incident this rule fixes.

**Mark the run, once the window is resolved (every run, manual or scheduled, even one the dev later
cancels or leaves on an open card):** with the Write tool, create one file per local calendar date
the window covers, up to and including the run's date (step 1a's rule: today's local date, or
yesterday's before 06:00 local, so a 23:55 firing delayed past midnight never marks the new day and
causes the next night's run to skip), at
`~/.claude/skills/clockify-reconciliator/.runs/<project-name>/<YYYY-MM-DD>`. Contents: one line,
`started LOCAL <HH:MM>, window <window as resolved>`. A `yesterday` run marks only yesterday; the
Friday week run marks Mon to Fri. An existing marker is overwritten with the newer line. `.runs/` is
gitignored machine-local state. Step 1a and `check-ran.py` read these markers; nothing else does.

### 3a. Resolve mode

- **Reconciliation** (default): fill empty descriptions on existing entries, surface commit-backed
  gaps for approval (step 6a). No override needed - this is always safe to run.
- **Reconstruction**: the window has zero or sparse existing entries and the dev's ask implies
  building the period from scratch (e.g. "I haven't logged anything this week", "rebuild my week", a
  stated hour target to fill toward). This is the dev's primary way of running this skill as of
  2026-08-21 - no confirmation gate to enter Reconstruction mode itself. If the trigger includes a
  stated hour target, confirm its scope via AskUserQuestion before building anything toward it -
  before reading `modes.md`'s procedure, before any target-driven block or proposal table exists. The
  question waits for a card, though: run steps 4 to 6a first (fetch and classify the entries, read
  the commits), then render and push a DRAFT `clockify-week` card per step 9a from the existing
  entries plus the evidence-backed blocks only, with `--target-hours` omitted so the card makes no
  claim about the target. Ask the scope question with that card visible. Asked with only a prose
  estimate, the dev answered "i dont see the /preview ..." instead of picking an option and gave the
  real answer only after the draft card appeared (2026-10-15, revaire-mobile), one wasted
  round-trip. The question: does the target include
  already-existing entries in the window, or is it additional-only; and does the target's window match
  the reconciliation window exactly (does "this week" include today, or stop at yesterday). Skipping
  this is what produced the 2026-08-22 overshoot-then-redo (dev meant existing-inclusive plus a
  Saturday reserve; the run built additional-only Mon-Fri and had to be redone after presenting).
  The draft card does not weaken that rule: it shows only evidence-backed time, nothing is filled
  toward the target until scope is confirmed. `modes.md`'s Reconstruction section carries the
  standing hard rule this backs. Once scope is
  confirmed (or no target was stated), go straight to reading
  `skills/clockify-reconciliator/modes.md`'s "Reconstruction mode" section for the full procedure; the
  step 9 apply/some/cancel gate is still the approval checkpoint before anything is written.
- **Audit**: the dev explicitly asks to check/fix a period that already has entries (e.g. "check the
  whole month", "audit July"). Requires one AskUserQuestion confirming the override of the "never
  touch existing / never create in gaps" defaults, scoped to this session only, then read
  `skills/clockify-reconciliator/modes.md`'s "Audit mode" section for the checklist.

Audit is never inferred silently from window contents alone - the trigger is the dev's own phrasing,
confirmed once via AskUserQuestion before any of its extra checklist work begins. Reconstruction is
triggered the same way (dev's phrasing, sparse/empty window) but proceeds without asking. A plain
Reconciliation run never needs to read `modes.md`.

### 4. Fetch Clockify entries

Use the transport resolved in step 1 (broker for `CLOCKIFY_API_KEY`, the named env var otherwise), not `CLOCKIFY_API_KEY` by reflex. Paths below are relative to `/api/v1`. This fetch runs BEFORE step 9's card in an unattended run too: the broker call needs no approval, so a plan built with the window's entries unchecked is a failure to report, not a fallback.

Call `GET /workspaces/{ws}/user/{user}/time-entries?start=...&end=...&page-size=200` — do NOT pass `hydrated=true`, it bloats each entry with full user/project objects. Only fields needed: `id`, `description`, `timeInterval`, `projectId`, `billable`, `tagIds`. Bucket:

- In-project (matches `clockify_project_id`)
- Other-project - keep ALL of them, not just the description-less ones. Step 8's warning only needs
  the empty ones, but step 9a draws every one of them as dimmed context so a day never renders
  emptier than it actually was. This only reaches projects in the SAME workspace behind the SAME
  key: a project on another Clockify account (e.g. Fibo, `CLOCKIFY_API_KEY_PERSONAL`) is invisible
  to this run by construction, and the visual must not imply otherwise.

**This is the one authoritative project split - every later fetch in this run reuses it, never
re-derives its own filter.** A weekly-total sum, a HubStaff-mirroring list, or any ad-hoc
verification re-fetch built mid-run must bucket against `clockify_project_id` the same way before
summing/listing anything. Skipping this silently pulled in ~20 unrelated entries from another
project and inflated a reported total by ~1h45m before a dev-requested audit caught it
(2026-08-21/22).

Classify each in-project entry into the four states step 9a renders. `meeting` wins over the others:

- `meeting` - description case-insensitively contains any `meeting_keywords` entry (default list in
  the config template). Record WHICH keyword matched; step 9a surfaces it so a false positive is
  visible rather than silent. Meetings are ordinary hours on the project and count toward
  `weekly_target_hours` like any other (the dev, 2026-08-27: count all the hours of a project).
- `edit` - existing entry with an empty description that this run would fill.
- `new` - a block this run would create (step 6a's gaps, Reconstruction's rebuilt days).
- `old` - existing entry with a description, untouched.

**Integrity check:** confirm every returned `timeInterval.start` actually falls inside the requested
window. A first fetch after a date-window change can return an unrelated past window's entries (stale
response, HTTP 200). If any entry is outside the window, re-fetch once before trusting the result -
never build a plan, or report "nothing to reconcile", off a stale response.

- The time-entries LIST endpoint's `end` query param is exclusive: an entry whose
  `timeInterval.end` equals the query's `end` is silently dropped from the response, a normal 200
  with no error (not reproduced against other Clockify endpoints, so this is scoped to the list
  fetch only). Whenever a fetch is verifying a specific entry rather than reading a bounded window,
  pad `end` past the window actually needed (next midnight, or the following day) instead of the
  exact boundary time. If a verification fetch still appears to be missing a just-created or
  just-edited entry, fetch that id directly (`GET .../time-entries/{id}`) before concluding
  anything is wrong.

### 4a. Memory check

Glob the project's memory dir recursively (`**/feedback_clockify_*.md` and
`**/reference_clockify_*.md`) - no filename list hardcoded here, the set grows - and read every hit
before identifying targets. A subfolder counts: `/cleanup-memory` moves most memories into
`memory/rest/` (2026-10-28, zng-app: both Clockify feedback files sat there and a root-only glob
returned "No such file"). Cross-check the hit list against the Clockify section of
`memory/rest/INDEX.md` when that file exists.
**The recalled `MEMORY.md` index line is a pointer to these files, not a substitute for them -
reading the index line does not satisfy this step.** Print one line naming the files actually read,
in the run's output, right after step 1's resolved-var line: a silent skip and a silent success
otherwise look identical (2026-09-25: zero of seven files were opened, the run worked off the index
line alone, and the meal-gap rule in one of them - see step 7 - went unapplied with no symptom in
that run's own entries).

Apply what's found. At minimum, two rules live in `SKILL.md` itself so they're never missed even if
a file read fails: default every new/edited entry to `billable: false` (Cinnamon convention, not the
actual billing signal); never add net-new hours to a day that already has entries except the two
confirmed cases in "Rules" below.

**Overlap is scoped to `clockify_project_id`, not the whole day.** Two entries in the SAME project
must never overlap - check same-project same-day entries before creating anything and shrink/shift
the new block instead of double-counting. An entry in THIS project overlapping an entry bucketed as
other-project (step 4) is allowed outright and needs no confirmation or Audit override - the dev
bills separate projects for the same wall-clock hours by design ("overlap with other projects is
fine", 2026-08-20, restated 2026-08-31 for a Revaire/zng-app week). Never ask before proceeding on a
cross-project overlap alone.

**Meeting-time is a soft preference, not a constraint.** Prefer not to place a new/gap block (step
6a, step 7) over an entry this project already classifies `meeting` (step 4's keyword match), but
placing one there anyway is allowed when the commit evidence points there - never block or ask over
it. No external meeting/calendar source is configured today; this preference has nothing to act on
beyond entries already visible in this project's own fetch and stays a documented no-op until one
exists.

### 5. Identify targets

Target = in-project entry with empty or whitespace-only description.

**Day has some entries but real work is unlogged** (distinct from an empty-description target and
from a zero-commit day): if the dev recalls unlogged work on a day that already has entries, branch:
- A commit/tracker trail exists for the extra time: propose it like any other target, explicitly call
  out the day-total change in the plan (step 9) before applying - matches the net-new-hours exception
  in Rules.
- No trail exists (pure recollection, e.g. manual UI testing): say so plainly and ask the dev for a
  number rather than inventing one. Don't silently fall through to "nothing found" either.

### 6. Read commits

For each repo in config: `git -C <repo> log --all --author="<user_id or name>" --since=... --until=... --pretty=format:...`, using the window resolved in step 3. Capture sha, ISO timestamp, subject, body, branch (best-effort via `git branch --contains`).

**Timezone spot-check, once per run:** on the first commit read, print its `%aI` next to its `%ad`
(`--date=format:"%H:%M:%S"`, the machine's own local zone) and compare the clock parts. Matching
means `%aI` is the dev's local time as step 3 says. State it once at the top of the run's output
(`Commit times: %aI is LOCAL, matches %ad`). A mismatch (a different machine timezone, a commit
authored from another zone) goes to the dev before any block is laid out.

**`--all` is required, not optional.** Without it `git log` walks only the checked-out branch's ancestry, so a commit on any branch nobody currently has out is invisible - that produced a real dev-caught miss on 2026-08-22 in revaire-mobile, where a day with three commits across two unchecked-out branches reported as zero. `git worktree list` does NOT substitute: it shows only branches checked out right now, and branches with real work routinely sit unchecked-out between sessions. `--all` also walks remote-tracking refs, which is a bonus here (it catches work pushed from another machine) and costs nothing, since `--author` still scopes results to the dev and `git log` dedupes a commit reachable from several refs.

Then run one more pass per repo covering the first 4 hours after the window's END, same command and same `--all`, only the dates differing: `--since="<end>" --until="<end> + 4h"`. For a single-day lookback that is `<day+1> 00:00:00` to `<day+1> 04:00:00`; for a multi-day range it is the same 4 hours past the range's final midnight. Flag hits as "late-night spillover from <last day in window>" and split them across the boundary by each commit's real wall-clock minutes on its own calendar day. Never drop them, never fold the whole session onto one side.

**`git log` only ever sees commits - real work with nothing committed yet is invisible to it,
`--all` or not.** Alongside the log pass, run `git status --short -C <repo>` per configured repo.
Any modified/untracked files: note a candidate gap distinct from a commit-backed one - list the
files (or just a count for a noisy repo) and the oldest/newest mtime in the dirty set as a rough
time-bound hypothesis, the same way a zero-entry day's boundaries get inferred from commit
clustering (step 6a). Surface it in step 9 labeled "uncommitted, file mtimes" rather than a sha -
weaker evidence than a commit, and it should read that way to the dev. Never skip a repo just
because its `git log` pass came back empty - that emptiness is exactly what hides this class of gap.
A repo with a clean tree and no commits still produces nothing, so this isn't a prompt on every run
(2026-09-24, zng-admin: ~11 modified/new files with mtimes 15:26-16:54 never showed up in the first
proposed plan because nothing checked the working tree, only `git log`).

`git status` still misses two classes of real work: something staged in a separate worktree the
main checkout's status can't see, and work with zero file diff at all (ticket triage, comment
replies, screenshot verification). When a window's commits and dirty-tree findings together still
look thin against what the dev describes, sweep this session's own AI chat transcripts
(`~/.claude-personal/projects/<sanitized-cwd>/*.jsonl` for each configured repo's cwd) for session
start/end times overlapping the window, and read whatever todo/handoff files those sessions
reference - that is the only trail either of the other two sources leave (2026-09-30, zng-app: a
Reconstruction run's git-only first pass undercounted a full afternoon, 40min proposed vs ~6h real,
until a transcript sweep found worktree work and ticket-only activity neither git command could
see).

**Other active folders, every run: negative evidence only.** The sweep above reads only the
configured repos' transcript folders, so a stretch the dev remembers as "working the whole time"
looks like an empty gap with no hint that the time went to a personal project. Run
`node ~/.claude/skills/clockify-reconciliator/scripts/other_folders.cjs --range <from>..<to>` with one
`--repo <cwd>` per configured repo (the same paths as the config's `repos:`) over the step 3 window.
It lists every OTHER folder under `~/.claude-personal/projects/` with its activity windows per local
day, split at 25-minute gaps, read-only. Use the output only to rule time OUT: a stretch where only
those folders were active is not project time. It never adds a block and never counts toward any
total. A `NOTE` line means a folder shares a configured repo's name but not its path (a relocated
checkout): if it is the project, rerun with `--exclude-folder <name>` rather than reading its windows as
non-project time. (2026-10-20, Zirtue week of 2026-10-19: Tue 17:07-18:04 looked like a gap, the dev
said he had no break, and the folder scan showed two personal projects active 17:05-18:42 and
17:33-17:56 with no zng chat in between; proposals that spread hours over it would have written about
2h of personal-project time to Zirtue.) The scan is a script because the grouping is mechanical, for
the same reason Audit mode scripts its overlap checks.

**Configured repos' own chat windows, every run: positive evidence.** Run
`node ~/.claude/skills/clockify-reconciliator/scripts/other_folders.cjs --only-configured --range <from>..<to>`
with the same `--repo <cwd>` flags. It lists the configured repos' chat windows per local day (subagent
transcripts included, they are agent runtime) and prints `IDLE-ON-CARD HH:MM-HH:MM` for each stretch
longer than 2 minutes where a chat sat on an unanswered question card and no other chat or subagent
of that repo's folder was working; the windows already exclude those stretches. Idle-on-card time is not worked time (memory
`feedback_clockify_dev_no_break_recall_vs_other_project_chats`), so never count it toward a block.
Do not hand-roll a transcript scan or pass a fake `--repo` to the default mode for this. (2026-10-29,
Zirtue Thu: the hand-rolled version read every jsonl unfiltered and timed out, and the less-time
verifier then found about 29 minutes of 3-9 minute card waits the 10-minute gap split had missed.)

### 6a. Gap detection (mandatory in every mode, including plain Reconciliation)

Diff the commits just read (whole window, not just around existing targets) against the entries that
exist. Any day or multi-hour block with commits and no covering entry is a finding - add it to the
step 9 proposal table next to the empty-description targets. A window containing a fully unlogged
workday can never be reported as "nothing to reconcile" just because no empty-description targets
exist.

**Gap-fill sizing:** default to the full first-commit-to-last-commit window for that day, chunked into
1-3h blocks, not just the isolated minutes immediately around each commit cluster - the latter
undershoots real gaps between clusters. If the day has zero existing entries, don't ask the dev for
start/end times; infer them from commit-gap clustering the same way (first chunk starts ~2h before the
first commit cluster, last chunk ends shortly after the last commit) and present the plan for the
normal step 9 approval.

**Second evidence source once the dev confirms a gap is real work (not a break):** before writing
it from the dev's verbal description alone, check the Shortcut activity feed for that window
(`POST https://app.shortcut.com/backend/api/private/permission/activity`, cookie auth per the
`reference_shortcut_activity_feed_auth` memory - the same private-endpoint pattern
zng-app's `/shortcut-priorities` already uses) filtered to the dev's own `member_id`. Ticket updates/comments
inside the window upgrade the description from a generic paraphrase of the dev's statement to
something specific - name the actual tickets/epics touched ("Triage email-gate and impersonation
tickets, reply to LLC epic comments") rather than "testing and reviewing code". No hits there: fall
back to the dev's own description, same as today - this is strictly additive, it never blocks or
delays filling a gap the dev already confirmed. Worth the same check for a GitHub PR/issue search
(`gh api search/issues`) on a repo that actually uses a PR review flow - none of the repos configured
today do (commits land straight on `develop`), so this stays undone until one does.

### 7. Build proposals

For each target:

- Collect ALL dev commits for that calendar day across all configured repos (don't filter by the entry's time window).
- If duration > 3h, plan split into 1-3h chunks (prefer 1h or 2h). Respect original start + end total.
- **Meal-gap check** (this rule lives here in `SKILL.md`, enforced at the point blocks actually get
  laid out; no memory file carries it): cut an 11:30-12:00 lunch gap and an
  18:30-19:30 dinner gap out of any contiguous block that spans them, unless real activity (a
  commit, a stated meeting) places the dev at the keyboard through the gap.
- Distribute the day's commits across chunks by rough chronology: earliest commits → earliest chunks. Assume the dev worked on things in the order committed, even if the commit timestamp falls outside the chunk (e.g. commit at 18:00 can describe the 15:00-17:00 chunk if it represents that chunk's work in the dev's workflow).
- Round every chunk boundary (start and end, including the overall entry's original start/end) to the nearest 5-minute mark (:00/:05/:10/.../:55), seconds always :00. Round the shared boundary between adjacent chunks once and reuse that value as both the earlier chunk's end and the later chunk's start, so rounding never introduces a gap or overlap. Do this before presenting the plan in step 9, not after approval.
- Draft a description of the actual work delivered, phrased the way a person would summarize their
  day, not a commit log pasted together. Rephrase commit subjects into plain language; don't just
  join their raw text with commas. Max 80 chars, drop filler to fit.
- Never name the AI workflow steps used to build it (brainstorm, implement, code-check, commit, run
  tests, run Patrol) as if they were the deliverable. Those describe how the work got done, not what
  shipped - say what changed, not which commands ran. "Add the travel plans capture flow" is a
  description; "implement, code-check, commit" is not.
- If a matched commit subject hits `ticket_regex`, strip the matched ticket prefix from the description body (don't repeat it in the text) and append ` (53794)` using just the captured number, once, at the end only. Never leave the ticket number both leading the body and trailing in parens.
- **Never use the same description verbatim on two chunks.** If all commits land in one chunk leaving others empty, split the description on semicolons: assign the pre-semicolon part to the first chunk and the post-semicolon part(s) to the remaining chunk(s). If there are more chunks than semicolon-delimited parts, the last non-ticket part fills the extras.
- If a day has zero commits at all across all repos, ask the dev what was done before proposing.
- **A block starting between roughly 00:00 and 06:00 local moves by default** - unlike a
  late-evening block (e.g. `22:00-00:00`), which still renders untouched, no move, no question.
  Move the small-hours block into that day's daytime gap nearest the start of the day's real work,
  keeping its real duration and landing both boundaries on a 5-minute mark; shrink/shift around a
  same-project entry rather than overlapping it (step 4a's overlap rule still applies). The commit
  still counts on its own calendar day either way (step 6's late-night-spillover split is
  unchanged). Report the move in step 9's plan text (e.g. "00:36-00:57 activity moved to
  13:05-13:25") - the dev can still override it at the apply/some/cancel gate, no separate question
  needed to get there. Two data points backed this default, both to the SAME day's afternoon, not
  the next working day: (2026-09-25, done/1016): dev rejected a rendered `01:45-02:25` block in
  favor of `13:30-14:15`. (2026-10-07, Zirtue week of 2026-10-05): two sessions resumed Tue
  00:36-00:57; dev picked "Tue afternoon" over "drop" and "keep real time", written as `13:05-13:25`.

### 7a. Dual-bound sanity check (mandatory before presenting)

The dev, 2026-09-30: "from now on, when we do /clockify-reconciliator ask 2 more subagents to check if
it makes sense, one aiming for more time one aiming for less." Triggered by a real miss: a run
anchored a 2-hour block on a trivial version-bump commit ("Bump Flutter to 3.47.5") just because it
happened to be the day's first commit - the block's real backing was the arbitrary "~2h before first
commit" heuristic from step 6a, not the bump itself.

After step 7 builds the proposal table (every day/week in scope, not just the flagged ones), dispatch
two subagents in parallel, `model: 'sonnet'`, each given the same commit list (sha, timestamp,
subject) and the same proposed block table:

- **More-time-leaning**: argue for the longest defensible duration per block - real work has
  context-switching, verification, and testing overhead a bare commit timestamp doesn't show. Flag
  any block that looks implausibly short for what its commit(s) describe.
- **Less-time-leaning**: argue for the shortest defensible duration per block - flag any block that
  looks padded, especially one anchored by a small/mechanical commit (a version bump, a config
  tweak, a one-line fix) that got stretched to fill a gap that isn't really about that commit's work.

Both are READ-ONLY DISPATCH: analysis only, no edits, no git commands that change repo state. Paste
the canonical preamble from `refs/builder-preamble.md` into both dispatch prompts (with the
`READ-ONLY DISPATCH` opt-out) - `hooks/dispatch-preamble-guard.py` rejects a prompt missing its markers.

Reconcile the two reports before presenting:
- Where both flag the same block, fix it - don't present a block either agent calls out as clearly
  wrong.
- Where they disagree, split the difference, or re-attribute: a trivial commit that inflated a block
  should usually have its surrounding gap folded into the adjacent substantive block(s) instead of
  carrying the padding itself.
- If a real disagreement remains after reconciling, say so plainly in the step 9 plan rather than
  silently picking a side.

### 8. Warn on other-project entries

List description-less entries in OTHER projects in the same window. Dev handles those separately (could be a different config).

### 8a. Re-fetch if the window includes "now"

If the window's end is today, or any multi-day range ending today (the default Mon-to-now window
included), re-run step 6's git-log fetch (and the 4h spillover pass) immediately before presenting
step 9's approval question, not just once at the start of the run. If the re-fetch surfaces anything
not already shown to the dev, fold it into the plan before asking for approval.

If the re-fetch, or a `list_peers`/`post_message` check on a peer session committing under the same
git identity, shows work is still actively in flight, don't project the entry forward into guessed
time. Cap it at the last confirmed commit plus the day's usual pad, or the next clean boundary
(midnight) if that's closer. Name the excluded tail as a deferred note on that day's row in the step 9
plan, and echo it in step 13's report - never drop it silently, never guess it in.

2026-08-27 zng-app run: a step 6 fetch taken early in the run missed 5 commits (2 late Wednesday
night, 3 early Thursday morning) on a linked worktree branch that only existed by the time step 9's
approval question was actually answered. The dev caught the drift and asked for a peer-session check
that this step now runs by default.

### 9. Present plan

**With `--friday` there is no question:** show the plan, then apply every row (`friday.md`).

State a one-line per-repo commit count first, in the config's `repos:` order, sourced directly from
step 6's already-gathered list (no extra fetch): `Commits checked: zng-app 6, zng-admin 1,
zng-biller 3, zng-api 0`. A repo with zero commits still prints `0` - that's the proof it was swept,
never a reason to drop it from the line (2026-09-30: the dev asked "are you sure you checked zng
admin and zng biller?" after a sweep that had already checked both, because nothing surfaced it).

Show a table: date, start-end, duration, proposed split, proposed description(s). Precede it with
the step 9a hero-card-plus-timeline preview (its column headers carry the day-by-day totals, so
there is no separate day-summary table to print here). A post-midnight block moved per step 7's
default shows its moved time in this table directly - no separate placement question. Name every
proposed block that sits only inside an other-folder window from step 6's pass (a window where no
configured-repo commit or chat was active) in the plan text, with the folder and window, e.g. "Tue
17:05-18:10 overlaps only `claude-usage-in-taskbar` 17:05-18:42"; the dev decides whether to keep
it.

**Running week total, every run:** the plan headline spells out the week so far plus this run's
additions as one sum, one term per day from Monday to the last day in the window, each day's
existing in-project entries (step 9a's widened fetch) plus its proposed blocks: `Mon 7h 25m + Tue
4h 45m = 12h 10m`. The approval question repeats the resulting week total ("Apply all, week becomes
12h 10m"). The dev (2026-11-11, Zirtue Tue card): "id wish you also showed me the full amount that its
going to be... like monday times plus tuesday times equals??" A run that printed "Mon is already
logged (7h 25m)" and "4h 05m total" separately left the dev to add them. The sum is not target
language: no "of 20h" or "to go" figure joins it unless step 9a's full-week gate passes.

Use AskUserQuestion:

- Apply all
- Apply some (pick which by index)
- Cancel

### 9a. Visual output (proposal here, refreshed again in step 13)

**Rendered by a script, not hand-rolled markup, on purpose.** The dev (2026-09-28): "whenever I use
that skill, I'll always see the same website, just with different figures." Prose describing a
layout invites a fresh session to reinterpret it slightly differently every run; a fixed template
does not. `skills/clockify-reconciliator/scripts/render_week.cjs` is that template - it takes the
classified entries as JSON and always produces the same hero-card-plus-timeline shape, so build the
entries file from steps 4-8a's classification and invoke the script rather than composing HTML by
hand.

**Build, one JSON array per call:**

- `--entries <path.json>`: this project's blocks, one object per entry -
  `{date, start, end, desc, state, meetingKeyword?}`. `start`/`end` are local `HH:MM`
  (`end: "24:00"` for a block that runs to midnight); `state` is `old`/`edit`/`new`/`meeting`
  (step 4's classification); `desc` is what Clockify already holds for `old`, or what this run
  would write for `edit`/`new` - the field itself is what makes the hover card's "what this run
  would write" honest, no separate mechanism needed. `meetingKeyword` is the matched keyword from
  `meeting_keywords`, only set on `meeting` blocks - the hover card surfaces it so a false-positive
  match stays visible.
- `--other-entries <path.json>` (optional): other-project blocks in the same window, step 4's
  "keep ALL of them" bucket - `{date, start, end}` only, no `desc`/`state`. Rendered in their own
  dashed lane, never counted toward any total.
- `--project`, `--week-start`, `--week-end`: labels only.
- `--target-hours`: **omit entirely (or pass `0`) unless the full-week gate below has passed.**
  This is what keeps the ring honest - passing it renders a progress ring against that target;
  omitting it renders a neutral gray ring with no target language at all.
- `--out <path.html>`: where the rendered card is written. Read it back and push its contents with
  the `show_preview` MCP tool: `{ slug: "clockify-week", html, title }`. Re-pushing the same slug in
  step 13 replaces the card in place, so the step 9 proposal and the step 13 final state are ONE
  card, not two. **If `show_preview` is in the tool list at all (deferred or already loaded), it is
  the ONLY allowed transport - never the HTTP fallback, not even to save the tokens of inlining
  ~16KB of HTML.** The fallback (`POST http://127.0.0.1:27182/hooks/preview` with the same slug) is
  for sessions where the tool genuinely does not exist, full stop; connection refused there means
  skip silently, the tables in step 9's own text are the deliverable and no error is surfaced to the
  dev. 2026-10-07, Zirtue week of 2026-10-05: with `show_preview` already loaded, the run read
  `render_week.cjs`'s output file and POSTed it to the HTTP endpoint instead to dodge inlining the
  HTML. The endpoint answered 200 with an id, the run told the dev the card was up, and the dev never
  saw anything ("i dont see the preview man"). A 200 from the endpoint is not proof the dev saw
  anything - it proves nothing past "the local listener accepted bytes."

Build this every run - the only path that skips it is a failed push after both transports above
have been tried. Judging it optional for any other reason (a short window, a simple week, a sense
that the tables suffice) is a scope decision the dev makes, not the run (todo 961).

**In-chat visuals replace the preview when `send_message` accepts `visuals`.** The dev (2026-11-06): he
wants this skill to draw in the message, not in a preview card. Check the `send_message` tool schema:
if it lists a `visuals` parameter (Conductor builds from 2026-11-06 on), skip `render_week.cjs` and
`show_preview` entirely and send the week as ONE `send_message` (`kind: "report"` at step 13, `plan`
at step 9) carrying these `visuals`, in this order. If the schema has no `visuals`, use the script and
`show_preview` above exactly as written.

- `timeline`: `title` the project and week, one `rows` entry per day, `label` like `"Mon 3 Nov"`.
  Each block is `{start, end, label}` with `start`/`end` as 24-hour `"HH:MM"` text (`"24:00"` for a
  block that runs to midnight) and `label` the first words of the description, 40 chars at most
  (blank for a block that has none yet). Mark a block this run would write or change by starting its
  `label` with `+ ` (new) or `~ ` (edited); leave `old` and `meeting` blocks unmarked and say in
  `text` which is which. At most 10 rows and 12 blocks per row; a longer window goes in several
  messages. The row total on the right is the day's hours, so no separate day-summary is needed.
- `bar` (optional): hours per day against nothing else, `unit: "h"`, one `data` item per day.
  Only when the days differ enough to be worth ranking.
- `table`: the step 9 block table, `columns: ["Date", "Time", "Dur", "Description"]`, one row per
  proposed block, cells 80 chars at most (cut a long description and give the full text only on
  Apply). At most 40 rows; more goes in a second message.

`text` is the one-line conclusion ("Mon to Wed filled, 3 blocks still empty") and always carries
step 9's running week sum (`Mon 7h 25m + Tue 4h 45m = 12h 10m`), `verdict` the conclusion in a few
words. The card carries no hover text, state colours or progress ring: those lived
only in `render_week.cjs`. State the target-hours figure in `text` only when the full-week gate below
has passed, same rule as the ring. A malformed visual comes back as an `ok:false` naming the field:
read it and resend, never fall back to the preview for a shape error.

**Render denied by the auto-mode classifier.** If the `render_week.cjs` call itself is denied with a
`[Real-World Transactions]` reason, the run has hit a known false positive: the command is a local
read-and-render that touches no payment or external transaction (reproduced twice in one session,
2026-10-16/17, same reason, same command shape). The denial is a stop, not an error to work around:
do not retry the command, and do not reroute it through another tool, encoding, or a rewritten
input file. Report the week's numbers as plain text in chat instead (per-day totals, the hour total
against the target when the full-week gate passed, and the step 9 table), and name the symptom in the
message ("`render_week.cjs` was denied with `[Real-World Transactions]`, so no card this run") so the
dev recognizes it. This is the only denial-driven skip of the card besides a failed push; step 13's
visual line reports it.

**What the template renders, so a change to it is a deliberate edit to `render_week.cjs`, not a
per-run reinterpretation:**

- **Hero card, always on top**: a ring showing total counted hours against `weekly_target_hours`
  (or a neutral ring with no target language when the gate below fails or no target is configured),
  the project + week label, and a chip row breaking the total into `old`/`edit`/`new`/`meeting`
  hours - this doubles as the legend, so there is no separate legend to keep in sync.
- **Hour-by-hour timeline below it**: days as columns, time running downward - the dev rejected a
  horizontal one-bar-per-day shape on sight (2026-08-27), don't reintroduce it. A column is wide
  enough to carry each block's time range and description inline, which is what removes the need
  for a separate breakdown table to know what a block is. Column headers carry the day, date, and
  that day's counted total.
  - Grid crops to `floor(earliest start)`..`ceil(latest end)` across both `--entries` and
    `--other-entries` rather than drawing 24 rows nobody worked in, and the footer names the crop.
  - Colour AND pattern both differ per state (the `dataviz` skill's rule - colour alone is not a
    distinction): `new` bright teal, `edit` blue, `old` muted green, `meeting` diagonally striped
    purple. `new`/`edit` additionally get a bright left edge so they stay identifiable in a sliver
    too thin to show fill colour - this is the one place the `impeccable` design-review hook will
    flag a "side-tab" false positive; it's a deliberate, documented legibility requirement, not a
    stray AI default, don't remove it to satisfy the hook.
  - Blocks under ~26px show the time range only, not the description; under ~14px, neither -
    color and the hover card still carry the information.
  - Other-project blocks render in their own narrow dashed lane down the right edge of the column,
    never the main lane, so they can never collide with this project's blocks and read as
    background rather than content.
  - Hover card on every block: exact start-end, exact MINUTES (not only the rounded duration), and
    the description field as described above. Never let a rounded duration on the block itself hide
    the real minutes - the hover card's minute count is what makes that honest.

**Full-week gate, decides whether `--target-hours` gets passed at all:** only pass it when the
window resolved in step 3 starts Monday 00:00 of its week and runs through that week's elapsed end
(the default Monday-to-now window, a completed past Mon-Sun week, or an explicit range aligned the
same way). `today`, `yesterday`, an explicit single-day range, or a `past-N-days`/`past-N-weeks`
window that doesn't start on Monday all fail this gate - none of them saw the rest of the week, so a
target/remaining figure computed from them is a guess dressed as a fact (2026-09-03: a `today`-only
fetch reported "19h 40m to go this week" with Mon/Tue/Wed/Fri/Sat/Sun unchecked).

**Narrow-window default widening:** if the window resolved in step 3 is narrower than the current
Mon-00:00-to-now work week (`today`, `yesterday`, an explicit single day, or any range not starting
Monday) and the config sets `weekly_target_hours`, run one additional real fetch for the full Mon
00:00-to-now range before rendering - existing entries only, bucketed by `clockify_project_id` the
same as step 4, summed for real, never assumed on an unfetched day, confirmed not stale per step 4's
integrity check. Feed that widened set into `--entries` so the visual (and the gate above) cover the
whole week by default. The WRITE scope (step 10) still stays at exactly the window the dev named -
this fetch is presentation-only and is never grounds for writing outside it. This is the default now,
not an exception the dev has to ask for: reproduced four times (2026-09-24, 09-25, 09-30, 10-02) with
the dev rejecting every narrow single-window card and asking for the full week each time, so showing
the narrow card first and widening only on request wastes a proposal/preview/reject cycle every time.

Two honesty rules the visual must not break: never draw a project the run cannot actually see (a
different workspace or API key), and never let the ring or a rounded block duration hide the real
minutes - that is what the hover card's minute count is for.

### 10. Apply

Approved rows only.

- Description-only: `PUT /workspaces/{ws}/time-entries/{id}` with updated description, preserving start/end/project/billable/tags.
- Split: shorten the original to the first chunk's end, then `POST /workspaces/{ws}/time-entries` for each remaining chunk with same project, same tags, contiguous times.

### 10a. HubStaff gate - fires only on a fully filled week

Evaluate this after step 10's writes, off a LIVE re-fetch of the window rather than the proposal
table's arithmetic. Every condition must hold or all three HubStaff steps are skipped:

1. The config sets `hubstaff_org_id`.
2. `HUBSTAFF_REFRESH_TOKEN` is present in `~/.claude/.env`.
3. The config sets `weekly_target_hours`.
4. The window passes step 9a's full-week gate (starts Monday 00:00 of its week and runs through that
   week's elapsed end).
5. The window's counted in-project hours are at or above `weekly_target_hours`.

Conditions 3 to 5 are the point of this step. A `today`, `yesterday`, single-date or
`past-N-days` window fails 4 outright; a full week still short of target fails 5. Either way nothing
opens a browser, nothing spends the one-per-run access-token exchange, and no screenshot is written.

With `--friday`, a skip here is a failure that is push-notified, never a quiet report (`friday.md`).

Report a skip with the real numbers - "HubStaff skipped, week is at 28h 00m of the 30h target, 2h 05m
short" - never a bare "skipped". The number is the whole signal: it tells the dev whether a later run
will let HubStaff through, and a bare skip line reads like a failure instead of a gate.

If a config sets `hubstaff_org_id` but no `weekly_target_hours`, condition 5 has no denominator to
test: run the HubStaff steps rather than skipping silently. No project config is in that state today
(checked 2026-09-25), so this is a fallback, not a live path.

Once the gate passes, run hubstaff.md's "Step 2" preflight first, then step 11, then step 12.

### 11. HubStaff comparison (skip unless step 10a's gate passed)

Read `skills/clockify-reconciliator/hubstaff.md` and follow its "Step 2" preflight, then its "Step
11" section. If the dev then asks to update/sync HubStaff (not just compare), follow its "HubStaff
update mode" section instead of improvising scope or entry-creation mechanics. If the comparison
finds HubStaff completely empty for the window AND the evidence check in update mode's "Empty
HubStaff window" bullet passes (a control fetch for the same org and user returned activity in
another week), do not ask: add every Clockify entry right away, then verify and re-take the
screenshot. If the evidence check fails or cannot run, the empty result is unproven: ask as for any
other update.

### 12. HubStaff weekly screenshot (skip unless step 10a's gate passed, or the preflight marked auth as failed)

Read `skills/clockify-reconciliator/hubstaff.md` and follow its "Step 12" section.

### 13. Report

- Mode used (Reconciliation / Reconstruction / Audit)
- Entries written (count + per-day summary), then step 9's running week sum recomputed from the
  applied entries (`Mon 7h 25m + Tue 4h 45m = 12h 10m`), target figure only past the full-week gate
- Visual output (step 9a): hero-card-plus-timeline re-rendered via `render_week.cjs` with whatever
  was actually applied and re-pushed under the same slug, or "skipped - not a Conductor host" if
  neither the `show_preview` tool nor the hook endpoint was reachable, or "skipped - render denied
  `[Real-World Transactions]`" with the numbers given as chat text (step 9a)
- Gap-detection findings (step 6a): unlogged days/blocks surfaced, applied or still pending approval
- In-flight cap (step 8a): excluded tail named as deferred if live work was detected, omitted otherwise
- HubStaff comparison results (step 11), or the step 10a skip line carrying the actual hour numbers
  ("HubStaff skipped, week is at 28h 00m of the 30h target"). Other skip reasons stay as they were:
  `hubstaff_org_id` not configured, or `HUBSTAFF_REFRESH_TOKEN` missing.
- HubStaff weekly screenshot path(s) (step 12), or skipped reason (step 10a gate not met / auth failed
  preflight / org not configured)
- "Needs manual" targets with time + reason
- Other-project warning list

## Rules

- Never touch an entry that already has a non-empty description, outside Audit mode's explicit,
  session-scoped override.
- Never invent hours not backed by a real commit/PR or an explicitly named real activity - this is the
  actual ban, not "never look at unlogged days" (step 6a surfaces commit-backed gaps for approval in
  every mode; Reconstruction and Audit extend what counts as backing, per their own sections).
- Every new/edited entry defaults `billable: false` (step 4a) and must not overlap another same-day
  entry in the SAME `clockify_project_id` - shift/shrink the new block instead of double-counting.
  Overlapping an entry in a different project is allowed, always, no override needed (step 4a).
- Never add net-new hours to a day that already has entries, except: (a) a concrete commit trail backs
  the extra time and the day-total change is called out explicitly before applying, or (b) filling
  toward a weekly target the dev explicitly stated, sized from real evidence, on a day with ZERO
  existing entries only. A stated weekly target is a ceiling to fill toward, never a license to invent
  hours beyond real evidence.
- `weekly_target_hours` in the config does NOT widen that exception. It exists so step 9a can draw the
  hero ring; it is a standing display number, not a standing instruction to fill toward it. Case (b)
  above still requires the dev to ask for the fill in this run. A run that quietly manufactured hours
  because a config file said 30 would be exactly the invented-hours failure the rule above bans.
- Max 80 chars per description.
- Descriptions read like a person summarizing their day, not a concatenated commit log. Never
  include AI-workflow verbs (brainstorm, implement, code-check, commit, test, run Patrol) as content -
  those are how it got done, not what got done.
- Ticket suffix only if a matched commit carries one. One ticket per description, most relevant. Number appears once, in parens, at the end - never repeated as a leading prefix too.
- No em dashes. Commas or hyphens.
- Every entry's start and end time, written or created, lands on a 5-minute mark with :00 seconds. Never a raw commit-derived minute (18:56, 22:12, etc).
