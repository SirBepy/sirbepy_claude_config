---
name: ticket
description: Files, updates, or picks up a ticket; tracker inferred from the repo's remote. Use for "file a ticket" or "log a bug".
argument-hint: "[create|update|pickup] <ticket id and/or free-form description>"
---

# /ticket

> One entrypoint for the three per-ticket operations. The tracker is looked up from the repo, never
> guessed and never asked about.

The three verbs share one skill for **consistency of enforcement, not DRY** - the gate that blocks
a create against already-finished work only helps if every path reaches it.

**Every ticket create and every description rewrite goes through this skill**, for any session or
sub, including `/zng-kickoff`'s `kickoff.py create` / `describe`. Those scripts are only the
transport. 2026-11-30: a zng-admin sub filed sc-56941, sc-56942 and sc-56943 straight through
`kickoff.py create` without invoking `/ticket`, and the tickets shipped with an "Ask" section
holding an open question ("confirm which URL...", "ask Airion before building it").

**A ticket never carries an open question.** It says what to build and how to accept it. An unknown
is resolved BEFORE filing (Create step 3b), never parked inside the ticket.

## Step 0 - Resolve the tracker

`git remote get-url origin`, then match the owner. Same mechanism as `hooks/gh-account-switch.sh`,
which already maps this repo family for `gh` accounts.

| origin owner | Tracker | Quirks file |
|---|---|---|
| `zirtue-corp` | Shortcut (Zirtue) | `shortcut.md` |
| `revaire` | Linear (Revaire) | `linear.md` |
| anything else | **none - out of scope** | - |

**Out of scope means stop.** Fibo-Studio tracks tickets nowhere consistent (possibly Trello,
possibly Slack, possibly GitHub issues - unknown as of 2026-08-18), and personal repos have no
tracker at all. Name the remote, say no tracker is mapped for it, and stop. Never guess an org,
never fall back to the `.claude/todos/` backlog: that silently turns an outward-facing request into
a private note. Extend the table when a repo family actually gets a tracker.

Read the resolved quirks file in full before any API call. It carries the identity, endpoint,
pinned ids, and write mechanics that genuinely differ; everything below is shared.

## Step 1 - Resolve the verb

- An id plus field changes, or "move X to Y" -> **update**.
- A bare id, or "pick up X" / "what is X about" -> **pickup**.
- Anything else -> **create**.

Ambiguous between update and pickup on a bare id: pickup. It is the read-only one.

## Create

### 1. Ground the draft in current code first

Applies to FE "implement this design/flow" or "build Y screen" tickets against an existing app.
Skip for bugs, chores, and BE tickets.

Read the current implementation of the affected screen (an Explore subagent if it is a wide read)
and diff it against the new design. Never paraphrase a linked design ticket's spec text as if it
were that diff. Confirm whether the visual reference is a live-product screenshot or a Figma/Miro
mockup before picking a description shape: repro/actual/expected only fits a defect in a *running*
product. Default to one ticket per shared root cause, not one per symptom.

### 2. State the claim

Name the concrete file or behaviour the ticket asserts is missing or broken, as a literal string
that will appear in a `grep` - a function, component, selector, or error text, never a paraphrase.
That string is step 3's input, and without it step 3 cannot really run.

### 3. Ground check - MANDATORY, both platforms, before the creation questions

Run `~/.claude/refs/outbound-ground-check.md` in full, before asking anything in step 4. Asking
title/epic/priority/estimate first is what turns a reuse into a filed duplicate - the dev has
already answered a card that should have been "reuse this instead?". It is platform-agnostic by
design: queries 1 (merged/open PRs) and 3 (the claim at the tracked branch) are identical
everywhere, and it carries the per-tracker form of query 2 for both Shortcut and Linear.

- **Clean or soft:** write the marker exactly as that file specifies (the helper script, never
  `Set-Content`), as its OWN tool call immediately before the create call, never chained into the
  same command as the POST (see step 6).
- **Reuse candidate:** do not write the marker and do not open step 4 yet. Put the hit to the dev -
  id, title, type, state, and a one-line reason the draft is or isn't the same unit of work. A
  `UX:`/design-typed hit is not automatically a different unit of work from its FE/BE
  implementation; it is often the reuse target. Only a dev confirmation that the work is genuinely
  separate opens step 4.
- **Hard stop:** do not write the marker. Report the hit and stop. `hooks/shortcut-create-guard.py`
  and `hooks/linear-create-guard.py` block the create without a fresh marker - that is the
  mechanism working, not a failure.

### 3b. Resolve every unknown before drafting

List what the draft does not know: a URL or route, which of two behaviours is wanted, whether a
field is editable, who owns a piece, what a design leaves open. For each one, in order:

1. **Answer it from the sources.** One READ-ONLY sonnet subagent per unknown (preamble per
   `refs/builder-preamble.md`), pointed at the linked tickets, the design, and the code of every
   sibling repo (FE, BE, the design's Figma via the project's standing key). The answer goes into
   the description as a statement of fact or as a requirement with its source.
2. **Genuinely unanswerable** (the subagent names what it checked and found nothing): it is the dev's
   call or a person's call, never the ticket's. Ask the dev on the question card; if the answer lies with
   a teammate, draft the message to that person for him (Drafts panel) and wait. The dev's answer, or
   the teammate's, goes into the ticket as a decision.
3. **Still unresolved and not blocking**: leave the item out of the ticket. Do not file a ticket
   that tells the dev to go and find out.

If the unknown blocks the whole ticket, do not file it yet: report that to the dev and stop.

### 4. Front-load the questions

One `AskUserQuestion`, never open-ended, skipping anything the invocation already answered. What to
ask is platform-specific (Shortcut needs epic, priority and estimate; Linear needs team and
priority) - the quirks file lists them.

**Carve-out - explicit file-it directive:** skip the card entirely when the invocation is itself an
imperative to create the ticket now, not a description that could merely lead to one - "file a
ticket for X", "log this as a bug", "open a ticket for Stevan" all qualify; "there's a bug in X" or
"should we track this?" do not, because neither commits to creating. On a qualifying invocation,
infer every field the card would have asked (title from step 2's stated claim, the rest from the
quirks file's own defaults and inference rules) and name EVERY inferred value in step 6's report
line - the disclosure is what makes the skip recoverable, never skip without it.

### 5. Description - smallest shape that fits

**Source every requirement first.** Before drafting, list each requirement (every action item and
acceptance criterion) with its source: Figma text, a product doc, the dev's own words, or an
existing ticket line. Anything with no source is Claude's suggestion: cut it, or settle it through step 3b and then cite
the answer. Never an action item or AC without a source, and never a `Questions` / `Ask` /
`Open questions` section or an inline "confirm X" / "ask Y before building" line: that hands the
dev an unknown the ticket should have resolved. That list goes into every verifier prompt's
Pointers field, not the ticket body, so the source trace can check it without padding the ticket.
Widening a sourced rule (more callers, more
routes, more actors than the source names) is an unsourced requirement too. Why: sc-56481,
2026-10-22, was filed with ACs that extended a product rule ("at least one Admin remains", portal
team management) to staff callers and to user delete/archive routes; the BE dev objected and the
ticket was unnecessary.

For a "BE lacks guard X" ticket, also check, before drafting, whether existing role guards,
self-action blocks or other open tickets already make the forbidden state unreachable for the
actors the rule covers, and who legitimately needs the blocked action (staff, support,
offboarding). If the state is already unreachable, or a legitimate actor needs the action, do not
file; put the finding to the dev instead.

The dev consistently finds Claude-drafted tickets too long. When in doubt, write less.

Headings are the template's own: `# CONTEXT`, `# ACTION ITEMS`, `# ACCEPTANCE CRITERIA (QA)`. The
requirements section is "Action items", never "Ask". Every line states something to build or to
verify; a line phrased as a request to someone ("confirm", "ask", "check with", "decide whether")
is an unresolved unknown and goes back to step 3b.

- **Bug for a known engineer:** plain prose, 10 lines max, no headings, no QA criteria. One
  paragraph of what happens versus what is expected, then `Repro:` as 3-5 numbered steps.
- **Chore / small refactor:** 1-3 sentences. What, why, where. No headings.
- **Feature someone may pick up cold weeks later:** the full `# CONTEXT` / `# ACTION ITEMS` /
  `# ACCEPTANCE CRITERIA (QA)` template, with a Regression group. Only for multi-day features.

Relationships use the tracker's native link primitive, never a `# RELATED` prose block. Prefer
smaller scopes as well as smaller descriptions: two independently shippable chunks are two tickets.

### 6. Create, log, report

First run `~/.claude/refs/outbound-verify.md` on the final title and description: 3 fresh
subagents must each PASS that exact text, or `hooks/outbound-verify-guard.py` blocks the call.
Before round 1, run its step 1 refresh (`scripts/freshness.py`: fetch every repo the draft names,
read the state of every ticket it cites) and hand the printed shas and states to the verifiers;
`scripts/verify_prompt.py` will not build the prompt without them.

Write the ground-check marker as its OWN tool call, then make the create call in the next one,
inside the marker's 120 s window. Never chain the marker script and the POST in one command:
`hooks/shortcut-create-guard.py` runs before the command executes, so it sees no marker yet and
blocks (hit 2026-10-21, sc-56468).

One API call per the quirks file. Capture the returned id and URL, append the log entry the quirks
file specifies, then tell the dev the id, the URL, and which defaults were applied.

### Night window (client repos, 23:00-10:59)

From a session whose cwd is in a client repo, `hooks/outbound-verify-guard.py` and
`hooks/shortcut-create-guard.py` deny every ticket create, text edit or comment, and every PR
create, comment or review with a body, between 23:00 and 10:59 local. Dev, 2026-10-22: "i dont
wanna create a ticket at 3am". State-only moves and reads stay open. The denial names the window
and the override.

- **The dev is around:** ask through the question card. Only on a yes, run in its OWN tool call
  `python C:/Users/tecno/.claude/hooks/commit-window-guard.py allow "<repo root>" --scope outbound --reason "<the dev's answer, quoted>"`
  and retry. This approval is separate from the commit window's: a yes to a commit does not post
  a ticket.
- **The dev is not around (overnight, unattended):** defer, never post:
  1. Run everything up to the POST now: ground check, then `refs/outbound-verify.md` on the exact
     text. Verification is not bound to the window.
  2. Write the request body to a file under `C:\tmp\<topic>\`.
  3. Schedule a one-shot wake-up with `target: "this_chat"` at 11:00 local. It must be this chat:
     the verifier proof is read from this chat's transcript, so a new chat cannot post the text.
     The prompt names the body file, the verified text, and the steps below.
  4. At fire time: re-run the ground check (the board moves overnight), write the marker as its
     own tool call, then make the POST in the next one.

## Update

### 1. Resolve the targets

Accept one or more ids plus the changes. For "all tickets matching X", search first and confirm the
resolved id list via `AskUserQuestion` before mutating anything. Never act on an inferred set. A
bulk state move ("move sc-54900, sc-54901, sc-54902 to Testing") is still this flow, not a
hand-rolled REST loop outside it - resolve all three ids here, then run each through steps 2-5.

### 2. Check the workflow before picking a state id

Every ticket's `workflow_id` gates which `workflow_state_id` values are valid for it - not every
ticket in a bulk move lives in the same workflow. GET each story first and read `workflow_id`
before choosing the target state; a mismatch 422s with
`{"message":"Workflow state and Team are not compatible."}` (hit on sc-54902, filed under UI
Design, 2026-09-01). Platform workflow tables live in the quirks file, e.g. `shortcut.md`'s ENG
and UI Design sections.

### 3. Know which changes are claim-bearing

This is the distinction the guards enforce, so it decides whether step 4 runs:

- **Claim-bearing** - `name`, `description`, comments. These assert something about the world, so
  they get the ground check.
- **Not claim-bearing** - state moves, self-assign. Frictionless on purpose. Do not widen this
  without asking the dev.

### 4. Ground check, narrower than create's

Only for claim-bearing changes, and only **one** hard stop carries over: query 3 finding the claim
absent at the tracked branch, which means the update is about to describe something untrue. "This
already exists" is not a reason to stop an update - the ticket exists precisely because the work is
live. Queries 1 and 2 are informational here; report them, never block on them. Full rules are in
`refs/outbound-ground-check.md`'s own "Updates are a different question" section.

A description rewrite follows Create's step 3b and step 5 rules too: no open question, no `Ask`
section, every requirement sourced.

A claim-bearing change, a comment included, also needs `refs/outbound-verify.md`'s 3-subagent
check on its exact text before the write; `hooks/outbound-verify-guard.py` enforces it.

### 5. Write, one ticket at a time

Sequential, never parallel - it avoids rate-limit surprises and keeps the per-ticket report honest.
The write mechanics differ sharply per platform and both have a destructive failure mode; the
quirks file is not optional reading here. Report one line per ticket: id, title, fields changed,
before -> after for anything overwritten.

## Shortcut reads, outside pickup

A plain lookup - "what does sc-12345 say", a before-filing search, confirming a custom-field value
- does not need the full Pickup flow below (comment-by-comment read, design pull, state-move
offer). This is Shortcut's equivalent of the `/linear` read path named in "Out of scope" below, so
a session stops hand-rolling the same curl one-liner per ticket.

**State of one or more tickets** ("what state are sc-56598 and 56595 in, and what was the last
comment"): one command, no files written, member names and state names resolved.

```bash
python -I ~/.claude/skills/ticket/scripts/shortcut_triage.py states 56598 56595
```

It prints `sc-<id> | <state> | blocked=<bool> | epic=<id> | owners=<mentions> | upd=<ts> | <name>`
plus the latest comment per id (`--comments N` for more, `--json` for the raw stories). Never a
curl loop (`hooks/outbound-verify-guard.py` blocks one) and never a fresh Python heredoc for this.

For the full text of one ticket, use the recipe below, through the broker (`api_read`, service `shortcut`,
or `cc_api`, see `refs/shortcut-api.md` "Calling the API"). Shortcut
descriptions contain narrow no-break spaces that crash a default Windows Python's cp1250 stdout
with `UnicodeEncodeError` - `PYTHONIOENCODING=utf-8` on the consuming `python` call avoids it.

```bash
python C:/Users/tecno/Desktop/Projects/claude_conductor/scripts/cc-api/cc_api.py shortcut /api/v3/stories/<id> \
  | PYTHONIOENCODING=utf-8 python -c "import sys,json; sys.stdout.reconfigure(encoding='utf-8', errors='replace'); d=json.loads(json.load(sys.stdin)['body']); print(d['name']); print(d['description'])"
```

The broker prints a wrapper (`{"ok", "status", "body"}`), so the story is the parsed `body` string; a failed call prints `ok:false` with `error` and the `['body']` lookup fails loudly.

Searching instead of a known id: `refs/shortcut-api.md` ("Searching stories") has the
`search/stories` recipe; the same `PYTHONIOENCODING` handling applies.

## Pickup

### 1. Fetch the full ticket - description AND every comment

**Non-negotiable, every pickup, no exceptions**, even when the ticket looks simple. Comments are
where scope actually gets revised: a QA note about a bug the description never mentions, a reviewer
rejecting the approach, a "let's do X instead". Caught live on sc-54229, where the description said
nothing about horizontal scrolling but a comment did, and that was the real ask.

Read every comment in chronological order. Never sample, never skim the last one only, never skip
because there are a lot. Download and Read any image attached to a comment - a screenshot is often
the clearest statement of the actual bug. Also read current state, blocked/blocker relationships,
and any linked branches, PRs or commits.

A ticket split off a UX-typed one, or carrying its own `external_links` Figma/Miro URL, is not
done being fetched yet: pull that design (this ticket's own link, or its UX ancestor's if it has
none) and read it before any implementation starts, the same "ground against the real design, not
its prose paraphrase" rule Create's step 1 already applies when drafting. Skip this for tickets with
no design link and no UX ancestor. Caught live on sc-55166, split off UX ticket sc-54515: built
entirely from the prose spec, never pulled the linked Figma, and the approved design turned out to
be a different information architecture, caught only because the dev asked to see it.

### 2. Cross-reference the code

In the current repo, plus any sibling repos the project's CLAUDE.md names as in-scope:

```bash
git log --all --oneline -E --grep="^<id>:"
```

No prefix match: retry with a broad `--grep "<id>"`, but confirm each hit is really about this
ticket. A 5-digit number matches unrelated text easily. Never treat an id in a commit message as
proof of scope match without reading the diff.

### 3. Summarize, then hand off

One tight paragraph: what the ticket asks for, its current state, whether work is already in
flight, any blocking relationship, and - called out explicitly, never buried - anything the
comments changed, added, or contradicted. If the comments added nothing, say that too, so it is
clear they were read.

Then offer to move it to In Progress via `AskUserQuestion`. Tracker state is shared, team-visible
state: never move it silently. If it is already further along than In Progress, do not offer to
move it backward - flag the mismatch and let the dev decide. Finish by asking what he wants next.

## What this skill never does

- Never files into a tracker it could not resolve from the remote.
- Never posts a comment without explicit approval.
- Never files a ticket that contains an open question, an "Ask" section, or a "confirm / ask X
  before building" line.
- Never writes the ground-check marker on a hard stop or an unresolved reuse candidate.
- Never invents an id, UUID, or custom-field value. Unknown ones get fetched and pinned in the
  quirks file.
- Never generates branch names. The dev handles git.

## Bulk triage (N stories, N-judge panel)

A one-off "search/fetch, build dossiers, N-judge panel, tally votes" job (todo 1096) does not need
rebuilding by hand. `skills/ticket/scripts/shortcut_triage.py` has `search` / `dossier` / `render` /
`batch` / `consensus` subcommands: the client (with the search API's 1000-result cap worked around
via `--split-types`), the dossier shaper, the markdown renderer, the size-capped batcher, and a vote
or median tally over N judge-verdict files. It is read-only - judging itself stays a Workflow
script or a subagent fan-out, never this file. Run its offline test with
`python skills/ticket/scripts/test_shortcut_triage.py`.

## Out of scope, deliberately

- Cross-ticket sweeps: `/shortcut-priorities` (in zng-app's `.claude/skills/`), `/shortcut-done-audit`. They operate on a board, not
  a ticket, so they stay separate skills.
- Linear reads (search, list, lookup): `/linear` still owns those, along with the access route
  and the ownership gate that `linear.md` points at. Shortcut's equivalent cheap read path
  lives in this file's own "Shortcut reads, outside pickup" section instead of a separate skill.
- Obsidian vault tickets: `/obsidian-pickup-ticket`. Explicitly out of the unification, per the dev
  on 2026-08-18.
