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

### Joe's taste rules (learned from round 2 on /conductor and /hubbub)

- **Short beats complete.** One page, few sections, a sentence of body per feature at most. He skips text; "trying too hard" is the failure. Cut anything he would not read.
- **No stat strip** (commit count, version, platforms, licence mean nothing to a visitor; the licence is on GitHub). Platforms appear once, in the hero meta line.
- **No "three icons with explanations" rows**, no repeated eyebrow + headline saying the same thing. Max one bullet per feature, usually none.
- **Downloads live on their own page** (`/<slug>/download/`), together with the latest releases. The main page only has CTAs pointing there.
- **Keep**: the activity section (total commits, time since last commit, weekly bar chart), the cards/duo section, the "Your phone is the remote" section (in a real Android frame).
- **Remove test material.** A game or feature that was only a test (Hubbub's Tap Race) never appears, including in screenshots that list it (a lobby shot listing it is dropped, not shown).

## 1. Screenshots of the project itself (mandatory, always, first)

Take MANY photos before designing. Every main screen and state, desktop and phone where the project has both, crisp 2x, no popups, no debug banners, no real private data, no personal paths or names.

- Save the full-size originals to `C:\Users\tecno\Desktop\Projects\job-hunt\.for_bepy\project-shots\<project>\` (other decks reuse them). Keep the capture scripts in `...\project-shots\_tools\<project>\`.
- Reuse what is there before shooting again; names are descriptive (`home-dashboard.png`, `phone-chat.png`).
- Use invented data. Never ship real chats, tokens, emails, avatars or third-party artwork. **The invented data is kept, not regenerated:** Conductor's seed (the Aurora, Lumen, Ferry, Orbit, Tidepool and Kestrel projects, their project icons, the Personal and Work accounts, the schedule) lives in `_tools/conductor/conductor.shots.ts`; see `_tools/conductor/README.md`. A new project gets the same treatment: put its seed next to its capture script and document it in a README there.
- Method per project type:
  - **Tauri/Vite SPA**: run the real SPA in plain Chromium with the invoke layer mocked (Conductor: `view-harness`, `VIEW_HARNESS_PORT=4421`, spec `_tools/conductor/conductor.shots.ts`, run `node node_modules/@playwright/test/cli.js test -c playwright.config.ts`). Hide skeleton chips and test banners with injected CSS, set `deviceScaleFactor: 2`. Every mock chat must be a "main chat" (`list_subchats_on` lists every session) so each shows its project icon, never a "?" avatar.
  - **Web app with a live site**: drive the live site with the repo's own capture driver (Hubbub: a patched copy in `_tools/hubbub/capture.cjs` and `capture-actions.cjs`, plans as JSON, TV 3200x1800 and phone 1170x2532 per player). Avatars are picked by label ("fox", "frog", "unicorn", "robot").
  - **Mobile app**: `android-drive` skill or the phone transport mocked in the same harness.
- Gotchas learned: quiet chat mode hides assistant narration so a "markdown" shot comes out empty (do not shoot it); the phone transport lacks some desktop RPCs so a widget can render empty (hide it or skip that shot); shoot a state only after its animation has settled; a title clipped under an overlay button disqualifies a shot; ignore the code-mode view of Conductor (Joe: least important).
- Look at every shot with Read. Reject empty placeholders, broken icons, skeletons, clipped titles, and **charts that look bad at landing size** (the skills pie chart was dropped: `_tools/landing/stitch_dashboard.py` stitches the dashboard from the good rows only). Reshoot or recompose instead of shipping a shot Joe called "horrendous".
- Convert the chosen ones to webp for the page (`_tools/landing/to_webp.py <slug> <site>\public\images [names]`: desktop 2400 wide, phone 780x1688, quality about 82). Crop a shot when only part of it matters (`crop_question.py`).

### Phone screenshots: Play Store quality (always)

A phone shot is never pasted flat onto the page. It sits in a realistic Android frame (the `device()` helper in `LandingPage.js`): a bezel with side keys, rounded screen corners, a **status bar** (clock, wifi, signal, battery, punch-hole camera) above the app content, and a **gesture pill** below it. The app content therefore clears the curved corners: nothing is cut at the bottom and the top is not jammed against the edge. Rules:

- Capture the phone UI without the OS chrome (viewport 390x844 at 2x, then 780x1688), let the frame add the chrome.
- The status-bar text scales with the frame (container units), check the smallest instance (a pair next to a TV shot) for a clipped clock.
- A screenshot with its own bottom bar or tab bar flush to the edge is fine, because the gesture pill gets its own strip.
- The same frame is used in the gallery rail and the lightbox.

## 2. Facts to gather

- Name, one-sentence promise, who it is for, platforms, license. Read the repo README, package/Cargo manifest and release workflow. State only what you read.
- GitHub: `gh api repos/<owner>/<repo>`, `gh api "repos/<owner>/<repo>/commits?per_page=1&sha=<branch>" -i` (the `rel="last"` page number is the commit count), `gh api repos/<owner>/<repo>/releases`, `git log` for weekly commit counts (26 weeks) and the first commit date. Put these in the data file as a **snapshot** with `asOf`; the page swaps in live numbers at runtime.
- Download links: release asset name patterns (regex per platform) plus a fallback URL to `releases/latest`. A web project has no download page; its CTA is "Play now" or similar.
- Check the brand colours from the project's own CSS for `theme`.
- **Brand icon**: the project's real app icon, copied to `public/images/<slug>/favicon.png` (192 px), `favicon.ico`, and `favicon.svg` when one exists. The nav brand, the tab icon and the apple-touch-icon all use it. Never leave the portfolio's own favicon on a project page.

## 3. Build in the site's own conventions

The site is Vite 5 vanilla JS, multi-page, deployed to GitHub Pages and a Cloudflare Worker serving `dist` (`wrangler.jsonc`, `worker/index.mjs`). Files per project:

1. `src/data/landingPages/<slug>.js` exporting the data object. Shape: `slug, name, icon, theme, repo, branch, githubUrl, nav, cta, hero{eyebrow,title[2],sub,primary,secondary,meta,desktop}, marquee[{icon,title,text}], steps?, gamesIntro?, features[], build?, gallery, activity{title,asOf,commits,lastCommit,since,weekly}, closing{title,sub,primary}, download? (download page only), footer{links}`. Copy `conductor.js` and edit.
2. `src/pages/<slug>.js`: imports `../styles/styles.css`, calls `renderLandingPage(document.querySelector("#app"), data)`.
3. `<slug>/index.html`: copy from `conductor/index.html`. Change title, description, og tags (`og:image` is `https://sirbepy.dev/images/<slug>/og.png`), and the **icon links** to `/images/<slug>/favicon.*`. Keep `<meta name="color-scheme" content="dark">` and `<meta name="darkreader-lock">`: the pages are already dark and the Dark Reader extension otherwise inverts them into something ugly.
4. For a project with downloads: `<slug>/download/index.html` plus `src/pages/<slug>-download.js` calling `renderDownloadPage(root, {...data, homeHref: "/<slug>/", nav: [...], cta: {...}})`.
5. Register every entry under `build.rollupOptions.input` in `vite.config.js`.
6. `public/images/<slug>/*.webp`, icons, and `og.png` (1200x630 shot of the hero).

The shared footer is `src/data/landingPages/footer.js` ("Made by <name>", GitHub, YouTube, LinkedIn, Portfolio); a page only adds its own `footer.links` (Source, Releases, Privacy, Play). Do not touch `src/components/LandingPage/` unless the shared design itself changes; every project page shares it. Icons are Phosphor (`ph ph-name`, installed as `@phosphor-icons/web`), never inline SVG. Colours come from CSS variables (`--lp-accent`, `--lp-accent-2`, site vars), never hardcoded. The landing pages use native scroll with `window.scrollTo`, not Locomotive (the site rule bans `scrollIntoView`).

### Page structure (in this order, keep it short)

1. Animated background (drifting blurred blobs) and a soft cursor spotlight, the same on every project page.
2. Sticky translucent nav (brand icon + name, 3 to 4 anchors, one CTA).
3. Hero: a short eyebrow that does NOT repeat the headline ("Free and open source"), two-line headline (second line in the gradient), one-sentence sub that does not repeat the headline, primary CTA + GitHub, one meta line (platforms), one dimmed dashboard shot fading into the page, then the **marquee**: a conveyor of 8 to 12 feature cards that always scrolls left (title + a few words each).
4. Features, one per section, alternating layouts (`wide`, `split` with `flip`, `duo`, `phones`, `pair`). Eyebrow, headline, one sentence, shot.
5. Optional `build` section for a project other people extend (Hubbub's SDK): headline, one sentence, link to the docs, a trimmed real code sample in a window frame.
6. Gallery: horizontal scroll-snap rail plus a `<dialog>` lightbox, with a note that data is invented.
7. Activity: total commits, time since the last commit (mind descenders: `line-height: 1.1` plus bottom padding on `background-clip: text` values, or "y" and "g" get cut), a 26-week bar chart, a "Live from GitHub" dot or "Snapshot from <date>". Cache API results in `sessionStorage` for 15 minutes (60 unauthenticated requests per hour is the limit; this persistence exists only to survive refreshes and page hops). No release list here.
8. Closing band with one CTA, then the shared footer.

Download page: the platform cards (visitor's OS marked "For this device", asset names and sizes filled from the latest release) followed by the "Latest releases" list.

### Motion and pointer (all of it respects `prefers-reduced-motion`, pointer effects only on a fine pointer)

- Sections reveal when scrolled into view and **un-reveal when scrolled out**, so the animation replays scrolling up and down (`initReveal` toggles `.is-in`).
- Screenshots have a scroll-driven lift (`animation-timeline: view()`, behind `@supports`) and tilt toward the cursor (`.lp-tilt`); cards get a cursor-following highlight (`.lp-spot`).
- Never animate layout properties; transform and opacity only.

Copy rules: headlines are claims, not labels; no filler, no "seamless/powerful/revolutionary"; every number comes from the repo or API; no em dashes.

## 4. Verify (isolated Playwright, never the dev's own browser)

Tooling: `...\project-shots\_tools\landing\shoot.cjs` (serves `dist` on a throwaway port inside the script, so no long-lived server is needed).

```
cd <site repo> ; npm run build ; npm test
cd ...\project-shots\_tools\landing
node shoot.cjs <site>\dist <slug> ..\..\_review --views --landing "--og=<site>\public\images\<slug>"
node shoot.cjs <site>\dist <slug>/download ..\..\_review         # a nested page
node shoot.cjs <site>\dist <slug> ..\..\_review --offline        # fallback path
```

It shoots 1600, 1440, 820 and 390 (2x) widths and writes the horizontal overflow (must be 0) and console errors (must be none, apart from a 403 when GitHub's rate limit is spent; that exercises the fallback). `--views` takes viewport shots while really scrolling (use these for review: full-page captures freeze the scroll-driven motion and look dim); `--slices` writes full-page slices; `--landing` writes `project-shots/<slug>/landing.png`.

Look at every view with Read and fix: empty placeholders, invisible button text (CSS reset specificity: keep link resets in `:where`), clipped phone shots, unreadable tiny screenshots (crop them), uneven gaps, left-aligned orphans on mobile, clipped descenders. Tab through for focus rings; check reduced motion.

## 5. Keep it fresh

A landing page's screenshots go stale when the app's UI changes. On every `/release` of a project that has a landing page, check whether the release touches a screen that appears on it (dashboard, chats, cards, phone) and **ask Joe** "this screenshot will now look different, update the landing page?". If yes: regenerate with the seeded harness (section 1), re-stitch, convert, rebuild, commit in the site repo. The seed data is never invented again.

## 6. Deliverables

- Page committed in the site repo via `/commit` (unpushed), `npm run build` and `npm test` green.
- `project-shots/<project>/landing.png`: the 1600x900 hero, under 2 MB (it becomes a portfolio image).
- Show Joe both desktop and phone captures (`show_preview`, slug `landing-pages` in Conductor) and finish with a final-stamp question. Report the file list and the screenshot folder.
