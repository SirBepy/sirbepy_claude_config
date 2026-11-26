---
name: linear
description: Query Linear via GraphQL - search, list, look up tickets, projects, sprints. Writes go through /ticket.
argument-hint: "<ticket-id or query>"
---

# /linear

> Read-only access to Linear tickets, projects, and sprints via the GraphQL API.

**Writes live in `/ticket`.** `skills/ticket/linear.md` is the write entrypoint (create,
update, pickup) and points back at this file for the access route and the
ownership gate below - both stay defined here, not duplicated there.

## Access

**Never read a token file.** The `api_read` / `api_write` tools (deferred: load their schemas with ToolSearch first; service `linear`, path `/graphql`, body `{"query": "...", "variables": {...}}`) make the call with the stored key, which no chat sees. If one returns `ok:false`, pass the line it names to the dev and never ask them for a key. Where those tools do not exist, run `python C:/Users/tecno/Desktop/Projects/claude_usage_in_taskbar/scripts/cc-api/cc_api.py linear /graphql -d '<json>'` (it works only where `CC_BROKER_TOKEN` is set), and otherwise give Joe that exact command to run.

## API basics

- Endpoint: `https://api.linear.app/graphql` (the broker adds the auth header).
- Body is `{ "query": "...", "variables": {...} }`.
- Pass user input through `variables`, never string-interpolated into the query, so a search term containing `"` or `\` cannot break the request or inject GraphQL.
- Linear signals a bad query with an `errors` array and `data: null` (HTTP 200 or 400). Always check the answer for `errors`: without that a broken query looks like "no results", the most common silent failure here.

### Sanity check (viewer)

Send `{ "query": "{ viewer { id name email } }" }` to service `linear`, path `/graphql`.

## Query recipes

See `skills/linear/queries.md` for the ready-made recipes: lookup by ID, keyword search, tickets assigned to the dev, project/cycle listing, project listing, issues-in-project, and pagination.

## Output format

Always summarize cleanly - not raw JSON dumps:

```
MOB-123 - Flight Change Notification (In Progress)
Assigned: Josip Muzic | Priority: High
https://linear.app/revaire/issue/MOB-123
```

For lists, a compact table:
```
MOB-123  Flight Change Notification    In Progress   High
MOB-124  Push notification opt-in      Backlog       Medium
MOB-125  Booking confirmation screen   Done          Low
```

## Write rules - the ownership gate

Writes are allowed, but **ownership decides what you may touch**. The dev is
`Josip Muzic` (`bd12064d-f1d8-4ada-9e95-efda3df0ade6`). Someone else's ticket is
someone else's; a wrong edit is visible to the whole team and there is no undo.

**Always permitted:**

- **Create** a new issue (`issueCreate`). Assigning it to anyone is fine - filing
  a ticket for a colleague is normal, editing theirs is not.
- **Assign an unassigned ticket to the dev himself** (`assigneeId` = the dev's
  own id, on a ticket whose `assignee` is currently null). Picking up unclaimed
  work is the same class of act as dragging your own card across the board, and
  the old gate blocked it for no benefit - it forced a manual click before Claude
  could touch a ticket it was already told to work on. Taking a ticket **off**
  someone else, or handing one **to** someone else, stays forbidden below.
- Any read.

**Permitted only on tickets the dev CREATED** (`creator.id` == the dev's id):

- Change `title`, `description`, labels, priority, estimate, project, or delete.

**The two exceptions on tickets the dev did NOT create:**

- **Moving `stateId` (status) - and nothing else - when the dev is the assignee**
  (`assignee.id` == the dev's id). Dragging your own card across the board is
  expected of you; rewriting the ticket is not.
- **Claiming it**, per the self-assign rule above: `assigneeId` = the dev's own
  id, and only when `assignee` is currently null.

**Never, on a ticket the dev did not create:**

- Touch `title` or `description`. No "small clarification", no typo fix, no
  reformatting, no appending a note. This is the rule that matters most.
- Delete it, or change priority/labels/project.
- Set `assigneeId` to anyone other than the dev, or clear an assignee that is
  already set. Self-claiming an unassigned ticket is the only assignment write.

**Before ANY `issueUpdate`,** fetch `creator { id }` and `assignee { id }` first
and prove the edit is allowed. If it isn't, stop and tell the dev what you would
have changed - never "just this once". Comments (`commentCreate`) are additive and
fine anywhere; use one instead of editing someone else's description.

### Create recipe

Send this through `api_write` (service `linear`, path `/graphql`):

```json
{
  "query": "mutation($input: IssueCreateInput!) { issueCreate(input: $input) { success issue { identifier url title } } }",
  "variables": { "input": {
    "teamId": "2ae199d9-e3a7-49d1-8e1a-3268a97dc5de",
    "title": "...",
    "description": "...",
    "assigneeId": "..."
  } }
}
```

`teamId` is REV (Revaire Product), `description` is markdown, `assigneeId` is optional.

Teams: `REV` Revaire Product `2ae199d9-e3a7-49d1-8e1a-3268a97dc5de` ·
`REV2` Revaire Tasks `0017fd8a-0a91-4123-914b-4c5f6ab6d7da`.
Ticket ids in this org look like `REV-4833`, so REV is the default unless told otherwise.

## Rules

- Reads are unrestricted. Writes follow the ownership gate above - re-read it before any mutation.
- Never ask the dev for the API key.
- Always check the answer's `errors` array: a silent empty result is usually a failed query, not zero matches.
