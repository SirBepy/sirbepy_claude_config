<!-- Claim before executing: .claude/todos/.claims/ per close/ai-todos-format.md -->
<!-- cleanup: last-checked 2026-11-21, complexity=EASY, worth=6, reconfirm-count=1, content-hash=678e3661 -->
<!-- duplicate-checked: new API in the Conductor preview panel, no existing todo covers the skill text -->
# /preview skill mentions the page state API

**Type:** skill-improvement
**Origin:** dev
**Summary:** The /preview skill should tell Claude that a pushed page can save and restore its own state (slide, tab) so the panel and pop-out window keep Joe's place.

## Why

Joe, 2026-11-10 ("Chat as dashboard" chat): previews should remember where he got to in a presentation, including across a pop-out window.

## Goal

Pages built through `skills/preview/SKILL.md` for the Conductor panel use `ccPreview.state` when they have a position worth keeping.

## Context

Conductor commit 3b17d902 (claude_usage_in_taskbar) injects `window.ccPreview.state.save(value)` and `window.ccPreview.state.onRestore(fn)` into panel documents. The daemon stores the value per preview (`PreviewSnapshot.view_state.page`, under 64KB of JSON), shares it across the docked panel, the pop-out window and the phone, and keeps it when the same slug is re-pushed. Shared-mockup controls persist on their own. The API is absent from the inline chat card document, so a page must tolerate `window.ccPreview` being undefined.

## Approach

Add a short section to `skills/preview/SKILL.md`: when to call save (every slide or tab change), the one-time `onRestore` at load, guard with `window.ccPreview &&`, restore must not call save. Pairs with the Conductor todo pc-1676 that adds the same text to the in-app chat prompt.

## Acceptance

- The skill shows a ten-line slide-deck example using both calls.
- `python ci/check_skill_frontmatter.py` and `python ci/check_instruction_budget.py` pass.

## Notes

- Done: skills/preview/SKILL.md section 'Keeping Joe place (ccPreview.state)' with a slide example.
