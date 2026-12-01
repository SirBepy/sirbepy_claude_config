---
name: project-landing-page
description: Builds an Apple-style landing page at sirbepy.dev/<project>, screenshots first. Use for "landing page for X".
---

# project-landing-page

Input: a project repo (path or name). Output: `/<slug>/` in the site repo `C:\Users\tecno\Desktop\Projects\sirbepy.github.io`, plus a folder of reusable screenshots. Reference pages: `/conductor` and `/hubbub`. The data shape is documented in `src/data/landingPages/_template.js` (copy it, fill it in); every page follows that one structure, so a new project is data plus screenshots, not new components.

Never push or deploy. Commit in the site repo with `/commit`. GitHub Pages must not get a custom domain (CLAUDE.md of the site repo).

## 0. Method (from "Make Claude Design to Apple's Standard")

Used as method only, neither skill is installed. Before any code, write a short decisions list and keep it in the final report:

- **apple-look**: HIG spacing and rhythm (one idea per screen, generous vertical space), a hard type hierarchy (huge tight-tracked headline, calm sub, small eyebrow), 44px minimum controls, contrast checked, a point of view less generic than "dark gradient SaaS".
- **apple-motion**: springs over fixed durations (`cubic-bezier(0.16,1,0.3,1)`), respond on press, interruptible, no artificial delays, `prefers-reduced-motion` honoured.
- Critique screenshots in What / Why / Fix form. Use `impeccable` for critique passes and `design:ux-copy` for headline, CTA and microcopy rules (verdict first, plain verbs, no em dashes, no hype words).

### Joe's taste rules (rounds 1 to 3 on /conductor and /hubbub)

- **Short beats complete.** Few sections, a sentence of body per feature. Cut anything he would not read.
- **No stat strip**, no "three icons with explanations" rows, no repeated eyebrow + headline, at most one bullet per feature.
- **No gallery section and no closing "Take the ..." section.** The nav's CTA button is always visible, so a closing band is noise. Extra shots of a feature go in its `extra` list and open in that section's lightbox.
- **Downloads live on their own page** (`/<slug>/download/`) with the latest releases. The download page also shows the **activity** section. The main page only has CTAs pointing there.
- **Keep**: the activity section, the cards/duo section, the "your phone is the remote" section.
- **No glow on images, no cursor spotlight.** Screenshots only get a soft drop shadow. The only glow is the ambient background, which brightens slightly near the pointer.
- **Hero shot is a faint backdrop behind the headline** (opacity about 0.17, masked), never a framed image under it.
- **Colour comes from the app icon** (`theme.accent/accent2`): Conductor orange, Hubbub green. The screenshots use the app's own theme (Conductor: Gruvbox, "barely orange"), set in the harness, not in CSS.
- **Never show landscape or horizontal phone mockups** unless the app is primarily horizontal. Phone shots are always portrait in the portrait frame; a TV or desktop shot is a monitor.
- **Remove test material.** A game or feature that was only a test never appears, including in screenshots that list it.
- **Joe prefers one question per decision**, or a sub-chat per item, over one big card.

## 1. Screenshots of the project itself (mandatory, always, first)

Take MANY photos before designing: every main screen and state, desktop and phone where the project has both, crisp 2x, no popups, no debug banners, no real private data, no personal paths or names.

- Originals go to `C:\Users\tecno\Desktop\Projects\job-hunt\.for_bepy\project-shots\<project>\` (other decks reuse them). Capture scripts and seeds live in `...\project-shots\_tools\<project>\` with a README. **Shots are deterministic and script-driven**: never hand-capture, never composite or stitch; if a shot looks bad, change the harness (hide the widget, change the viewport) and rerun.
- **Only two image formats exist**: desktop 16:9 (1600x900 at 2x = 2400x1350 on the page) and phone 390x844 at 2x (780x1688). `_tools/landing/to_webp.py` aborts on any other ratio, so a stray format cannot reach the site. Do not crop.
- Use invented data and keep it (Conductor's seed is in `_tools/conductor/conductor.shots.ts`). Never ship real chats, tokens, emails or third-party artwork.
- Set the app's theme in the harness (Conductor: `get_settings` mock returns `{ theme: "gruvbox" }`), so the shots match the page colours.
- Method per project type:
  - **Tauri/Vite SPA**: run the real SPA in plain Chromium with the invoke layer mocked (Conductor: `VIEW_HARNESS_PORT=4421`, `node node_modules/@playwright/test/cli.js test -c playwright.config.ts` in `_tools/conductor`). Every mock chat must be a "main chat" so each shows its project icon.
  - **Web app with a live site**: drive the live site with the repo's own capture driver (Hubbub: `_tools/hubbub/capture.cjs` plans, TV 3200x1800 and phone 1170x2532 per player, results in `hubbub/_extra/`).
  - **Mobile app**: `android-drive` skill or the phone transport mocked in the same harness.
- Gotchas: quiet chat mode hides assistant narration; the phone transport lacks some desktop RPCs; shoot a state only after its animation has settled; a title clipped under an overlay disqualifies a shot; ignore Conductor's code-mode view.
- Look at every shot with Read. Reject empty placeholders, broken icons, skeletons, clipped titles and charts that look bad at landing size (hide them in the harness).
- **One command rebuilds the images**: `python _tools/landing/refresh.py <slug> <site root>` runs the harness when `_tools/<slug>/playwright.config.ts` exists, reads which images the data file names and converts exactly those into `public/images/<slug>/`. Hubbub-style projects run their capture plans first and pass `--no-shoot`.

### Phone screenshots: Play Store quality (always)

A phone shot sits in a realistic Android frame (`device()` in `LandingPage.js`): a thin bezel, rounded screen corners, a status bar (clock, wifi, signal, battery, punch hole) above the app, and a small, quiet gesture pill below. The frame has real thickness (3D slabs behind it) and sways at idle. Capture the phone UI without OS chrome and let the frame add it. Check the smallest instance (a phone next to a TV) for a clipped clock.

## 2. Facts to gather

- Name, one-sentence promise, who it is for, platforms, license from the README, manifest and release workflow. State only what you read.
- GitHub: `gh api repos/<owner>/<repo>`, `gh api "repos/<owner>/<repo>/commits?per_page=1&sha=<branch>" -i` (the `rel="last"` page number is the commit count), `gh api repos/<owner>/<repo>/releases`, `git log` for 26 weekly commit counts and the first commit date. Put these in the data file as a snapshot with `asOf`; the page swaps in live numbers at runtime.
- Download links: release asset regex per platform plus a `releases/latest` fallback. A web project's CTA is "Play now".
- **Brand icon**: the project's real app icon, copied to `public/images/<slug>/favicon.png` (192 px), `favicon.ico`, and `favicon.svg` when one exists. The nav brand, tab icon and apple-touch-icon use it.

## 3. Build in the site's own conventions

Vite 5 vanilla JS, multi-page, GitHub Pages plus a Cloudflare Worker serving `dist`. Per project:

1. `src/data/landingPages/<slug>.js`, copied from `_template.js`.
2. `src/pages/<slug>.js`: imports `../styles/styles.css`, calls `renderLandingPage(document.querySelector("#app"), data)`.
3. `<slug>/index.html`: copy `conductor/index.html`; change title, description, og tags (`og:image` = `https://sirbepy.dev/images/<slug>/og.png`) and the icon links. Keep `<meta name="color-scheme" content="dark">` and `<meta name="darkreader-lock">`.
4. With downloads: `<slug>/download/index.html` plus `src/pages/<slug>-download.js` calling `renderDownloadPage(root, {...data, homeHref, nav, cta})`.
5. Register every entry under `build.rollupOptions.input` in `vite.config.js`.
6. `public/images/<slug>/*.webp`, icons and `og.png` (1200x630).

Do not touch `src/components/LandingPage/` unless the shared design itself changes. Icons are Phosphor (`ph ph-name`), never inline SVG. Colours come from `--lp-accent` and `--lp-accent-2`. Native scroll with a computed offset, never Locomotive or `scrollIntoView`.

### Page structure (this order)

1. Ambient background: drifting blobs plus a canvas of dots and hairlines that is always moving and brightens near the pointer (skipped under reduced motion).
2. Sticky nav: brand icon + name, 3 to 4 anchors, one CTA.
3. Hero: eyebrow that does not repeat the headline, two-line headline (second line in the gradient), one-sentence sub, primary CTA + GitHub, one meta line, the faint hero shot behind the text, then the **marquee**.
4. **Marquee**: 8 to 12 feature cards, left-aligned text, slow (about 26 px/s) conveyor moving left. Hover eases it to a stop (exponential, about 0.4 s) and opens a popover with the card's `more` text and an optional screenshot; click pins the popover; the track drags with the pointer and flicks with inertia. Under reduced motion or without JS the cards wrap.
5. Features, one per section, alternating layouts (`wide`, `split` + `flip`, `duo`, `phones`, `pair`). Desktop shots render in a **3D monitor** (square edges, stand, thickness) and phones in the 3D Android frame.
6. Optional `build` section for a project others extend (code sample in a window frame).
7. Activity: commits total, time since last commit (mind descenders on `background-clip: text`), 26-week bars, "Live from GitHub" or snapshot date, results cached in `sessionStorage` for 15 minutes.
8. Footer: a project card of arrow rows (Source, Releases, Privacy, Play) beside "Made by Josip Mužić" in a big gradient name with GitHub, YouTube, LinkedIn and Portfolio pills, under an oversized faded wordmark. Shared via `footer.js`; a page only adds `footer.links`.

### Interaction (all respects `prefers-reduced-motion`; pointer effects only on a fine pointer)

- **Tilt**: `.lp-tilt` is a stationary hit target and only the inner `.lp-tilt-body` rotates, so there is no jitter when the pointer leaves and no corner overflow. Never put the rotation on the element that receives the pointer.
- **Lightbox**: clicking any shot opens a `<dialog>` with arrows, keyboard, swipe, counter and the section's eyebrow, headline and lede below. It cycles through that section's shots (`media` plus `extra`), phones in the device frame.
- **Popover** (`data-pop`): hover (150 ms delay), focus, click to pin, Escape and scroll close. Used by marquee cards and bullets with `more`.
- **Buttons**: lift 2px and show a rainbow conic-gradient border ring on hover and focus-visible (`@property --lp-angle`).
- Sections reveal when scrolled into view and un-reveal when scrolled out, so the motion replays. Animate transform and opacity only.

Copy rules: headlines are claims, not labels; no filler, no "seamless/powerful/revolutionary"; every number comes from the repo or API; no em dashes.

## 4. Verify (isolated Playwright, never the dev's own browser)

```
cd <site repo> ; npm run build ; npm test
cd ...\project-shots\_tools\landing
node shoot.cjs <site>\dist <slug> ..\..\_review --views --landing "--og=<site>\public\images\<slug>"
node shoot.cjs <site>\dist <slug>/download ..\..\_review --views
node interact.cjs <site>\dist <slug> ..\..\_review\interact
```

`shoot.cjs` shoots 1600, 1440, 820 and 390 (2x), prints horizontal overflow (must be 0) and console errors (none, apart from a 403 when GitHub's rate limit is spent). `--views` takes viewport shots while really scrolling (use these; full-page captures freeze scroll-driven motion and show blank reveals). `--landing` writes `project-shots/<slug>/landing.png` (1600x900, under 2 MB). `interact.cjs` checks the marquee moves, stops on hover and drags, the popovers, lightbox navigation, tilt reset, button ring, canvas animation and console errors, and saves screenshots of each.

Look at every view with Read and fix: empty placeholders, invisible button text (keep link resets in `:where`), clipped phone shots, unreadable tiny screenshots, uneven gaps, orphans on mobile, clipped descenders. Tab through for focus rings.

## 5. Keep it fresh

Screenshots go stale when the app UI changes. On every `/release` of a project with a landing page, check whether it touches a screen shown on the page and **ask Joe** whether to update. If yes: `refresh.py`, rebuild, shoot, commit in the site repo. (Wiring this into `/release` and a project todo is not done yet.)

## 6. Deliverables

- Page committed in the site repo via `/commit` (unpushed), `npm run build` and `npm test` green.
- `project-shots/<project>/landing.png`: the 1600x900 hero, under 2 MB (it becomes a portfolio image).
- Show Joe desktop and phone captures (`show_preview`, slug `landing-pages`) and finish with a final-stamp question. Report the file list and the screenshot folder.
