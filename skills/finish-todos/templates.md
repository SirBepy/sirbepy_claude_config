# /finish-todos templates

Copy these into `.for_bepy/finish-<YYYY-MM-DD>/` at the start of a run. They are derived from
the 2026-11-07 run's files.

## triage.md

```md
# /finish-todos <date> - triage and decisions (orchestrator scratch)

START_SHA: <sha>   EXPECTED_BRANCH: <branch>

Read-only scout read every open todo on <date> against the tree after the Phase 1 cleanup merged
(HEAD then, which is later than <START_SHA>). Every sub gets this file. Your lane's todos are in your brief; use this for their scout notes, the settled decisions,
and which files other lanes own.

## Settled decisions (Joe, or decided by the orchestrator) - do not revisit

- <id>: <the decision, one line>.

## Known baseline failures at <START_SHA> (not yours to fix unless your lane says so)

- <check>: <failure>. Compare failures by identity against this list.

## Left dirty (the dev's files, never committed by the run)

- <path>: <owned by lane <group> | no lane owns it>.

## Totals

Open: <n>. AUTO: <n>. Blocked on Joe: <n>. Excluded: <n> (reasons below).

## Lane groups

### <group title> (<n> todos)
Ids: <ids with titles>. Files (verified / NEW): <paths>.

## Blocked on Joe

### <id> <title>
[<DOMAIN>] <exact question>. Options: <a> / <b> / <c>. Recommended: <x> (<reason>).

## Excluded

- <id>: <reason>.

## Per-todo scout notes

### <id> <title>
Files (verified / NEW): <paths>. Tests that read them: <paths>.
Spec pack: <one paragraph>.

## Questions

<Joe is away: never call ask_user_question. A fork with a defensible answer: decide it and record it
in the todo's `## Decided` block. A fork with none: write it to the todo's `## Open questions`
block (format in `refs/todo-run-contract.md`), leave the todo open, move on.>
```

## queue.md

```md
# Sub queue (orchestrator state, <date>)

START_SHA: <sha>   EXPECTED_BRANCH: <branch>
phase: queued   <!-- queued | run | closing | review | report: the resume point, see SKILL.md -->

Human-readable mirror of the run plan (`run_plan status` is the source of truth after a compaction
or `/respawn`). Phase 4 registers the briefs below verbatim as each sub step's `spawn`; they stay here
so a plan that had to be re-created is rebuilt from them.

## Lanes

- <lane>: <sub-1 = step id> (<ids>) -> <sub-2> (<ids>) -> <sub-3> (<ids>)   <!-- each sub also has a main step <id>-check -->

## Sub briefs, first subs and followers (spawn verbatim)

### <sub-1 or sub-2>
task: <under 80 chars>
goal: <what the lane is for>
done_when: <ids archived, tests named below green>
writes: true   files: [<paths>]   report_back: true
decisions: <settled decisions that apply>
prompt: <see the sub brief below>

## Log

- <sub> finished: <ids> archived (<shas>). Master tests: <result>. Left for Joe: <items>.
<!-- Phase 7 ends the Log with a line that starts with RUN COMPLETE; never write it earlier -->
```

## Sub brief (the `prompt` field)

```text
You are one lane of a /finish-todos run. Repo: <repo>, main checkout <main checkout path>. Read
<main checkout path>/.for_bepy/finish-<date>/triage.md first (an absolute path: that folder is
gitignored, so your worktree does not have it): it has the settled decisions, the baseline failures
and which files other lanes own.

Your todos, in this order: <ids and titles>. Your files: <owned paths>. Everything else belongs to
another lane.

For each todo (the orchestrator already claimed it in the main checkout; a "no claim on record"
warning from complete-todo is expected, ignore it): build it, run the checks its files need, close
it with `~/.claude/tools/complete-todo.ps1 -Id <id> -Note "<what happened>"` BEFORE the commit, then
commit via /commit with `--todo <id>` so the archive move rides in the same commit and reaches
master on merge. A todo that advanced but did not finish is not archived: leave it open with the
reason in its Notes.

Joe is away. Never call ask_user_question. Decide a fork that has a defensible answer and record it
in the todo's `## Decided` block; park one with none in `## Open questions` and move on. A denied
tool call is a stop, not an obstacle to route around: park that todo.

A bug you find outside your files becomes a new todo (`**Origin:** ai`), not an edit.

Finish with one line: ids archived with shas, ids parked and why, the checks you ran.
```

A fix-lane sub (Phase 6) gets the same brief with "Your todos" replaced by "Your findings:
<numbers> in <main checkout path>/.for_bepy/finish-<date>/review-findings.md", with no claim,
`complete-todo` or `--todo` step. It commits each fix via /commit, sets that finding's Status line in
the file to `fixed <sha>` (or `filed <todo id>` for a residual it files as an `**Origin:** ai` todo),
and finishes with one line: finding numbers fixed with shas, numbers filed, the checks it ran.

## review-findings.md

```md
# /finish-todos <date> - independent review findings (orchestrator scratch)

Range: <START_SHA>..<HEAD>. Reviewed by /review-unpushed on <date>: <N> commits, <S> slices.

## Lane <area> (files: <paths>)

1. <sha> <file:line> - <what is wrong and why>. Fix: <one line>. Status: open | fixed <sha> | filed <todo id>
2. ...

## Per-commit verdicts

- <sha> <subject>: OK | NEEDS-IMPROVEMENT (<finding numbers>)
```
