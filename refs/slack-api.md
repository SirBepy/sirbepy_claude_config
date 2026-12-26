# Slack API - shared core

Canonical reference for every Slack caller (currently `slack-priorities`). Fix drift here, not per-skill. Verified on macOS 2026-09-22.

## Auth - session token + cookie, not a bot token

The dev has no installed Slack app, so callers reuse the dev's own **browser session**: an `xoxc-...` token plus the `d` session cookie. Both halves are required: the `xoxc` token alone returns `not_authed`; it is only valid paired with the cookie from the same session.

Cached in `~/.claude/.env`. This is deliberately NOT the API-token broker path of the global `CLAUDE.md` token rule: that rule and the broker cover named services (Shortcut, Linear, Trello, Figma, Clockify, Hubstaff), and as of 2026-12-26 `hooks/_broker_calls.py` has no Slack entry, so there is no `api_read` route for a Slack session token and cookie pair. Skills read this file in-process and never echo it. Move Slack onto the broker if the Conductor repo adds a Slack service.

- `SLACK_XOXC`: the `xoxc-...` token (the request's `token` form field, or an `Authorization: Bearer` header).
- `SLACK_D_COOKIE`: the `d` cookie **value** (starts `xoxd-...`), URL-encoded exactly as the browser sends it in `-b 'd=...'`. Store the value only, not the `d=` prefix.
- `SLACK_D_S_COOKIE`: optional. Some workspaces also require the `d-s` cookie. Only set it if `auth.test` fails with `d` alone.

Every request sends the token as a Bearer header **and** the cookie:

```
Authorization: Bearer <SLACK_XOXC>
Cookie: d=<SLACK_D_COOKIE>            # append ; d-s=<SLACK_D_S_COOKIE> only if present
```

### When the token is dead

`auth.test` returning `{"ok": false, "error": "not_authed"|"invalid_auth"}` means the session expired (logout, password change, or the workspace session-duration policy). Refresh: **Slack in a browser, DevTools, Network, reload, pick any `/api/` XHR (e.g. `client.counts`), Copy as cURL.** Extract the `token=xoxc-...` field and the `d=` cookie, overwrite both in `~/.claude/.env`, retry. One copy-as-cURL yields both values; do not ask for a "new token" in the abstract.

## Read-only method allowlist - hard boundary

Slack skills are **report-only**. Only these methods are ever called:

- `auth.test`: resolve the caller's own `user_id` / `team_id`, and liveness-probe the token.
- `users.list` / `users.info`: resolve user IDs to display names (cache `users.list` once per run).
- `conversations.list` / `users.conversations`: enumerate channels & DMs the user can see.
- `conversations.history`: read messages in a conversation since a cutoff.
- `conversations.replies`: read a thread's replies.
- `search.messages`: full-text search (works with an `xoxc` token; it is a user-scope method).

**Never** call anything that writes or signals: no `chat.postMessage`, no `conversations.mark` (clears unread badges), no `users.setPresence` / `users.setActive` (moves the green dot), no `reactions.add`. Reading history does not mark anything read and does not change presence: that is exactly what keeps this invisible to others, and a mutating call would break it.

## Token extraction (portable)

`$PY` = `python3` on macOS, `python` on Windows (`command -v python3 || command -v python`).

```bash
$PY -c "
import os
raw = open(os.path.expanduser('~/.claude/.env'), 'rb').read().decode('utf-8-sig')
env = dict(l.split('=',1) for l in raw.splitlines() if '=' in l and not l.startswith('#'))
print(env['SLACK_XOXC'].strip())
"
```

Never write the token or cookie into a skill file, a memory file, or a scratch script: `~/.claude/.env` is their one allowed home. When fanning out to subagents, have each subagent read `~/.claude/.env` itself; never paste the token/cookie into a dispatch prompt (that would spray the secret across N prompts).

## Timestamps

Slack `ts` values are unix epoch with microseconds as a string, e.g. `"1756684800.000200"`. `conversations.history` takes `oldest` / `latest` in that format (integer seconds are fine). A message's `ts` is also its identity and its thread key.

Cutoff helper, a calendar date to an `oldest` epoch:

```python
import datetime
oldest = str(int(datetime.datetime(2026, 9, 1, tzinfo=datetime.timezone.utc).timestamp()))
```

## Pagination & rate limits

- Cursor pagination: responses carry `response_metadata.next_cursor`; loop until it is empty, passing it back as `cursor`. `conversations.history` caps `limit` at ~200 (use 200 to be safe).
- Rate limits are per-method tiers. `conversations.history` is Tier 3 (~50/min) and has been tightened for non-Marketplace tokens, so pace requests and honour a `429`'s `Retry-After` (seconds). A month across many channels is many calls: fan the reads out across subagents (cap concurrency at 5 per `CLAUDE.md`) rather than one long serial loop.

## Identity

The caller's own `user_id` comes from `auth.test` at runtime, never hardcoded, since the token is the dev's personal session. Use it to detect `@mentions` of the dev (`<@Uxxxx>` in message text), DMs addressed to them, and threads they participated in.

## Base URL

`https://slack.com/api/<method>`: GET with query params for reads, or POST form-encoded. Always check the JSON `ok` field; on `ok:false` read `error` and surface it, do not retry blindly.
