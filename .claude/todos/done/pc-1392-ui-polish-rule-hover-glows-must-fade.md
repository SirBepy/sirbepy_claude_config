<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
<!-- duplicate-checked: no live or done todo covers a glow or shadow transition rule. -->
# pc-1392 - UI polish bar: a hover glow must fade, never pop

**Type:** skill-improvement
**Origin:** ai
**Created:** 2026-12-02
**Summary:** Add one rule to the global UI polish bar so builders stop shipping hover glows that appear suddenly instead of fading in.

## Why

Joe, 2026-12-02, on the sirbepy.dev landing page chart: "this ugly hover animatino which is the glow blur around the element doesnt fade in, it suddenly appears... can we fix that? its a issue i noticed ai making in the past too".

## Goal

`refs/ui-polish.md` and its paste-in checklist say how to build a hover glow that fades, so the rule reaches every UI brief.

## Context

- Only `skills/project-landing-page/SKILL.md` carries the rule today ("Glows fade, they never pop"), so other UI work does not get it.
- The incident: a chart bar transitioned `filter` from `brightness(1)` to `brightness(1.18) drop-shadow(...)`. Sampling painted pixels beside the bar showed it darker during the whole transition, then a jump to the full glow.
- The fix that worked: a separate layer (`::before`) with a static `box-shadow`, transitioning only `opacity`. Measured on painted pixels with animations slowed through CDP, which showed in-between frames; computed styles alone had not shown the fault.

## Approach

Add one item under "Motion" in `refs/ui-polish.md` and one line to its checklist: a glow or shadow appears by fading its own layer's opacity; never transition a `filter: drop-shadow()` or a shadow in from `none`. Keep it within the instruction budget check.

## Acceptance

- `refs/ui-polish.md` states the rule in the Motion list and the paste-in checklist.
- `python ci/check_instruction_budget.py` still passes.
