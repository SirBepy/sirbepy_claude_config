<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
<!-- duplicate-checked: grepped the backlog for GATE_CHAT_PROMPT_RE and gate sub /test; only done/pc-1321, which added the gate sub hand-off and did not cover push-gate mark's gate detection -->
# push-gate mark does not recognise a Conductor gate sub as a gate chat

**Type:** skill-improvement
**Origin:** ai
**Summary:** A Conductor gate sub can mark the push gate without being asked to load /test, as push.md says.

## Goal

`hooks/push-gate.py mark` treats a gate sub the same as a gate chat.

## Context

2026-12-02, zng-app gate sub: `mark` refused with "This session never loaded /test since the last push", though `skills/commit/push.md` says "a gate chat is not asked for /test". `GATE_CHAT_PROMPT_RE` in `hooks/push-gate.py` is `Push pipeline.{0,200}step 2`. The gate sub's first message said "Run the push pipeline in /commit's Push pipeline section" and had no "step 2", so the cost was a refused mark plus a /test skill load.

## Approach

Detect the gate sub from something its prompt always carries (read how the first message of a `gate: true` sub is built in `skills/gate-chat/SKILL.md` and in a real transcript), or have the gate-chat prompt always include the phrase the regex wants. Add a `test_*` case with a gate sub's first message that fails today.

## Acceptance

`python ci/run_all.py` passes and the new case shows a gate sub is not asked for /test.

## Notes

- 2026-12-23: GATE_CHAT_PROMPT_RE also accepts the pipeline named by 'section' or a first message calling itself the gate chat/sub, the first prompt may be text blocks, and skills/gate-chat/SKILL.md step 2 now words the instruction exactly 'Run /commit's Push pipeline from step 2'; hooks/test_push_gate.py cases red-checked.
