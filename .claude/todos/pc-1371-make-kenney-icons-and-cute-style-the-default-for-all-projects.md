<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
<!-- cleanup: last-checked 2026-11-21, complexity=HARD, worth=5, reconfirm-count=1, content-hash=e3b0c442 -->
<!-- duplicate-checked: hits only mention Phosphor in passing (pc-1048 stylesheet bug, pc-0969 mockup branch); none changes the default icon set -->
# Make Kenney's CC0 icons and "cute" style the default for Joe's apps, games and UI

**Type:** task
**Origin:** dev
**Summary:** Joe wants a standing precedent: every project (apps, games, UI in general) uses Kenney's cute CC0 icon packs and the chunky Kenney look by default, replacing the global "always Phosphor Icons" rule in `CLAUDE.md` (UI & visual changes section) and `code-style/` defaults.

## Why

Joe, 2026-11-14, asset-vault brainstorm, after seeing a mockup with Kenney icons swapped in for Phosphor: "going forward when we're done with this I would like to set a precedent that in all of our projects we always use these really cute icons and this cute style for our apps cuz I really like it, our apps and our games and UI in general and whatever". He said "when we're done with this", so it was filed here instead of edited from the project session.

## Context

- The icons ship in Joe's licensed kit at `C:\Users\tecno\Downloads\itch-kits\complete-kenney\Icons\` and, once imported, in his Asset Vault at `D:\AssetVault`. All read as `License: (Creative Commons Zero, CC0)` in each pack's `License.txt`.
- Useful packs: `Game Icons` + `Game Icons Expansion` (PNG 1x/2x, white/black/colored), `Board Game Icons` (PNG 64/128 px; its `Vector` SVGs are Flash exports with no viewBox and negative coords, so they do not work as CSS masks as-is), `Input Prompts` (keyboard/gamepad key glyphs, SVG + PNG) for shortcut hints.
- Pattern proven in the asset-vault mockup (`C:\Users\tecno\Desktop\Projects\asset-vault\.for_bepy\mockups\asset-vault-v4.html`, built by `C:\tmp\asset-vault-mockup\build4.js`): white PNGs applied as CSS `mask` so they take `currentColor`; hearts / broken heart for like / dislike; `Kenney Future.ttf` (CC0, `Other\Fonts`) for headings; buttons with a 3px bottom shadow.
- Gap to decide: Kenney packs lack some UI glyphs (folder, image, sparkle/AI, font). The global rule today forbids mixing two icon libraries and forbids custom inline SVG, so the new rule must say what fills a gap (substitute a Kenney glyph, draw one in Kenney style, or allow a fallback set).
- Touches: global `CLAUDE.md` "UI & visual changes" first bullet, possibly a new `code-style/kenney-ui.md`, and the `impeccable` / mockup skills if they default to Phosphor.

## Decided

- 2026-12-23 (Joe, /finish-todos card): adopt Kenney icons as the default now.

## Notes

- 2026-12-23: Joe approved the default switch. The icon-gap question above still needs a rule when the CLAUDE.md edit is written.
