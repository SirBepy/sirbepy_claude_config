<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
<!-- duplicate-checked: hits are about gate prompts, cherry-pick markers and Sentry; none is about folding commits before a push -->
# Push gate folds follow-up commits of the same ticket before pushing

**Type:** task
**Origin:** dev
**Summary:** Joe unhappy that sc-56941 shipped as 3 commits, one only comments.

## Goal
Before a push, unpushed follow-up commits of one ticket (comment fixes, review fixes) are folded into their feature commit.

## Context
2026-12-08, zng-admin: 4a832a4 (feature), 435b5e6 (small fix), 26949e6 (comments only) were all pushed. Joe: "that should have been folded".

## Approach
Add a step to `skills/commit/push.md` before the gate: list `@{u}..HEAD`, fold same-ticket follow-ups with `/commit fold`.


## Notes

- Done: push.md step 1e and Fold same-ticket follow-ups section, fold.md pointer, pipeline-order test.