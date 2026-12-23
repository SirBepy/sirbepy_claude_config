<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
<!-- duplicate-checked -->
# /gate-chat does not pass the pushed job's feature to the gate sub

**Type:** skill-improvement
**Origin:** ai
**Summary:** A push gate started by /gate-chat shows on the same Plan line as the job it pushes.

## Goal
In Subchats mode, the gate spawned by `/gate-chat` carries the `feature` label of the job it pushes.

## Context
`skills/gate-chat/SKILL.md` step 2 lists the spawn arguments (`cwd`, `name`, `model`, `effort`, `gate: true`) and never names `feature`. Claude Conductor commit e4a92e29 (2026-12-05, branch sub/ec6848a7, merged to master by the app) makes a gate keep the `feature` it is given, or inherit the one shared by every sub named in `after`. A gate spawned with neither still gets its own Plan line.

## Approach
In `skills/gate-chat/SKILL.md` step 2, say: with `gate: true`, pass `feature` with the exact words used on the subs of the job being pushed; leave it out when the push covers several jobs or none has a label.

## Acceptance
- The skill's step 2 names `feature` for gate spawns.
- The skill's tests and `python ci/run_all.py` checks that read it still pass.

## Notes

- 2026-12-23: skills/gate-chat/SKILL.md step 2 passes feature for gate: true spawns; check added to skills/release/test_pipeline_order.py, red-checked.
