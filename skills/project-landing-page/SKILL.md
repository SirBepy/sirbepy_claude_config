---
name: project-landing-page
description: Builds an Apple-style landing page at sirbepy.dev/<project>, screenshots first. Use for "landing page for X".
---

# project-landing-page

Input: a project repo (path or name). Output: `/<slug>/` in the site repo `C:\Users\tecno\Desktop\Projects\sirbepy.github.io`, plus a folder of reusable screenshots. Reference pages: `/conductor` and `/hubbub` (read `src/data/landingPages/conductor.js` and `hubbub.js` first, they are the template).

Never push or deploy. Commit in the site repo with `/commit`. GitHub Pages must not get a custom domain (CLAUDE.md of the site repo).

## 0. Method (from "Make Claude Design to Apple's Standard")

Used as method only, neither skill is installed. Before any code, write a short decisions list and keep it in the final report:

- **apple-look**: HIG spacing and rhythm (one idea per screen, generous vertical space), a hard type hierarchy (huge tight-tracked headline, calm sub, small eyebrow), 44px minimum controls, contrast checked, a point of view that is less generic than "dark gradient SaaS" (use the project's own brand colours as `theme.accent/accent2`).
- **apple-motion**: springs over fixed durations (`cubic-bezier(0.16,1,0.3,1)` for movement, a small overshoot for press release), respond on press (`:active` scales immediately), interruptible, no artificial delays, `prefers-reduced-motion` honoured.
- Review in What / Why / Fix form when critiquing screenshots. Also use the `impeccable` skill for critique passes and `design:ux-copy` for headline, CTA and microcopy rules (verdict first, plain verbs, no em dashes, no hype words).

## 1. Screenshots of the project itself (mandatory, always, first)

Take MANY photos before designing. Every main screen and state, desktop and phone where the project has both, crisp 2x, no popups, no debug banners, no real private data, no personal paths or names.

- Save the full-size originals to `C:\Users\tecno\Desktop\Projects\job-hunt\.for_bepy\project-shots\<project>\` (other decks reuse them). Keep the capture scripts in `...\project-shots\_tools\<project>\`.
- Reuse what is there before shooting again; names are descriptive (`home-dashboard.png`, `phone-chat.png`).
- Use invented data. Never ship real chats, tokens, emails, avatars or third-party artwork (the Conductor app's bundled game icons were replaced with invented avatars for this reason).
- Method per project type:
  - **Tauri/Vite SPA**: run the real SPA in plain Chromium with the invoke layer mocked (Conductor: `view-harness`, `VIEW_HARNESS_PORT=4421`, spec `_tools/conductor/conductor.shots.ts`, run `node node_modules/@playwright/test/cli.js test -c playwright.config.ts`). Hide skeleton chips and test banners with injected CSS, set `deviceScaleFactor: 2`.
  - **Web app with a live site**: drive the live site with the repo's own capture driver (Hubbub: a patched copy in `_tools/hubbub/capture.cjs` and `capture-actions.cjs`, plans as JSON, TV 3200x1800 and phone 1170x2532 per player). Avatars are picked by label ("fox", "frog", "unicorn", "robot").
  - **Mobile app**: `android-drive` skill or the phone transport mocked in the same harness.
- Gotchas learned: quiet chat mode hides assistant narration so a "markdown" shot comes out empty (do not shoot it); the phone transport lacks some desktop RPCs so a widget can render empty (hide it or skip that shot); shoot a state only after its animation has settled (a mid "GET READY" frame is useless); a title clipped under an overlay button disqualifies a shot; ignore the code-mode view of Conductor (Joe: least important).
- Look at every shot with Read. Reject empty placeholders, broken icons, skeletons, clipped titles.
- Convert the chosen ones to webp for the page (Pillow: desktop 2400 wide, phone 780x1688, quality about 82) into `public/images/<slug>/` in the site repo. Crop a shot when only part of it matters (question-card was cropped).

## 2. Facts to gather

- Name, one-sentence promise, who it is for, platforms, license. Read the repo README, package/Cargo manifest and release workflow. State only what you read.
- GitHub: `gh api repos/<owner>/<repo>`, `gh api "repos/<owner>/<repo>/commits?per_page=1&sha=<branch>" -i` (the `rel="last"` page number is the commit count), `gh api repos/<owner>/<repo>/releases`, `git log` for weekly commit counts (26 weeks) and the first commit date. Put these in the data file as a **snapshot** with `asOf`; the page swaps in live numbers at runtime.
- Download links: release asset name patterns (regex per platform) plus a fallback URL to `releases/latest`. A web project uses `href` items (Play now, Self-host) instead.
- Check the brand colours from the project's own CSS for `theme`.

## 3. Build in the site's own conventions

The site is Vite 5 vanilla JS, multi-page, deployed to GitHub Pages and a Cloudflare Worker serving `dist` (`wrangler.jsonc`, `worker/index.mjs`). Files per project:

1. `src/data/landingPages/<slug>.js` exporting the data object (shape: slug, name, theme, repo, branch, githubUrl, nav, cta, hero, stats, steps?, gamesIntro?, features, more, gallery, download, activity, footer). Copy `conductor.js` and edit.
2. `src/pages/<slug>.js`: imports `../styles/styles.css`, calls `renderLandingPage(document.querySelector("#app"), data)`.
3. `<slug>/index.html`: copy from `conductor/index.html`, change title, description, og tags (`og:image` is `https://sirbepy.dev/images/<slug>/og.png`).
4. Register the entry under `build.rollupOptions.input` in `vite.config.js`.
5. `public/images/<slug>/*.webp` and `og.png` (1200x630 shot of the hero).

Do not touch `src/components/LandingPage/` unless the shared design itself changes; every project page shares it. Icons are Phosphor (`ph ph-name`, installed as `@phosphor-icons/web`), never inline SVG. Colours come from CSS variables (`--lp-accent`, `--lp-accent-2`, site vars), never hardcoded. The landing pages use native scroll with `window.scrollTo`, not Locomotive (the site rule bans `scrollIntoView`).

### Page structure (in this order)

1. Sticky translucent nav (brand, 3 to 4 anchors, one CTA).
2. Hero: eyebrow, two-line headline (second line in the gradient), one-sentence sub, primary CTA + GitHub, one meta line (platforms), desktop shot peeking at the fold with a phone shot overlapping its corner.
3. Stats strip: commits, version or games, platforms, license. Live where possible.
4. Features, one per section, alternating layouts (`wide`, `split` with `flip`, `duo`, `phones`, `pair`). Eyebrow, headline, lede, 2 to 3 icon bullets, shot.
5. "More" card grid with Phosphor icons.
6. Gallery: horizontal scroll-snap rail plus a `<dialog>` lightbox, with a note that data is invented.
7. Downloads: one card per platform, the visitor's OS marked "For this device", asset names and sizes filled from the latest release.
8. Activity: total commits, last commit, first commit, 26-week bar chart, latest releases or commits, a "Live from GitHub" dot or "Snapshot from <date>" when the API fails. Cache API results in `sessionStorage` for 15 minutes (60 unauthenticated requests per hour is the limit; this persistence exists only to survive refreshes and page hops).
9. Footer with GitHub, releases, privacy, portfolio links.

Copy rules: headlines are claims, not labels; no filler, no "seamless/powerful/revolutionary"; every number comes from the repo or API.

## 4. Verify (isolated Playwright, never the dev's own browser)

Tooling: `...\project-shots\_tools\landing\shoot.cjs` (serves `dist` on a throwaway port inside the script, so no long-lived server is needed).

```
cd <site repo> ; npm run build ; npm test
cd ...\project-shots\_tools\landing
node shoot.cjs <site>\dist <slug> ..\..\_review --slices --landing "--og=<site>\public\images\<slug>"
node shoot.cjs <site>\dist <slug> ..\..\_review --offline        # fallback path
```

It shoots 1600, 1440, 820 and 390 (2x) widths, scrolls through to fire reveals, writes sliced review images and the horizontal overflow (must be 0) and console errors (must be none, apart from a 403 when GitHub's rate limit is spent; that exercises the fallback). `--landing` writes `project-shots/<slug>/landing.png`.

Look at every slice with Read and fix: empty placeholders, invisible button text (CSS reset specificity: keep link resets in `:where`), clipped phone shots, unreadable tiny screenshots (crop them), uneven gaps, left-aligned orphans on mobile. Tab through for focus rings; check reduced motion.

## 5. Deliverables

- Page committed in the site repo via `/commit` (unpushed), `npm run build` and `npm test` green.
- `project-shots/<project>/landing.png`: the 1600x900 hero, under 2 MB (it becomes a portfolio image).
- Show Joe both desktop and phone captures (`show_preview`, slug `landing-pages` in Conductor) and finish with a final-stamp question. Report the file list and the screenshot folder.
