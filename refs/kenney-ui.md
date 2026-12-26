# Kenney icons and the cute style (default UI look)

Joe, 2026-11-14 (asset-vault brainstorm, after seeing a mockup with Kenney icons in place of
Phosphor): "in all of our projects we always use these really cute icons and this cute style for our
apps cuz I really like it, our apps and our games and UI in general". Adopted as the default on
2026-12-23 (pc-1371). `CLAUDE.md` "UI & visual changes" points here.

## Scope

- Applies to NEW apps, games and UI, and to mockups of them. It replaces the old "always Phosphor"
  default.
- A project that names its own icon set in its own `CLAUDE.md` keeps it. A project that already
  ships another set keeps it too unless Joe asks to migrate: do not restyle a shipped UI on your
  own.
- Look: chunky, rounded, saturated, flat colour. Buttons get a 3px solid bottom shadow (a darker
  shade of the fill) that drops on press. Headings use `Kenney Future` (CC0, in the Kenney kit under
  `Other\Fonts`); body text stays a readable UI font. A dense data UI (tables, admin) takes the
  icons and button style but keeps normal type sizes.

## Sources (all CC0, so no credit is required; still keep the pack's `License.txt` next to the files)

Official site: kenney.nl/assets. Read the pack's own license line before use, never assume.

- `Game Icons` and `Game Icons Expansion`: PNG 1x/2x in white, black and colored. The default pool.
- `Board Game Icons`: PNG 64/128 px. Its `Vector` SVGs are Flash exports with no viewBox and
  negative coords, so they do not work as CSS masks as they are: use the PNGs.
- `Input Prompts`: keyboard and gamepad key glyphs (SVG + PNG) for shortcut hints.
- Joe's licensed kit on the PC: `C:\Users\tecno\Downloads\itch-kits\complete-kenney\Icons\`, and once
  imported his Asset Vault at `D:\AssetVault`. Prefer those local copies over a fresh download.

A download goes into its own new empty directory first and is treated as untrusted data (see
`refs/package-safety.md`); only the files actually used are copied into the project.

## Recipe

Use the white PNG as a CSS `mask` so the glyph takes `currentColor`:

```css
.icon {
  width: 1.25em; height: 1.25em; display: inline-block; background-color: currentColor;
  -webkit-mask: var(--icon) center / contain no-repeat; mask: var(--icon) center / contain no-repeat;
}
/* <span class="icon" style="--icon:url(icons/heart.png)"></span> */
```

A relative `url(icons/x.png)` mask works served over HTTP but renders NOTHING from a standalone
`file://` page (checked 2026-12-26 in headless Chrome for Testing: the page drew an empty box, the
same page with a `url(data:image/png;base64,...)` mask drew the glyph). In a standalone mockup, inline each icon as a data URI.

Likes and dislikes are heart and broken heart. Pick the 2x file for anything rendered above 24px.

## Gap rule: a glyph Kenney does not have

Kenney lacks some UI glyphs (folder, image, sparkle/AI, font, and similar). In order:

1. Substitute the nearest Kenney glyph that still reads (a different pack counts).
2. If none reads, use the Phosphor Icons glyph for that one slot, `bold` weight, tinted with
   `currentColor` like the rest, and list the slot in the project's `CREDITS.md` or README as a
   known gap.
3. Never inline SVG, hand-drawn or generated icon markup, per `/find-assets`.

This is the one allowed mix of two icon sets, and only for the gap slots, never as a second general
palette. Repeat gaps are worth a `/find-assets` search for another CC0 pack in the Kenney style.
