---
name: portfolio-slide-images
description: Builds a Fiverr-gallery style slide deck (1600x1000 PNGs under 2 MB) per portfolio project from screenshots, with phone and browser frames, short captions and a stack slide. Use for "portfolio images", "slide deck for a Proxify/Upwork/Toptal portfolio entry", "gig gallery images".
---

# portfolio-slide-images

Turns raw screenshots into a cohesive deck per project: title slide, one idea per feature slide with a short caption, phones in CSS frames, desktop shots in a browser frame, an optional landing-page slide and a results/stack slide. Rendered from HTML in an isolated Playwright Chromium (never the user's browser).

## Files (all in this folder)

- `build-deck.mjs` renders a JSON spec to `<out>/NN-<slug>.png` (and keeps `<out>/_html/NN.html`).
- `check-sizes.py <deck-folder> [limit_kb]` lists sizes, quantizes any PNG over the limit (default 1900 KB, portfolio limit is 2 MB).
- `contact-sheet.py <slides-root> <out.html>` makes one contact sheet page for `show_preview` (base64 thumbnails, one section per project folder).

## Recipe

1. Gather raw shots per project first (real UI beats marketing mockups; never reuse one image across projects). Read each project's rules from the user (e.g. no admin screens, no code mode).
2. Write one spec per project (see below). Keep one theme per project: same palette, fonts, frames on every slide. Pick the product's own colours.
3. Build: `node build-deck.mjs spec.json`. Needs `playwright` resolvable: set `PLAYWRIGHT_DIR` to a folder with `node_modules/playwright` (otherwise the default install under job-hunt `.for_bepy/portfolio-candidates/_tools` is tried). Chromium is found under `%LOCALAPPDATA%/ms-playwright/chromium-*`.
4. Look at the result: build a montage (PIL) of each deck and read it back, fix crops and captions, rebuild. Do this at least once per deck.
5. `python check-sizes.py <deck>` must exit 0.
6. `python contact-sheet.py <slides-root> sheet.html`, then push the HTML with `show_preview`.
7. Never upload anywhere unless the user approves that deck.

## Spec

```json
{ "name": "Footer label", "out": "abs/output/dir", "width": 1600, "height": 1000,
  "theme": { "bg": "#0b0c12", "ink": "#f4f2ee", "muted": "#a9a39a", "accent": "#f47a2b",
             "glow": "rgba(244,122,43,.22)", "glow2": "rgba(244,122,43,.10)",
             "line": "rgba(255,255,255,.14)", "chip": "rgba(255,255,255,.05)", "scrim": "#0b0c12",
             "frame": "#17181f", "frameEdge": "rgba(255,255,255,.14)", "bar": "#1d1e27", "dots": "#3a3b47",
             "font": "...", "display": "...", "h1w": "800" },
  "slides": [ { "type": "...", "slug": "...", ... } ] }
```

Image values are a path (relative to the cwd or absolute) or `{ "src": path, "crop": [...] }`. `crop` is in fractions of the source: `[x, y, w]` fills the slot exactly (height derived), `[x, y, w, h]` is explicit. Crop to the interesting region: full-screen desktop shots are unreadable at slide size.

Slide types:

| type | fields | look |
|---|---|---|
| `title` | kicker, title, tagline, chips[], one of `phones[]`, `desktop`, `arts[]` | big name left, media right |
| `desktop` | kicker, caption, desktop, optional width/top/visH | caption top, browser frame below |
| `combo` | kicker, caption, desktop, phone | browser frame plus overlapping phone |
| `phone` | kicker, caption, points[], phone, optional phone2, flip | text beside a big phone |
| `phones` | kicker, caption, phones[] (2 or 3) | row of phones bleeding off the bottom |
| `art` / `arts` | kicker, caption, art / arts[], artHeight | already-framed or marketing panels shown as is, rounded |
| `full` | kicker, caption, image | full-bleed screenshot (landing page) with caption band |
| `stats` | kicker, caption, tiles[{big,label}], chips[] | results and stack |

## Rules

- Captions are short (under about 8 words), one idea per slide, no em dashes.
- Tiles, chips and captions state only facts backed by the CV, repo or product page; no invented numbers.
- Phone frames are drawn in CSS: pass the bare screen capture, not an image that already contains a device frame (use `art` for those).
- Placeholder images ("image unavailable") and faces of real people the owner has not cleared stay out or get flagged to the user.
- Footer carries the project name and `n / total`; `full` slides hide it.
