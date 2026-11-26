# Shortcut API — shared core

Canonical reference for every Shortcut caller (`ticket` and its `shortcut.md` quirks file, shortcut-done-audit, shortcut-priorities (zng-app's `.claude/skills/`), work-recap, zirtue-release-backfill). Fix drift here, not per-skill. The create/update/pickup trio merged into `/ticket` on 2026-08-18.

## Calling the API

Never read a token file. Every Shortcut call goes through the Conductor broker, with service `shortcut` and the `/api/v3/...` path (query string included):

- Where the `api_read` / `api_write` tools exist (deferred: load their schemas with ToolSearch), use them: `api_read` for GET, `api_write` for POST/PUT, JSON body as the request body.
- Elsewhere run `python C:/Users/tecno/Desktop/Projects/claude_usage_in_taskbar/scripts/cc-api/cc_api.py shortcut PATH [-X METHOD] [-d JSON|@file] [-o OUT_FILE] [--download]`. It works only where `CC_BROKER_TOKEN` is set. The recipes below write it as `cc_api shortcut PATH`.
- The answer is a wrapper, not the Shortcut JSON: `{"ok": true, "status": 200, "body": "<the response text>"}` (`ok:false` carries `error`). Parse the story with `json.loads(answer["body"])`. With `-o OUT_FILE` the daemon writes the response text itself to that file and the answer names `out_file` instead of `body`, so `json.load` on the file reads the story directly.
- If neither works, give Joe that exact command. If a call returns `ok:false`, pass him the line it names and never ask him for a token.

## Fixed identity

- Dev Shortcut UUID: `699c76fe-9076-4424-ba22-2bb3534f417e`
- Dev mention name: `josipmui`
- Dev git author: `JosipMuzicZirtue` (email `josip.muzic+zirtue@cinnamon.agency`)

## ENG - Core Workflow (id `500018252`) states

- `500018253` Backlog (unstarted)
- `500018254` To Do (unstarted)
- `500018255` In Progress (started)
- `500018256` PR Review (started)
- `500018257` Testing (started)
- `500018415` Blocked (started)
- `500018659` Ready for deploy (started)
- `500019399` On hold (started)
- `500018258` Complete (done)
- `500019415` Won't do (done)

## ZNG repos (sibling absolute paths)

- `C:/Users/tecno/Desktop/Projects/zng-app`
- `C:/Users/tecno/Desktop/Projects/zng-admin`
- `C:/Users/tecno/Desktop/Projects/zng-api`
- `C:/Users/tecno/Desktop/Projects/zng-biller`

Fetch (never pull/checkout) before reading, when a skill needs current remote state.

## Git cross-reference recipe

```bash
git log --all --oneline -E --grep="^${id}:"
```

If no prefix match, also try a broad `--grep "$id"` to catch bundled references, but confirm any hit is actually about the ticket before treating it as related work — a 5-digit number can coincidentally match unrelated text.

## Fetching a story with comments

```bash
cc_api shortcut /api/v3/stories/<id>
```

A read-only `curl` GET inside a shell loop piped into an interpreter was once blocked by `hooks/outbound-verify-guard.py` as an unverifiable REST write (a false positive, tracked by todo 1151, not fixed). `Invoke-RestMethod` from PowerShell was not blocked.

The same guard reads a write's `-InFile` path up to the next space, so `-InFile C:\tmp\x.json; ...` fails with "cannot read the body file C:\tmp\x.json;". Quote the path (`-InFile 'C:\tmp\x.json'`) and end that statement with a newline, not `;` (hit twice on 2026-10-22).

Full story JSON includes `comments[]`, `description`, `workflow_state_id`, `blocked`/`blocker`, `story_links`, `branches`, `pull_requests`, `commits`. Read `comments[]` in full, chronological order: a comment can silently reverse, narrow, or add scope the description never mentions (see `/ticket`'s Pickup flow). For provenance-checking a claim attributed to Shortcut (e.g. a todo's "per PM decision" citation), the comment thread is often the only place that backing actually lives.

## Fetching a story's history

```bash
cc_api shortcut /api/v3/stories/<id>/history
```

Returns real workflow-state transitions with timestamps and the member who made each one, verified
live 2026-09-25 against story 55411 (HTTP 200, 4 entries). Response shape: a top-level list, each
entry `{changed_at, actions[]}`, each action carrying `entity_type` and a `changes` map keyed by
field name with `{old, new}` (e.g. `workflow_state_id: {old: 500018254, new: 500018257}`). Use this
instead of inferring board-lag from `moved_at` plus git timestamps: on 55411 the history proved a
To Do -> Testing -> To Do bounce 2 seconds after a QA comment, which guessing from commit dates
cannot produce.

## Searching stories

```bash
cc_api shortcut "/api/v3/search/stories?query=owner%3Ajosipmui%20!is%3Aarchived%20!is%3Adone&page_size=25"
```

Common query operators: `owner:<mention>`, `!is:archived`, `!is:done`, `completed:<date>..*`, `title:"<exact phrase>"`. Add `&detail=full` to the path for full story objects (comments, description) in the same response instead of a second per-story fetch. Paginate via the response's `.next` field (a full relative URL, `null` when exhausted): don't assume `page_size` alone means one page. The search API rejects `workflow_state_ids` as a query/body key; filter to specific states client-side after fetching.

**A literal `+` and `%20` are the same space in a hand-built `?query=` URL**, so the `+` form in
`skills/work-recap/zirtue/weekly.md` and the `%20` form here and in
`skills/zirtue-release-backfill/reference.md` are both correct. Verified live 2026-10-08: `query=owner:josipmui+!is:archived+!is:done`
and the same query with `%20` both returned HTTP 200, `total=86` and an identical first page of 25
ids, while `%2B` (a real plus sign) returned `total=0`. Only an actual plus character in the query
needs `%2B`; the `%`-encoded path above already does.

**Free-text `query` is fuzzy/relevance-ranked, even combined with `state:"X"`: it returns unrelated stories ranked in, not a real AND filter.** `title:"exact phrase"` scopes more precisely. Carried forward, not re-verified this session (from a single hand-rolled-script session, 2026-08-13/14): a colon inside the quoted phrase (`title:"AP:"`) gets dropped, and the search falls back to matching the bare token as a substring of unrelated words (e.g. "Web App" contains "AP"), so a punctuated `title:` phrase needs a local post-filter on the returned `name` field before trusting the result set.

## Mutating a story: state-only PUT

```bash
cc_api shortcut /api/v3/stories/<id> -X PUT -d '{"workflow_state_id":<target_id>}'
```

**Never include `custom_fields` in this PUT unless intentionally updating a field — the key REPLACES the entire array, wiping every other pinned value.**

## Posting a comment

```bash
cc_api shortcut /api/v3/stories/<id>/comments -X POST -d '{"text":"<comment text>"}'
```

Only post when the dev gives exact text or explicitly asks — never draft-and-post in the same step.
