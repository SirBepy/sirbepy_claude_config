---
name: portfolio-slide-images
description: Builds 1600x1000 gallery slide decks from screenshots. For Fiverr gig images and Proxify/Upwork/Toptal portfolios.
---

# portfolio-slide-images

Turns raw screenshots into a cohesive deck per project: title slide, one idea per feature slide with a short caption, phones in CSS frames, desktop shots in a browser frame, a Stack slide and a My part slide. Rendered from HTML in an isolated Playwright Chromium (never the user's browser).

## Files (all in this folder)

- `build-deck.mjs` renders a JSON spec to `<out>/NN-<slug>.png` (and keeps `<out>/_html/NN.html`).
- `check-sizes.py <deck-folder> [limit_kb]` lists sizes, quantizes any PNG over the limit (default 1900 KB, portfolio limit is 2 MB).
- `deck-preview.py <slides-root> <out-dir> [--decks a,b]` writes one single-column page per deck (`portfolio-slides-<deck>.html`, every slide full width, WebP inlined under the 2 MB preview cap) plus an index `portfolio-slides.html`. Push each with `preview/push_html.py <file> --slug portfolio-slides-<deck>`. Never show a thumbnail grid: the dev cannot enlarge a thumbnail in the panel.
- `all-slides.py <slides-root> <out.html> --decks slug=Name,...` writes one page with every slide of every deck, click to enlarge.
- `templates/make_specs.py <shots-dir> <out-dir>` is the starting spec (invented project; title, desktop, combo, phones, stack and stats slides). Copy it per job and fill in real facts.
- `test_build_deck.py` builds the template and checks the layout rules; it skips without Playwright.
- `contact-sheet.py <slides-root> <out.html>` is the old thumbnail grid, only for a quick overview.

## Where the decks go

Portfolio entries (Proxify, Upwork, Toptal) and gig galleries (Fiverr) use the same decks. Read the target platform's current image size and count limits before building. Layouts are tuned for 1600x1000, so another `width`/`height` needs a visual check of every slide.

## Recipe

1. Gather raw shots per project first (real UI beats marketing mockups; never reuse one image across projects). Read each project's rules from the user (e.g. no admin screens, no code mode).
2. Write one spec per project (start from `templates/make_specs.py`, fields below). Keep one cohesive theme per project: same palette, fonts, frames on every slide. Take the colours from the product itself (its app theme or icon), softened so loud brand colours do not sit on near-black; a product known for one colour (a blue fintech) shows it strongly. One colour scheme per deck: no per-slide colours (the dev: "nah, lets just do blue"). If the app has themes, capture its screenshots in the theme the slides use.
3. Build: `node build-deck.mjs spec.json`. Needs `playwright` resolvable: set `PLAYWRIGHT_DIR` to a folder with `node_modules/playwright` (otherwise the default install under job-hunt `.for_bepy/portfolio-candidates/_tools` is tried). Chromium is found under `%LOCALAPPDATA%/ms-playwright/chromium-*`.
4. Look at the result: build a montage (PIL) of each deck and read it back, fix crops and captions, rebuild. Do this at least once per deck.
5. `python check-sizes.py <deck>` must exit 0.
6. `python deck-preview.py <slides-root> <out-dir>`, then push every page and the index with `push_html.py` (slugs above).
7. Never upload anywhere unless the user approves that deck.

## Spec

```json
{ "name": "Brand label (top right)", "out": "abs/output/dir", "width": 1600, "height": 1000,
  "theme": { "bg": "#0b0c12", "ink": "#f4f2ee", "muted": "#a9a39a", "accent": "#f47a2b",
             "glow": "rgba(244,122,43,.22)", "glow2": "rgba(244,122,43,.10)",
             "line": "rgba(255,255,255,.14)", "chip": "rgba(255,255,255,.05)", "scrim": "#0b0c12",
             "frame": "#17181f", "frameEdge": "rgba(255,255,255,.14)", "bar": "#1d1e27", "dots": "#3a3b47",
             "font": "...", "display": "...", "h1w": "800" },
  "slides": [ { "type": "...", "slug": "...", ... } ] }
```

Image values are a path (relative to the cwd or absolute) or `{ "src": path, "crop": [...] }`. `crop` is in fractions of the source: `[x, y, w]` fills a desktop frame exactly (height derived; desktop frames only, phone and art slots need four numbers), `[x, y, w, h]` is explicit. Crop to the interesting region: full-screen desktop shots are unreadable at slide size.

Slide types:

| type | fields | look |
|---|---|---|
| `title` | icon, kicker (project type or industry), title, tagline (what the product is), one of `desktop` + `phone` (screen with a phone over its corner), `phones[]`, `desktop`, `arts[]` | icon and name side by side, media right |
| `desktop` | kicker, caption, desktop, optional width/ar | caption top, browser frame below |
| `combo` | kicker, caption, desktop, phone | browser frame plus overlapping phone |
| `phone` | kicker, caption, points[], phone, optional phone2, flip | text beside a big phone |
| `phones` | kicker, caption, phones[] (2 or 3) | centred row of phones, middle one taller, margin all round |
| `window` | kicker, caption, sub, desktop (crop to the real aspect) | text beside a narrow tall app window, for panels that are not 16:9 |
| `art` / `arts` | kicker, caption, art / arts[], artHeight | already-framed or marketing panels shown as is, rounded |
| `stats` | kicker, caption, tiles[{big,label}], bullets[], chips[] | one centred block, used for the My part slide (bullets + number tiles) |
| `stack` | kicker, caption, groups[{name, items[{tool, use}]}] (the build fails when they do not fit), style `columns` (default), `rows` or `flow`, links[] (flow only) | tools grouped by part of the product in open columns (no card boxes), each with a plain "what it does here" line |

## Rules

- No Usage/limits slide: the dev said it looks ugly (2026-12-02). Do not use transparent marketing mockups that already crop phones at the bottom; if a mockup is wanted pick one with whole phones and crop away its footer text.
- Side-text layouts (`phone`, `art`, `window`) centre the text and media as one group with a fixed 90 px gap, so the picture never floats far from its text.
- Every deck ends with a Stack slide and a My part slide (facts from the CV and the project repo only). Group the Stack slide by part (web, mobile, backend, delivery) so one framework never reads as the whole product, mark parts another team built, and give every tool a short "used for" line a non-developer understands. `columns` is the default style (the dev: the cards are not necessary); `rows` and `flow` exist for comparing alternatives. No landing-page slides: the old `full` type is gone.
- The title slide shows the project's real icon (from its repo or site) beside the name (the dev picked this position on 2026-12-03) and says what kind of project it is ("iGaming", "Party game platform"), never what the owner did on it; that goes on My part. No chips: word platforms and selling points into the tagline.
- The title slide ALWAYS shows desktop and phone together when the product has both views (the dev, 2026-12-03); phones only for a mobile-only app.
- Leave out features that exist only for testing or as templates (a template or test game does not count as a game).
- Never print a zero as a selling point ("0 installs"): say what it gives ("Nothing to install, plays in any browser").
- Avoid insider labels a stranger cannot parse ("Phone remote"): say what the user can do.
- Nothing touches an edge. The builder keeps a safe margin (80 px sides, 64 px bottom), measures the header first and fits the media into the space below it, centred. Never bleed a phone off the bottom; if a crop is wanted, crop the source image deliberately by a clear amount.
- Desktop frames are 16:9 (override with `ar`), never a super-wide strip. A tall app panel goes in `window`, not stretched into a desktop frame.
- No page number and no footer band. The project name is a faint label top right (hidden on the title slide). The browser frame has a thin top bar.
- Do not leave a gap between header and content: stats slides are one vertically centred block, other layouts centre their media in the space under the header. Short one-line captions are fine because of that.
- A title slide with a single image (creator, hero mockup) centres it vertically in the right half.
- Drop shots the owner does not recognise or that are marketing filler; replace them or cut the slide.
- Captions are short (under about 8 words), one idea per slide, no em dashes.
- Tiles, chips and captions state only facts backed by the CV, repo or product page; no invented numbers.
- Phone frames are drawn in CSS: pass the bare screen capture, not an image that already contains a device frame (use `art` for those). A capture without its own status bar takes `{ "src": path, "status": "#hex of its header" }`, otherwise the camera island covers the app header.
- Placeholder images ("image unavailable") and faces of real people the owner has not cleared stay out or get flagged to the user.
- `stats` takes `tiles` and `bullets` (two columns) and `chips`; any of them may be omitted.
- The title slide shows the product's most recognisable feature, and its desktop and phone shots come from the same moment (the same game round, the same screen).
- Capture shots in an isolated browser or app instance with invented or demo data and working icons; never drive or change the owner's own running app. A web app that mounts content in a cross-origin iframe needs site isolation switched off, or it paints at 1x in a 2x shot.
- When the owner asks for design alternatives (stack layout, logo position), render real slides, stacked full width and labelled or behind a dropdown, and apply the clearest one meanwhile.
