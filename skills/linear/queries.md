# linear — query recipes

Ready-made GraphQL recipes for the `/linear` skill. Send each one through the access route in the "Access" section of `skills/linear/SKILL.md` (service `linear`, path `/graphql`). Each recipe gives the request body (`query` plus `variables`) and the response key to read. After every call, check the response for `errors` before trusting `data`.

## Primitives

### Look up ticket by ID (e.g. MOB-123) - full context

Linear accepts team-prefixed IDs like `MOB-123` directly in `issue(id:)`. A description can be years
stale while the live decision sits in a comment or a relation, so this recipe fetches everything in
one query: `description`, `priorityLabel`, `state`, `assignee`, `creator`, `project`, `labels`,
`parent`, `children`, `attachments`, `comments`, `relations` and `inverseRelations`.

**`inverseRelations` is the field most likely to be dropped from a hand-written query, and it's the
one that carries "blocked by"** - don't skip it.

```json
{
  "query": "query($id:String!){ issue(id:$id){ identifier title description url priorityLabel state{name} assignee{name} creator{name} project{name} labels{nodes{name}} parent{identifier title} children{nodes{identifier title state{name}}} attachments{nodes{title url}} comments{nodes{createdAt user{name} body}} relations{nodes{type relatedIssue{identifier title state{name} assignee{name}}}} inverseRelations{nodes{type issue{identifier title state{name} assignee{name}}}} } }",
  "variables": { "id": "MOB-123" }
}
```

Read `data.issue`.

A description alone is not an answer - read `comments` newest-first before reporting what a ticket
says; the live decision is often in the most recent comment, not the description.

### Look up ticket by ID - shallow (list/table variant)

Same shape as the assigned-tickets and issues-in-project recipes below - scalar fields only, no
comments or relations. Use this for a cheap lookup when full context isn't needed.

```json
{
  "query": "query($id:String!){ issue(id:$id){ identifier title description state{name} assignee{name} priorityLabel labels{nodes{name}} url } }",
  "variables": { "id": "MOB-123" }
}
```

Read `data.issue`.

### Search tickets by keyword

Use **`searchIssues(term:)`**. Do NOT use `issueSearch(query:)` - it is **deprecated** and returns `{ errors: [{ message: "deprecated" }], data: null }`, which is why the `errors` check matters: without it that looks like an empty list.

```json
{
  "query": "query($t:String!,$n:Int){ searchIssues(term:$t, first:$n){ pageInfo{ hasNextPage endCursor } nodes{ identifier title state{name} assignee{name} url } } }",
  "variables": { "t": "flight change", "n": 50 }
}
```

Read `data.searchIssues.nodes`.

### List tickets assigned to the dev

```json
{
  "query": "{ issues(filter:{ assignee:{ isMe:{ eq:true } }, state:{ type:{ neq:\"completed\" } } }){ nodes{ identifier title state{name} priorityLabel dueDate url } } }"
}
```

Read `data.issues.nodes`.

Always select `priorityLabel` (String), never bare `priority` (Int, where 0 means No priority) - a low number is not a low P-number, it means unprioritised.

### List issues in a project or cycle (sprint)

Find the team's active cycle, then list its issues.

Step 1, the active cycle per team:

```json
{
  "query": "{ teams { nodes { id name activeCycle { id name startsAt endsAt } } } }"
}
```

Read `data.teams.nodes`.

Step 2, the cycle's issues (use the cycle `id` from step 1 in place of `CYCLE_ID`):

```json
{
  "query": "query($id:String!){ cycle(id:$id){ issues{ nodes{ identifier title state{name} assignee{name} } } } }",
  "variables": { "id": "CYCLE_ID" }
}
```

Read `data.cycle.issues.nodes`.

### List projects

```json
{
  "query": "{ projects { nodes { id name state description url } } }"
}
```

Read `data.projects.nodes`.

### List issues in a project

```json
{
  "query": "query($id:String!){ project(id:$id){ issues{ nodes{ identifier title state{name} assignee{name} url } } } }",
  "variables": { "id": "PROJECT_ID" }
}
```

Read `data.project.issues.nodes`.

## Pagination (don't trust the first page)

Connection fields (`nodes`) return **only the first 50 results by default** - a "complete" list may be silently truncated. To get more, request a larger page with `first:` and follow the cursor. Send the first call with `"a": null`:

```json
{
  "query": "query($t:String!,$a:String){ searchIssues(term:$t, first:50, after:$a){ pageInfo{ hasNextPage endCursor } nodes{ identifier title } } }",
  "variables": { "t": "flight change", "a": null }
}
```

Read `data.searchIssues`. Keep its `nodes`. While `pageInfo.hasNextPage` is true, send the same body again with `"a"` set to the previous response's `pageInfo.endCursor`, and append each page's `nodes`. Stop when `hasNextPage` is false.

For a quick lookup the default 50 is fine - only loop when the user wants the full set or a count.
