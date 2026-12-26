---
name: slack-priorities
description: "Triggers on /slack-priorities only. Read-only Slack catch-up: ranked 'what you missed / what needs you' briefing over a lookback window."
disable-model-invocation: true
argument-hint: "[since] (a date like 2026-09-01, or Nd for N days back; default 30d)"
---

# /slack-priorities

> Slack catch-up briefing: what needs the dev, ranked. Report-only.

Reads every conversation the dev can see (member channels, DMs, group DMs, plus a mention sweep) over a window, reads full threads for anything actionable, and ranks the result. It never posts, marks read, or changes presence.

Why it exists: after time away the unread pile is mostly noise, and Slack has no "notifications" endpoint, so the catch-up is assembled from `conversations.history` plus a `search.messages` mention sweep. A month across many channels is a lot of raw text, so subagents condense per conversation and only the signal reaches the main context.

## Args

```
/slack-priorities [since]
```

- `since` (optional): how far back to read. A calendar date (`2026-09-01`) or a relative span (`30d`, `2w`). Default: `30d`. For a "since I left" catch-up, pass the last day the dev was active.

## Required tools & auth

- `Bash`: curl against `https://slack.com/api/<method>`, python for JSON grouping (no `jq` in this environment, use python).
- `Agent` (`general-purpose`, `model: 'sonnet'`): fan out the per-conversation reads so raw history never enters the main context. Inline only if the accessible-conversation count is trivially small (< ~5).

Auth, the read-only method allowlist, token extraction, timestamps, pagination, and rate-limit handling all live in `~/.claude/refs/slack-api.md`. Read it first and always try the cached credentials before asking the dev for anything.

## Portability

`~/.claude` is one git repo shared by a Windows box and a Mac, so nothing is hardcoded per machine. Verified on macOS 2026-09-22.

- `$PY`: `python3` on macOS, `python` on Windows. Probe once: `command -v python3 || command -v python`.
- Env file: `os.path.expanduser('~/.claude/.env')`.
- Scratch dir: `os.path.join(tempfile.gettempdir(), 'slack_priorities')`. Ephemeral, overwrite each run.

## Steps

### 0. Liveness + identity: one `auth.test` before committing to the run

```bash
$PY - <<'PY'
import os, json, urllib.request, urllib.error
raw = open(os.path.expanduser('~/.claude/.env'), 'rb').read().decode('utf-8-sig')
env = dict(l.split('=',1) for l in raw.splitlines() if '=' in l and not l.startswith('#'))
tok, cookie = env['SLACK_XOXC'].strip(), env['SLACK_D_COOKIE'].strip()
ds = env.get('SLACK_D_S_COOKIE','').strip()
ck = f'd={cookie}' + (f'; d-s={ds}' if ds else '')
req = urllib.request.Request('https://slack.com/api/auth.test',
    headers={'Authorization': f'Bearer {tok}', 'Cookie': ck}, method='POST')
try:
    r = json.loads(urllib.request.urlopen(req, timeout=15).read())
except urllib.error.HTTPError as e:
    print('HTTP', e.code, e.read().decode()[:300]); raise SystemExit(1)
if not r.get('ok'):
    print('auth.test failed:', r.get('error'))
    print('Token is dead. Refresh via DevTools copy-as-cURL (see refs/slack-api.md).'); raise SystemExit(1)
print('OK as', r['user'], '(', r['user_id'], ') on team', r.get('team'), r.get('team_id'))
PY
```

`not_authed` / `invalid_auth` means the session expired; ask the dev for a fresh copy-as-cURL per `refs/slack-api.md`, do not proceed. Record the returned `user_id`: every later step needs it to detect mentions/DMs addressed to the dev.

### 1. User directory

`users.list` (paginate on `response_metadata.next_cursor`), cache `id -> real_name/display_name` to a scratch file. Every message carries a `user` id, not a name; resolve once here so the fan-out subagents and the final report read as names.

### 2. Enumerate every conversation the dev can see

`users.conversations` with `types=public_channel,private_channel,mpim,im`, paginate. This returns exactly what the token's user is a member of, the sensible reading of "read everything": all member channels + all DMs + all group DMs. (Public channels the dev never joined are out of scope; `conversations.history` on them returns `not_in_channel`.) Record each conversation's `id`, name (channel name, or the DM partner resolved via step 1), and `is_im`/`is_mpim`.

### 3. Cutoff

Resolve `since` to an `oldest` epoch (`refs/slack-api.md` has the date helper; for `Nd`/`Nw` subtract from now). Pass it to every history read.

### 4. Fan out the reads (raw history stays out of main context)

Bucket the conversations and dispatch `general-purpose` subagents, `model: 'sonnet'`, single message multiple `Agent` calls, **cap concurrency at 5** (`CLAUDE.md`). Start every dispatch prompt with this line, word for word, so `hooks/dispatch-preamble-guard.py` passes (nothing is written, no screenshots):

> READ-ONLY DISPATCH. Leave all changes unstaged. Never run `git add`. `run_in_background` is FORBIDDEN.

Then paste the macOS variant of the preamble from `refs/builder-preamble.md`. Each dispatch:

- Reads `SLACK_XOXC` / `SLACK_D_COOKIE` from `~/.claude/.env` **itself**, never receives the token/cookie in the prompt.
- Gets: the list of conversation ids+names in its bucket, the `oldest` epoch, and the dev's `user_id`.
- For each conversation: `conversations.history` since `oldest` (paginate), and `conversations.replies` for any thread that has activity in-window OR that the dev posted in.
- Returns ONLY condensed signal, never raw dumps. Per conversation, a short structured list of:
  - direct asks / questions to the dev (message mentions `<@user_id>` or is a DM to them, and reads as a request or question),
  - decisions / announcements / policy or scope changes,
  - threads the dev was already in that got new replies,
  - high-engagement messages (many reactions/replies) even if the dev wasn't tagged,
  - a one-line "nothing actionable" if the conversation was pure noise.
  - Each item: conversation name, author (resolved name), timestamp, one-line gist, and the message permalink form `https://<team>.slack.com/archives/<channel_id>/p<ts-without-dot>`.

### 5. Mention sweep (belt-and-braces)

Independently of the fan-out, run `search.messages` with `query=<@user_id>` (and a couple of the dev's name variants) scoped to the window, to guarantee no direct mention was missed if a conversation was mis-bucketed. Merge into step 4's findings, dedupe by message `ts`.

### 6. Synthesize the prioritized briefing

Rank by what the dev must act on, not recency. Tiers:

1. **Needs a reply**: a direct DM, an `@mention`, or a question clearly addressed to the dev, still unanswered (no reply after it). Highest: someone is blocked or waiting.
2. **Decisions & changes that affect the dev's work**: a scope/priority call, a shipped/reverted change, an ownership handoff, an announcement touching their area. They need to know even if no reply is due.
3. **Good to know, not urgent**: context, FYIs, threads worth skimming, activity on things they care about.
4. **Skip**: pure noise (bot spam, standups they're not in, off-topic). Not listed.

For every item: conversation + author + one-line summary + permalink + why it's ranked where it is (unanswered since when / decision on what / etc). Lead with a two-line top-of-report count ("N things need a reply, M decisions, K FYIs") so the shape is visible before the detail.

## Merging with another source

A combined catch-up (for example with a ticket tracker's priorities) presents ONE briefing with the same tiers, tagging each item's source. A ticket and the Slack thread about it are the same concern: mention them together when they line up. No other source skill exists in this repo as of 2026-12-26 (`/shortcut-priorities` was referenced here but `skills/shortcut-priorities` does not exist), so merge by hand from whatever the dev provides.

## What this skill never does

- Never posts a message, adds a reaction, marks anything read, or changes presence: report only. It calls only the read-only allowlist in `refs/slack-api.md`. Reading is silent to everyone else; a mutating call would not be.
- Never treats a channel it could not read as "nothing happened": a `not_in_channel` / rate-limited / errored conversation is reported as unread, not as clear.
- Never writes the token or cookie anywhere but `~/.claude/.env` (not this file, a memory file, a scratch script, or a subagent prompt).
