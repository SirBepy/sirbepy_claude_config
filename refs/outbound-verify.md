# Outbound verify: 3 subagents check the exact text before Claude posts it

> Enforced by `hooks/outbound-verify-guard.py`. Authorized by Joe on 2026-10-05 in a zng-app
> session, built the same day. Settled forks: unanimous 3/3, auto-fix then re-verify on a FAIL,
> exact match after whitespace normalization, tickets and GitHub PRs only.

Covers everything Claude itself posts to a tracker or a PR:

- **Tickets** (Shortcut and Linear, MCP or REST/GraphQL): creation, title or description rewrites,
  comments. A state move or self-assign carries no prose and passes untouched. Includes
  `kickoff.py comment|describe <id> --body-file <path>` (token read inside the script): the
  `--body-file` text (absolute path only) is what must match a verified draft; `kickoff.py move` passes.
  `kickoff.py create --title T --body-file <path>` needs T and the file text inside the SAME verified draft; a `$`, backtick or `@` argument (other than a redirect or the story id) is denied.
  Not caught, like any script: a renamed or globbed copy of it, a `python -c` that imports it or runs it through `subprocess`,
  a body file swapped after the hook read it, a whole command or the subcommand held in a variable.
  A commit message or PR body that names `kickoff.py comment` as a path or after the word python,
  or in a backtick code span, reads as a call and is denied: reword it.
- **GitHub PRs** (`gh pr create`, `gh pr edit` with a title/body, `gh pr comment`, `gh pr review`
  with a body, `gh api` writes to `pulls`/`issues/<n>/comments`, the GitHub MCP equivalents).
  `gh api .../issues/<n>/comments` is the PR conversation endpoint too, so a plain issue comment
  through it is gated as well; `gh issue ...` is not.

Out of reach: anything Joe sends himself (Slack, the Drafts panel). The `CLAUDE.md` receipts rule
still governs those, with nothing to enforce it.

This is a second gate, not a replacement for `refs/outbound-ground-check.md`. The ground check asks
"is this work already done?"; this one asks "is every claim in this text true right now?". A ticket
create or claim-bearing update needs both.

## What the hook actually checks

It reads the session transcript, so there is no marker to write and nothing Claude can fake:

1. Every prose field the call sends (title, body, description, comment text) of at least 25
   characters must appear, whitespace-normalized and otherwise **exact**, inside one verified
   draft. Shorter values (label names, a `WIP` title) are skipped.
2. A draft is verified when **3** Agent dispatches from this session carried it between
   `<<<OUTBOUND-DRAFT` and `OUTBOUND-DRAFT>>>` lines, each returned a report whose last verdict
   line is `OUTBOUND-VERDICT: PASS`, and **none** returned `FAIL`.
3. `subagent_type: "fork"` never counts: a fork inherits this session's context, so it is not an
   independent check.

Consequences worth knowing before starting:

- **Any edit after verification needs a new round**, a typo fix included. Finalize the wording,
  run the em dash check, apply Joe's edits, THEN verify.
- **A FAIL poisons that exact text for good.** Dispatching more verifiers until three agree never
  clears it; the text has to change.
- **One draft per independent posting.** Title and body of ONE posting share a draft (each field
  only has to sit somewhere inside it). Separate comments, or separate tickets/PRs, each get their
  own draft, dispatched in the same message, so a FAIL poisons only the text it is about. Drafts in
  one batch must be self-contained: no "see my comment on X" pointing at an unposted sibling, since
  the verifier cannot see posting order.
- **The text must be visible in the call**: literal in the command, in a `--body-file`/`-d @file`/
  `-InFile`/`--input` file, or in the MCP tool's input. A shell variable defined in an earlier
  call, `gh pr create --fill`, an editor, or stdin is blocked, since the hook cannot match what it
  cannot see.
- **The main session must dispatch the verifiers.** The hook reads the main transcript; verifiers
  a subagent dispatches never show up there.

## Procedure

### 1. Freeze the text

Write out the exact final text: for a ticket, the title plus description, or the comment; for a
PR, the title plus the body file's content; for a review, every comment. Joe sees and approves
this text where the calling skill asks him to; if he edits it, the round below runs again. Cut any
claim that only a run against shared state can verify (an e2e suite on a shared database, a
deploy) rather than have three verifiers re-run it.

**Refresh the moving state, in the same turn, before the first dispatch** (required whenever the
text names a repo state, branch, PR or ticket state): `git fetch --quiet` in every repo the draft
or its pointers name and record `origin/<branch>`'s sha, and read the current Shortcut state of
every ticket the draft cites. One call prints both, ready for the Pointers field:
`python ~/.claude/skills/ticket/scripts/freshness.py --repo <path>@<branch> --story <id> --find <file name>`
(`--find` lists real tracked paths so verifiers do not rediscover them). `verify_prompt.py`
refuses to build a prompt without that output (`## Freshness` in its spec). A merged PR or a moved
ticket makes text stale: zng-app, 2026-11-03, PRs 970 and 971 had merged into zng-api develop
and the draft said they had not; three verifiers each fetched, all FAILed it, and the round cost
about 280k tokens for a fact one fetch catches. A fetch after a FAIL does not undo that FAIL for
that text, so do it before round 1.

### 2. Dispatch 3 identical verifiers

Use this template from round 1 for any verify request on text plausibly headed for a tracker or PR
(a ticket reply, a ticket draft), even before Joe says to post: an ad-hoc prompt without the exact
`OUTBOUND-VERDICT:` line does not count for the hook and wastes the round.

Three `Agent` calls in one message, the **same prompt** for all three (per the zng-app finding that
varied lenses made the verdict flip every round), `model: "sonnet"`, `subagent_type:
"general-purpose"`. Background is fine; the hook reads hand-backs too. Give them the draft and
pointers only, never the conclusions or reasoning that produced it - the point is a check that
does not share the drafting context's assumptions.

Step 3 of the template below (ship review) exists because a plain fact-check round passed 3/3 on
text that still looked sloppy: zng-admin, 2026-10-05/06, a batch of 5 writes had a wrong team
field and an inconsistent batch, caught only when Joe asked for a second round framed as "a
skeptical teammate, don't let me look like an idiot". The causal-claim line in steps 1-2 is the
same fix for a different miss, zng-app 2026-10-06/07 (sc-56167): a "so X is happening because Y"
line passed as "a deduction, not an independent claim" and the conclusion turned out unproven.

```
READ-ONLY DISPATCH

Leave all changes unstaged. The main agent will run /commit by pathspec after your report-back.

`run_in_background` is FORBIDDEN in this dispatch: run every command synchronously and finish
before ending your turn. The harness auto-backgrounds any command past 120 seconds; pass an
explicit timeout up to 600000 and wait it out, never hand the build off.

You are verifying text that is about to be posted to <a Shortcut ticket / a Linear issue / a
GitHub PR>. You did not write it. Check it against the current state of the code and systems, not
against what seems plausible.

Repo: <absolute path>. Tracked branch: origin/<branch> (run `git fetch --quiet` first and read
files with `git show origin/<branch>:<path>`, not the working tree). Pointers: <files, ticket ids,
PR numbers, endpoints the text talks about>. Provenance: <who asked for this posting, and what it
descends from - a todo id, a ticket, a PR>.

Three verifiers run at once: do not run anything that writes to a shared resource (an e2e suite
against a shared database, a deploy, a migration). If a claim can only be checked that way, mark it
UNVERIFIABLE and say why. DB timestamps are usually UTC: convert before comparing them to local
file times or screenshots.

<<<OUTBOUND-DRAFT
<the exact text, verbatim>
OUTBOUND-DRAFT>>>

1. List every factual claim in the draft: what code does, what exists or is missing, numbers,
   names, states, who did what. Skip opinions and proposals. A causal or "so X" / "X is happening
   because Y" conclusion is itself a factual claim about the system, not a deduction exempt from
   receipts - list it too.
2. For each claim, one line: CONFIRMED (receipt: file:line at the tracked branch, command output,
   or API response), WRONG (receipt, plus the corrected wording), or UNVERIFIABLE (what you would
   need to check it). A causal claim whose only support is the other claims above is UNVERIFIABLE,
   not CONFIRMED - confirming the inputs does not confirm the conclusion drawn from them.
3. Ship review, beyond the prose: judge the planned non-text fields of the call (team/group, epic,
   owner, custom fields, state moves, links) against the tracker's real values and the nearest
   precedent ticket; for a batch, check the items are consistent with each other; flag wording a
   teammate could misread even when it is factually true. Label each finding:
   - FAIL: a reader would act wrongly on it (wrong sequence, conflated conditions, wrong
     target/owner/field), or a non-text field disagrees with the tracker. State the concrete wrong
     action the reader would take; without one it is not a FAIL.
   - NOTE: a format or phrasing difference from precedent that cannot be misread. Report it; it
     does not fail the draft.
4. Source trace (tickets only): list every action item and acceptance criterion in the draft and
   its source (Figma text, product doc, the dev's words, an existing ticket line), taken from the
   requirement-to-source list in the prompt's Pointers field or from a cite in the draft itself;
   check the cited text yourself where you can. FAIL when an item has no source in either place, or when it widens its source (more callers, routes, actors or states than the source
   names), since a reader would build and ship the unrequested behavior. The same item framed as a
   question is not fine: FAIL any ticket that carries an open question, an `Ask` / `Questions`
   section, or a "confirm X" / "ask Y before building" line (`skills/ticket/SKILL.md` step 3b). A "BE lacks guard X" claim you can disprove from the
   tracked branch is WRONG: if existing role guards or self-action blocks already make the state
   unreachable, say so with file:line.
5. Verdict: PASS only if every factual claim is CONFIRMED and steps 3 and 4 found no FAIL. Any WRONG,
   UNVERIFIABLE, step-3 FAIL, or step-4 FAIL is a FAIL. End the ENTIRE report with exactly one
   line containing nothing but one of the two literal strings below: no leading number, bullet or
   prefix, and no trailing punctuation or commentary on that line (the hook discards a numbered
   line such as "5. OUTBOUND-VERDICT: PASS" as no verdict):
OUTBOUND-VERDICT: PASS
OUTBOUND-VERDICT: FAIL
```

### 3. Act on the vote

- **3 PASS:** post the exact verified text. For a ticket write, write the ground-check marker
  now (it expires after 120 seconds), then post.
- **Any FAIL, rounds 1-8:** fix it without asking. Before rewriting, check the dissenting verifier's
  key receipt yourself when it contradicts the others or what is already known; a verifier can be
  wrong too. Then correct or cut each WRONG claim, hedge or cut each UNVERIFIABLE one, and run
  step 2 again on the new text with 3 fresh verifiers. A FAIL whose receipt you disprove at
  file:line needs no rewrite for its own sake, but the hook still counts it against that exact
  text, so the text must change (or Joe decides) before a clean round can count.
- **Any FAIL, round 9:** stop. Do not post and do not start a round 10. Tell Joe in one message
  which claims are disputed, what each verifier's receipt says, and the text as it stands. Joe
  raised the cap from 2 to 9 on 2026-10-26: a round-2 stop had forced a manual post when the
  only FAIL was a verifier that couldn't reach the Shortcut API. When a claim needs an API the
  verifiers may be denied, snapshot the response to a file and point them at it.

## Post it the turn Joe asks, never park it

Incident, zng-app, 2026-11-16/17 (sc-56709): Joe asked for a comment; the verifiers FAILed twice and
the text was parked unposted without telling him. The next day a sub posted a reworded version after
the tester had already tested and commented, so "merged and ready to be tested" was stale and Joe
deleted it.

- **When Joe asks to post, it is posted in that same turn.** A verifier FAIL is fixed minimally and
  re-verified right away, in the same session (the "Any FAIL" rule above). If it still cannot be
  posted (round 9, a dead token, a refusal below), send Joe a blocker message that turn naming what
  failed. Never park a requested post silently.
- **Text approved earlier gets a fresh read first.** Before posting it, re-read the ticket's latest
  comments and state (`kickoff.py story <id>`); if someone else added anything since, the text may
  be moot, so rewrite and verify it again rather than post it as is.
- **`kickoff.py comment|describe` enforce that read** (and `create` for each `--relates` story).
  This hook writes `~/.claude/state/zng-kickoff/approvals/<sha256 of the whitespace-normalized text>.json`
  whenever it passes a kickoff.py call: `approved_at` is the transcript time of the dispatch that
  began the text's latest 3-verifier round. The script then refuses, exit 1, listing the newer
  comment, state move or description edit, when anyone but the dev did one after that time. A new
  verifier round (fresh dispatches, all reported; no record is written while one is still pending)
  is the way past. A text with no record (under 25 characters, a bypassed or failed-open hook, a
  transcript without timestamps) needs `--approved-at <ISO>` with the real verification time; that
  flag is honor-system and never accepts a future time. A verifier of the same text that never
  reported keeps blocking the record, so reword the text (a new draft) after a lost verifier.
  `ZNG_KICKOFF_STATE_DIR` relocates the records and exists for the tests; never set it for a real post.

## Keeping the verify loop short

Converged practice (zng-biller, 2026-10-21/22, a batch of 3 long tickets took 4 failed rounds):

- One ticket per round, about 20 lines. Delete speculative and design-opinion sentences.
- Date every absence claim: "no BE ticket found as of <date> (title search)".
- Point verifiers at local Figma PNG renders, not the rate-limited Figma API.
- Apply all of a round's findings in ONE edit before the next round; 2 rounds then sufficed.
- Generate the prompt, never retype it: put the variable parts in a spec file and the exact text
  in the draft file (both under `C:\tmp\<topic>\`), then run
  `python ~/.claude/skills/ticket/scripts/verify_prompt.py <spec.md>`. It fills the template above
  (read from this file at run time) and prints the prompt to paste into all 3 `Agent` calls. After
  a draft edit, rerun it and paste the new output; the pointers never drift between rounds.
  The spec format is in the script's docstring.
- A newly merged PR or ticket makes text stale: step 1's refresh runs before round 1, and again
  before any later round that comes more than a few minutes after the last one.

## When the hook itself is broken

Set `CLAUDE_OUTBOUND_VERIFY_BYPASS=1` in the session environment (`settings.json` `env`, or
exported before launching). An inline `VAR=1 cmd` prefix never reaches a PreToolUse hook. A hook
crash fails open on its own; a missing `transcript_path` in the payload fails open too.
