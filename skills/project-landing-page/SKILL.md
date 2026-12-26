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

### Show variants before building (always, for any look decision)

The dev wants to SEE options, not read about them. For every taste decision (footer, hero treatment, a new section layout) build 3 to 5 true-size variants as one HTML page and push it with `/mockup` or `/preview` (`push_html.py <file> --slug <name> --title <t>`; dark-mode metas `color-scheme` and `darkreader-lock`, a SCRATCH badge). Use the real page's tokens and fonts so the variants look like the shipped page, then ask ONE question per decision with the variants in the preview. **A motion or interaction decision needs the real thing moving, with a toggle (and sliders for numbers he wants to tune), not screenshots.** The preview panel cannot frame a localhost page (the iframe shows black), so build one self-contained html: a small vite lib build (`formats: ["iife"]`, `assetsInlineLimit` huge, `publicDir: false`) of the real component with an entry that adds the controls, then inline the js and css into the html and strip the non-woff2 Phosphor font sources (about 570 KB; the panel's cap is about 2 MB). For a looping animation, check the loop is seamless (pause the animation, compare the cards at time 0 and one full duration later). After he picks, build the winner in the real page and show the real styling (bottom of the built page, desktop and phone) before treating it as final: he has asked for this when a mockup was drawn outside the real CSS.

### The dev's taste rules (rounds 1 to 5 on /conductor and /hubbub)

- **Short beats complete, and spacious.** Few sections, no lede paragraph, lots of vertical space; the hero fills the first screen. Cut anything he would not read (Hubbub: no "Runs in any browser" line, no hero subtitle, no games-picker section).
- **Every section is a title plus visible icon rows** (`bullets: [{ icon, text, more }]`): an icon tile and a few words that stay on the page, the longer story in a hover popover. This is what he likes ("definitely more 3D"). NOT a small (i) hint after the title: he tried that and wanted the icon rows back. Two to three rows a section, taken from the real feature list.
- **Zigzag.** Text-plus-picture sections alternate sides (`flip`). A text-plus-two-images section (`stack`) sits above the phone section.
- **No stat strip**, no repeated eyebrow + headline.
- **Components are optional per project.** A page uses only the blocks it needs; a different project may need a chart, a pie or bar chart or a table of numbers (add that as a new component to `LandingPage.js` rather than forcing screenshots). Do not keep a block just because the last page had it (Hubbub has no feature-card backdrop).
- **No full-screen viewer.** A shot is held, not opened: press and hold lifts the bare picture to fill the window (blurred scrim, nothing to click), letting go fades it away. NOT a zoom inside the phone or monitor frame: he tried that and meant a full-window peek. No dialog, no arrows, no click-to-fullscreen. Touch uses the same hold; Space or Enter held does it from the keyboard.
- **Phones and monitors never move by themselves.** No idle sway or rotation: they only tilt with the pointer. The monitor tilts further than a picture would (about 13 degrees) so its 16 stacked plates read as thickness; the phone is thinner than round 4 (2.5px plates).
- **Each page has its own ambient background**, set by `background:` in its data file (`constellation`, `bubbles`, `embers`, `waves`, `grid`, `orbs`; `grid` and `orbs` are one dot lattice tuned two ways, with a travel `direction`). Never reuse one across pages. From Dec 11 to Jan 8 every page shows `snow` automatically (`src/components/LandingPage/backgrounds.js`, one reusable module); `?bg=<name>` previews any of them.
- **Dark Reader never touches a landing page.** Every html file of a page carries `<meta name="color-scheme" content="dark">` and `<meta name="darkreader-lock">`, and that includes every demo or embedded document the page ships (a live-demo iframe of a real app gets `darkreader-lock` too; its own light UI stays light, with `color-scheme: light` on the iframe so it paints transparent). A test (`dark-reader-lock.test.mjs`) fails when a page or demo html lacks the lock.
- **A small app is one page.** When a project has little to show (a tiny desktop tool), set `onePage: true`: the download cards and the activity (with the latest releases) sit on the home page, there is no `/download/` page, and the nav and both CTAs point at `#get`. At least two feature sections above them.
- **Live demo beats screenshots when the app is small or its UI is a floating window.** A screenshot of a tiny overlay at full width looks wrong (Pomodoro Overlay, the dev 2026-12-03: "it's absolutely in the way because it's full screen"). Use the `live` layout (`LandingPage.js` `liveStage`): the project's real built UI runs in iframes on a faux desktop, with invented data, built by a script into `public/demos/<slug>/` (`_tools/<slug>/build-demo.cjs` plus a `mock-tauri.js` for a Tauri app: in-memory state, no persistence). Rules learned: windows drag (title bar for framed ones; an undecorated one posts the pointer's TOTAL travel since the press up to the page, never per-event deltas, which drift), the stage scales to exactly the column width, a `taskbar: true` stage reads as a desktop, and behaviour the real app has (Pomodoro: the running overlay disappears under the pointer until Alt is held) is mocked from real pointer and key events. Verify drag drift and the hide and Alt behaviour with Playwright, not by eye.
- **A commit chart needs 7 busy weeks.** The commits-per-week chart is hidden unless at least 7 of the 26 weeks have commits (`chart-rule.js`); a thin chart is not impressive.
- **Documentation page for an SDK.** "Read the SDK" is its own page (`/<slug>/sdk/`, `docPage` in the data file, `renderDocPage`), laid out like the download page: header, then sections of part cards, real code excerpts with a "View source" link, a field table and numbered steps. Copy code only from the real repos and do not claim anything unverified (Hubbub's SDK is a workspace package, not on npm).
- **No pill buttons and no project cards.** Links are plain links (footer, nav). The only button-like things are the two hero CTAs and the nav CTA, and they get the rainbow ring plus a rainbow glow on hover.
- **No gallery section and no closing "Take the ..." section.** The nav's CTA button is always visible, so a closing band is noise.
- **Downloads live on their own page** (`/<slug>/download/`). When a project has one, its **activity lives there, not on the home page** (`activityOnHome: false`): order is header and three platform cards, then activity (the commit numbers beside the latest releases, then the wide commits-per-week chart under them, so the narrow releases card does not sit alone below wide content), nothing else. The download page's top bar is identical to the home page's. A web project with no download page keeps activity on its home page (Hubbub does).
- **Feature-card backdrop** (optional, home page only; the data key is still `marquee`): only features worth a card, about 20 to 28, not a changelog. Check the project README's feature list so none of the headline features is missing. Leave off what the project says is least important and anything not shipped in the installer. The cards are a faint decoration behind the hero (see the layout section), so the same features must also be written out in the page body.
- **No glow on images, no cursor spotlight.** Screenshots only get a soft drop shadow. The only glow is the ambient background and the button ring.
- **Nothing behind the hero headline.** No backdrop image, no logo; the animated ambient background is enough (the dev, Hubbub: "Nothing").
- **Footer: bare line plus faint wordmark.** One row at the very bottom: the project's links on the left (Source, Releases, Privacy), the maker's on the right (GitHub, YouTube, LinkedIn, Portfolio), plain links with an underline-draw hover, no top rule, no real name anywhere (the page signs with links only). The row sits right on top of the project name: a big gap (about 12vh) between the last section and the row, almost none between the row and the wordmark. The wordmark is huge and about 5 percent opaque, clipped by the page's last edge, never repeated in the bar. Shared via `footer.js`; a page only adds `footer.links`.
- **Footer link order is the same on every project:** Source leftmost, then Releases (or Play for a web app), then Privacy when there is one, then anything else. A test in `backgrounds.test.mjs` asserts it per page.
- **Floating cards are reused and travel (standing rule).** Any tooltip, popover or hover/click card that can move from one target to another is ONE element: moving to the next target glides it there, resizes it to the new content and slides/fades the old content out and the new one in. It never blinks out and reappears, and it never stalls when the targets change quickly: the travel is a critically damped spring that keeps its position and speed on every new target (a timed ease-in-out restarts from standstill each time, which he saw and rejected), and the new content shows at once. Use `glideTo()` from `glide.js` for every new one (`moveTo()` while following a moving anchor), and keep it open across the small gaps between neighbouring targets (hide delay, or hide only on leaving the whole group). `_tools/landing/glide-check.cjs` checks it, quick hops included.
- **Every code block has a copy button.** It shows on hover and keyboard focus, stays visible on touch screens (44px or more of hit area), copies the code exactly and says "Copied". It comes with `codeFigure()`; never render code outside it. On narrow phones the title bar drops its dots and the button's word, the file name is what truncates, and the result is spoken from a status node beside the button. `_tools/landing/copy-check.cjs <dist> <outDir> <paths>` checks it.
- **The phone footer gets its own design** (640px and down, built into `LandingPage.css`): the name stands on the page's bottom edge, one word a line, with the links lying ON it, centred. Project links as text, a thin line, then the maker's links as 48px-wide icons only; the line falls just above the last word (under "Claude", above "Hubbub"). Every measure derives from the name's own size (`--mark`, from the longest word `--word`), never pixel offsets: a pixel overlap that suited one project ran off the page on the other. The dev rejected: a gap under the name, uneven two columns, the name above the links, a tall tappable list, two wrapped rows of small links. A new project needs nothing; check it with `_tools/landing/footer-check.cjs <dist> <outDir>`.
- **Hover reactions on the backgrounds are slow when he asks for playful ones** (Hubbub bubbles ease in over about 0.7 s and out over 2.5 s), and every background is tunable: speed, count, size, brightness, hover reach, strength, ease in and ease out, plus the travel direction on the dot lattices (`tuneFor` in `backgrounds.js`). To tune, push the slider page (`_tools/landing/bg-tune/`, `node build.mjs`, then push `bg-tune.html`) and bake his pasted values into `TUNED`.
- **The hero subtitle is optional.** Leave it out rather than pad (the dev cut Hubbub's "No install.").
- **Phone needs depth**: the Android frame has real thickness (stacked plates); check the tilt extremes.
- **Colour comes from the app icon** (`theme.accent/accent2`): Conductor orange, Hubbub green. The screenshots use the app's own theme (Conductor: Gruvbox), set in the harness, not in CSS.
- **Never show landscape or horizontal phone mockups** unless the app is primarily horizontal. Phone shots are always portrait in the portrait frame; a TV or desktop shot is a monitor.
- **Remove test material.** A game or feature that was only a test never appears, including in screenshots that list it.
- **The dev prefers one question per decision**, or a sub-chat per item, over one big card.

## 1. Screenshots of the project itself (mandatory, always, first)

Take MANY photos before designing: every main screen and state, desktop and phone where the project has both, crisp 2x, no popups, no debug banners, no real private data, no personal paths or names.

- Originals go to `C:\Users\tecno\Desktop\Projects\job-hunt\.for_bepy\project-shots\<project>\` (other decks reuse them). Capture scripts and seeds live in `...\project-shots\_tools\<project>\` with a README. **Shots are deterministic and script-driven**: never hand-capture, never composite or stitch; if a shot looks bad, change the harness (hide the widget, change the viewport) and rerun.
- **Only two image formats exist**: desktop 16:9 (1600x900 at 2x = 2400x1350 on the page) and phone 390x844 at 2x (780x1688). `_tools/landing/to_webp.py` aborts on any other ratio, so a stray format cannot reach the site. Do not crop.
- Use invented data and keep it (Conductor's seed is in `_tools/conductor/conductor.shots.ts`). Never ship real chats, tokens, emails or third-party artwork.
- **Shoot what the real app looks like, and busy.** The harness default view can differ from the real app (Conductor's real window has a right-hand icon rail with a Dashboard panel). Check with the dev's description, mount the same chrome (Conductor: body class `chats-window-mode`, then click `.sp-strip:not(#app-rail) [data-rail-go="dashboard"]` to open the Dashboard side panel) and fill it: a plan with lines (main chat plus sessions with `subchat_of: "main"`), earlier drafts marked done, a feed message with "Open in preview" or "Open in drafts" (a `write_draft` plus `list_message_drafts` mock, a `send_message` kind artifact with a `preview` slug plus `list_previews` and `render_preview_doc` mocks, otherwise the thumbnail renders blank). An empty-looking app sells nothing.
- Set the app's theme in the harness (Conductor: `get_settings` mock returns `{ theme: "gruvbox" }`), so the shots match the page colours.
- Method per project type:
  - **Tauri/Vite SPA**: run the real SPA in plain Chromium with the invoke layer mocked (Conductor: `VIEW_HARNESS_PORT=4421`, `node node_modules/@playwright/test/cli.js test -c playwright.config.ts` in `_tools/conductor`). Every mock chat must be a "main chat" so each shows its project icon.
  - **Web app with a live site**: drive the live site with the repo's own capture driver (Hubbub: `_tools/hubbub/capture.cjs` plans, TV 3200x1800 and phone 1170x2532 per player, results in `hubbub/_extra/`).
  - **Mobile app**: `android-drive` skill or the phone transport mocked in the same harness.
- Gotchas: quiet chat mode hides assistant narration; the phone transport lacks some desktop RPCs; shoot a state only after its animation has settled; a title clipped under an overlay disqualifies a shot; a tall chart can stretch a side panel (hide it with CSS in the shot); ignore Conductor's code-mode view.
- Look at every shot with Read. Reject empty placeholders, broken icons, skeletons, clipped titles and charts that look bad at landing size (hide them in the harness).
- **One command rebuilds the images**: `python _tools/landing/refresh.py <slug> <site root>` runs the harness when `_tools/<slug>/playwright.config.ts` exists, reads which images the data file names and converts exactly those into `public/images/<slug>/`. Hubbub-style projects run their capture plans first and pass `--no-shoot`.

### Phone screenshots: Play Store quality (always)

A phone shot sits in a realistic Android frame (`device()` in `LandingPage.js`): a thin bezel, rounded screen corners, a status bar (clock, wifi, signal, battery, punch hole) above the app, and a small, quiet gesture pill below. The frame has real thickness (3D plates behind it, hidden under reduced motion) and turns only with the pointer. Capture the phone UI without OS chrome and let the frame add it. Check the smallest instance (a phone next to a TV) for a clipped clock.

## 2. Facts to gather

- Name, one-sentence promise, who it is for, platforms, license from the README, manifest and release workflow. State only what you read.
- GitHub: `gh api repos/<owner>/<repo>`, `gh api "repos/<owner>/<repo>/commits?per_page=1&sha=<branch>" -i` (the `rel="last"` page number is the commit count), `gh api repos/<owner>/<repo>/releases`, `git log` for 26 weekly commit counts and the first commit date. Put these in the data file as a snapshot with `asOf`; the page swaps in live numbers at runtime.
- Download links: release asset regex per platform plus a `releases/latest` fallback. A web project's CTA is "Play now".
- **Verify every outbound link** (SDK docs, source, privacy) resolves; an SDK section links to the real types file on GitHub and opens in a new tab.
- **Brand icon**: the project's real app icon, copied to `public/images/<slug>/favicon.png` (192 px), `favicon.ico`, and `favicon.svg` when one exists. The nav brand, tab icon and apple-touch-icon use it.

## 3. Build in the site's own conventions

Vite 5 vanilla JS, multi-page, GitHub Pages plus a Cloudflare Worker serving `dist`. Per project:

1. `src/data/landingPages/<slug>.js`, copied from `_template.js`.
2. `src/pages/<slug>.js`: imports `../styles/styles.css`, calls `renderLandingPage(document.querySelector("#app"), data)`.
3. `<slug>/index.html`: copy `conductor/index.html`; change title, description, og tags (`og:image` = `https://sirbepy.dev/images/<slug>/og.png`) and the icon links. Keep `<meta name="color-scheme" content="dark">` and `<meta name="darkreader-lock">` (also on every demo html, see the Dark Reader rule above).
4. With downloads: `<slug>/download/index.html` plus `src/pages/<slug>-download.js` calling `renderDownloadPage(root, {...data, homeHref, nav, cta})`, with `activityOnHome: false` and a `downloadPage: { nav, cta }` block in the data file.
   With an SDK page: `<slug>/sdk/index.html` plus `src/pages/<slug>-sdk.js` calling `renderDocPage(root, {...data, homeHref})`, with a `docPage` block in the data file (see `hubbub.js`).
5. Register every entry under `build.rollupOptions.input` in `vite.config.js`.
6. `public/images/<slug>/*.webp`, icons and `og.png` (1200x630).

Do not touch `src/components/LandingPage/` unless the shared design itself changes. Icons are Phosphor (`ph ph-name`), never inline SVG. Colours come from `--lp-accent` and `--lp-accent-2`. Native scroll with a computed offset, never Locomotive or `scrollIntoView`.

### Page structure (this order)

1. Ambient background: drifting blobs plus a per-project canvas animation from `backgrounds.js` (snow in winter), always moving, skipped under reduced motion.
2. Sticky nav: brand icon + name, 3 to 4 anchors, one CTA.
3. Hero, nearly full screen: eyebrow that does not repeat the headline, two-line headline (second line in the gradient), at most a few-word sub, primary CTA + GitHub. The text sits on the empty middle of the hero; if the project has feature cards they drift behind it (next item).
4. **Feature-card backdrop** (optional, `bgcards.js`): the `marquee` cards on a grid behind the hero, 14% opaque, drifting diagonally at 7 px/s on a seamless loop. Rows lean (-120 px per row) and the grid is a plain lattice with no zigzag or randomness; those and the gaps (65 px columns, 50 px rows), speed, drift angle, visibility and the empty zone around the headline (70% of the base ellipse) are tuned constants at the top of `bgcards.js`, picked by the dev in a slider preview. The middle is empty and untouchable so the words stay clean. Outside it a hovered card lights up and a click opens a small floating card (`more` text, optional shot; click elsewhere or Esc closes). The layer is part of the hero: it scrolls away with the page, fades as it leaves and stops moving once gone. Desktop only (below 900 px the hero stays plain), static under reduced motion, hidden from assistive tech. To retune, build a self-contained preview with sliders (the panel cannot frame a localhost page, see the preview section) instead of editing blind.
5. Features, one per section, zigzag layouts (`wide`, `split` + `flip`, `duo`, `pair`, `stack`, `phones`). Desktop shots render in a **3D monitor** (square edges, stand, thick back) and phones in the 3D Android frame. Each section is `head()`: eyebrow, h2, icon rows.
6. Optional `build` section for a project others extend (code sample in a window frame, `flip` to continue the zigzag), linking to the project's SDK page.
7. Activity (home page only when there is no download page): commits total, time since last commit (mind descenders on `background-clip: text`), 26-week bars, "Live from GitHub" or snapshot date, results cached in `sessionStorage` for 15 minutes.
8. Footer (see taste rules): bare line of links plus the faint wordmark, last thing on the page; phones stack the links over the name.

### Interaction (all respects `prefers-reduced-motion`; pointer effects only on a fine pointer)

- **Tilt**: `.lp-tilt` is a stationary hit target and only the inner `.lp-tilt-body` rotates, so there is no jitter when the pointer leaves and no corner overflow. Never put the rotation on the element that receives the pointer.
- **Hold to peek** (`initHoldZoom`): pressing a shot sets `is-held` and opens one fixed `.lp-peek` overlay holding the shot's image, sized to the biggest box of its own aspect ratio that fits; releasing fades it away. The overlay ignores the pointer so the release always arrives. There is no viewer.
- **Popover** (`.lp-pop`, one fixed element): hover only for a mouse (about 140 ms in and out), `:focus-visible` shows it, touch tap toggles, scroll and Escape close (a focus-held popover survives scroll and follows its anchor). Used by the icon rows with `more`. Stacked icon rows open BESIDE the row (so the rows underneath stay hoverable), falling to the other side, then below; rows sharing a line (centred heads, a phone wrap) open above/below. No (i) icon on the rows.
- **Cards share one hover**: every card (numbers, releases, chart, download cards) is `.lp-spot`, so they all get the same pointer glow. A new card type that skips it reads as inconsistent.
- **Glows fade, they never pop** (the dev has seen AI get this wrong repeatedly): a hover glow is its own layer with a static `box-shadow` whose `opacity` transitions. Never transition a `filter: drop-shadow()` or a shadow in from `none`: the chart bars looked dim for the whole transition and then snapped to full glow. Prove it on painted pixels, not computed styles (`_tools/landing/glow-check.cjs <dist> <outDir>` slows animations and measures the light beside the bar).
- **Chart tooltip** (`initChartTip`): never a native `title`. One styled `.lp-tip` sits under the baseline at one fixed height and only slides sideways (`glideTo`); above each bar it jumped up and down and he rejected that. It shows "Week of <Monday>" and the count, the axis labels fade under it, the other bars dim, and on touch it stays until a tap elsewhere. The data is counts per week, not commit messages. `_tools/landing/tip-check.cjs <dist> <outDir>` checks it.
- **Buttons**: lift 2px and show a rainbow conic-gradient border ring and a rainbow glow on hover and focus-visible (`@property --lp-angle`).
- Sections reveal when scrolled into view and un-reveal when scrolled out, so the motion replays. Animate transform and opacity only.

Copy rules: headlines are claims, not labels; no filler, no "seamless/powerful/revolutionary"; every number comes from the repo or API; no em dashes.

## 4. Verify (isolated Playwright, never the dev's own browser)

```
cd <site repo> ; npm run build ; npm test
cd ...\project-shots\_tools\landing
node shoot.cjs <site>\dist <slug> ..\..\_review --views --landing "--og=<site>\public\images\<slug>"
node shoot.cjs <site>\dist <slug>/download ..\..\_review --views
node interact.cjs <site>\dist <slug> ..\..\_review\interact
node variants.cjs <dist> <path> <outDir> name="query" ... [--full] [--bottom]
```

`shoot.cjs` shoots 1600, 1440, 820 and 390 (2x), prints horizontal overflow (must be 0) and console errors (none, apart from a 403 when GitHub's rate limit is spent). `--views` takes viewport shots while really scrolling (use these; full-page captures freeze scroll-driven motion and show blank reveals). `--landing` writes `project-shots/<slug>/landing.png` (1600x900, under 2 MB). `bgcards-check.cjs <dist> <slug> <outDir>` checks the feature-card backdrop (dead zone, hover, click card, scroll-away, plain phone hero). `interact.cjs` checks hold-to-zoom in and out, the hover-only popovers on the icon rows, tilt reset, button ring, canvas animation and console errors, and saves screenshots of each. `variants.cjs` shoots a page once per query string (`variants.cjs <dist> hubbub <outDir> snow="bg=snow"`: the page has no leading slash). Shoot every `?bg=` once to look at it.

To let the dev open the build, serve `dist` with `/supervised-run` (`npx vite preview --port {PORT}`, kind ephemeral, rebuild first) and remove the entry at the end.

Look at every view with Read and fix: empty placeholders, invisible button text (keep link resets in `:where`), clipped phone shots, unreadable tiny screenshots, uneven gaps, orphans on mobile, clipped descenders. Tab through for focus rings.

## 5. Keep it fresh

Screenshots go stale when the app UI changes. On every `/release` of a project with a landing page, check whether it touches a screen shown on the page and **ask the dev** whether to update. If yes: `refresh.py`, rebuild, shoot, commit in the site repo. (Wiring this into `/release` and a project todo is not done yet.)

## 6. Deliverables

- Page committed in the site repo via `/commit` (unpushed), `npm run build` and `npm test` green.
- `project-shots/<project>/landing.png`: the 1600x900 hero, under 2 MB (it becomes a portfolio image).
- Show the dev desktop and phone captures (`show_preview`, slug `landing-pages`) and finish with a final-stamp question. Report the file list and the screenshot folder.
