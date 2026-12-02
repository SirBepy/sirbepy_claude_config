---
name: portfolio-slide-images
description: Builds a Fiverr-gallery style slide deck (1600x1000 PNGs under 2 MB) per portfolio project from screenshots, with phone and browser frames, short captions and a stack slide. Use for "portfolio images", "slide deck for a Proxify/Upwork/Toptal portfolio entry", "gig gallery images".
---

# portfolio-slide-images

Turns raw screenshots into a cohesive deck per project: title slide, one idea per feature slide with a short caption, phones in CSS frames, desktop shots in a browser frame, an optional landing-page slide and a results/stack slide. Rendered from HTML in an isolated Playwright Chromium (never the user's browser).

## Files (all in this folder)

- `build-deck.mjs` renders a JSON spec to `<out>/NN-<slug>.png` (and keeps `<out>/_html/NN.html`).
- `check-sizes.py <deck-folder> [limit_kb]` lists sizes, quantizes any PNG over the limit (default 1900 KB, portfolio limit is 2 MB).
- `deck-preview.py <slides-root> <out-dir> [--decks a,b]` writes one single-column page per deck (`portfolio-slides-<deck>.html`, every slide full width, WebP inlined under the 2 MB preview cap) plus an index `portfolio-slides.html`. Push each with `preview/push_html.py <file> --slug portfolio-slides-<deck>`. Never show a thumbnail grid: Joe cannot enlarge a thumbnail in the panel.
- `contact-sheet.py <slides-root> <out.html>` is the old thumbnail grid, only for a quick overview.

## Recipe

1. Gather raw shots per project first (real UI beats marketing mockups; never reuse one image across projects). Read each project's rules from the user (e.g. no admin screens, no code mode).
2. Write one spec per project (see below). Keep one cohesive theme per project: same palette, fonts, frames on every slide. Default to a fresh, soft palette (deep slate/indigo/navy or warm cream backgrounds with one saturated accent) rather than the product's loud brand colours: Joe found brand orange/lime on near-black ugly (2026-12-02). A slide may carry its own `theme` object that overrides the deck theme (per-slide accent and tint) for a variant comparison; the default stays one scheme per deck.
3. Build: `node build-deck.mjs spec.json`. Needs `playwright` resolvable: set `PLAYWRIGHT_DIR` to a folder with `node_modules/playwright` (otherwise the default install under job-hunt `.for_bepy/portfolio-candidates/_tools` is tried). Chromium is found under `%LOCALAPPDATA%/ms-playwright/chromium-*`.
4. Look at the result: build a montage (PIL) of each deck and read it back, fix crops and captions, rebuild. Do this at least once per deck.
5. `python check-sizes.py <deck>` must exit 0.
6. `python deck-preview.py <slides-root> <out-dir>`, then push every page and the index with `push_html.py` (slugs above).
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
| `phones` | kicker, caption, phones[] (2 or 3) | centred row of phones, middle one taller, margin all round |
| `window` | kicker, caption, sub, desktop (crop to the real aspect) | text beside a narrow tall app window, for panels that are not 16:9 |
| `art` / `arts` | kicker, caption, art / arts[], artHeight | already-framed or marketing panels shown as is, rounded |
| `stats` | kicker, caption, tiles[{big,label}], bullets[], chips[] | one centred block: use twice per deck, a Stack slide (tech tiles + chips) and a My part slide (bullets + number tiles) |

## Rules

- No Usage/limits slide: Joe said it looks ugly (2026-12-02). Do not use transparent marketing mockups that already crop phones at the bottom; if a mockup is wanted pick one with whole phones and crop away its footer text.
- Side-text layouts (`phone`, `art`, `window`) centre the text and media as one group with a fixed 90 px gap, so the picture never floats far from its text.
- Every deck ends with a Stack slide and a My part slide (facts from the CV only). No landing-page slides: the slides look better than a page screenshot, and the old `full` type is gone.
- Nothing touches an edge. The builder keeps a safe margin (80 px sides, 64 px bottom), measures the header first and fits the media into the space below it, centred. Never bleed a phone off the bottom; if a crop is wanted, crop the source image deliberately by a clear amount.
- Desktop frames are 16:9 (override with `ar`), never a super-wide strip. A tall app panel goes in `window`, not stretched into a desktop frame.
- No page number and no footer band. The project name is a faint label top left (hidden on the title slide).
- Do not leave a gap between header and content: stats slides are one vertically centred block, other layouts centre their media in the space under the header. Short one-line captions are fine because of that.
- A title slide with a single image (creator, hero mockup) centres it vertically in the right half.
- Drop shots the owner does not recognise or that are marketing filler; replace them or cut the slide.
- Captions are short (under about 8 words), one idea per slide, no em dashes.
- Tiles, chips and captions state only facts backed by the CV, repo or product page; no invented numbers.
- Phone frames are drawn in CSS: pass the bare screen capture, not an image that already contains a device frame (use `art` for those).
- Placeholder images ("image unavailable") and faces of real people the owner has not cleared stay out or get flagged to the user.
- `stats` takes `tiles` and `bullets` (two columns) and `chips`; any of them may be omitted.
