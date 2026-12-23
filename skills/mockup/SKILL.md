---
name: mockup
description: Previews a UI idea visually before real implementation, reusing existing components where possible. Fires /brainstorm first if unexplored.
disable-model-invocation: true
argument-hint: "<what to preview>"
---

# /mockup

> See it before you build it, using real components where they exist.

## When to use

Manual trigger only, `/mockup <what to preview>`. Never auto-offered mid-`/brainstorm` or mid-implementation - the dev asks for this explicitly when they want to see a UI idea before it's built for real.

## Process

1. **Brainstorm gate.** Check whether THIS specific idea (not some unrelated thing earlier in the session) has already been brainstormed, including via a settled spec in `.claude/todos/` (backlog or `done/`) - `/brainstorm`'s own process checks there first. If not, run `/brainstorm` on it first - a mockup of an unexplored idea just previews the wrong thing faster.

   **Narrow exemption.** Skip `/brainstorm` only when ALL THREE hold: (a) the dev's own message already states the content requirements - what data or elements must appear; (b) every unresolved question is visual (layout, spacing, hierarchy, colour), which the mockup itself is the better instrument for answering; (c) no behavioral, architectural, or data question is entangled with the visual one. If any one fails, the gate stands. Disclosing the skip and naming the three conditions in the response is MANDATORY - an undisclosed skip is indistinguishable from the improvised override this exemption exists to replace.
2. **Pick the branch** based on the project:
   - **A web project with real stylesheets, where a live-workspace conflict is CONFIRMED by the check below** (the dev server the mockup would otherwise run in is serving the dev's own open tab, so a scratch route's HMR update would land there - see project memory `build-in-a-worktree-while-joe-tests`) → Spliced-CSS branch (step 5). This condition wins over the next one when both are technically true - it's about not disturbing the dev's live server, not about whether reusable components exist.
   - **Web stack with an existing, running component library, and no confirmed live-workspace conflict** → Real-component branch (step 3).
   - **Flutter/mobile, or a web project with nothing reusable yet (greenfield)** → Standalone-file branch (step 4).

   **Confirm the live-workspace conflict before routing to Spliced-CSS.** A repo having dev-server tooling (`cargo tauri dev`, `npm run dev`, a `dev` script) is not evidence of a conflict - the dev may have sent a screenshot of the installed production app with no dev session open at all. Run all three checks and require a hit on at least one before taking the Spliced-CSS branch:
   - `list_peers`: a peer session working in this repo may own the dev server.
   - The supervisor's running-server list (`/supervised-run`) and a listen check on the project's dev port: a server is actually up for this project.
   - The dev's own message: it says they are mid-edit or testing in a dev session right now.

   No hit means no conflict: take Real-component. If a check cannot run (peers unreachable, supervisor down) and the other two are empty, treat the result as inconclusive and also take Real-component - its fidelity beats hand-typed markup, and Spliced-CSS exists only to avoid a live-server collision that was never observed. A critique-driven mockup of an existing screen is the case where fidelity matters most, since the dev compares it against the real thing (claude_usage_in_taskbar Chats overhaul, 2026-10-18: Spliced-CSS was chosen on an assumed conflict, the dev rejected it as hand-typed markup and "not really comparable", and Real-component was approved at once).
3. **Real-component branch.** Build the preview as a scratch route/page inside the actual app, composed from the project's real existing components (real styles/CSS classes, real formatting/color/state helpers), not hand-rolled markup that merely imitates their look. The scratch route is a full preview PAGE per the Staging section below, not the bare component mounted alone in an empty root - the real component is what goes *inside* the stage, everything else in the Staging section is throwaway scaffolding around it. Bring it up via `/supervised-run`. Because the component itself is real, the dev may later keep/relocate it into the real implementation - that's not duplication - but the staging chrome (title, notes, stage container, sim controls) is preview-only and must never be promoted into the shipped route.
   - **Reused CSS is frequently scoped to an ancestor class** (e.g. a view's real styles only match under `.view-<name>`, not on the bare component class alone) - check the source CSS file for that ancestor selector and wrap the preview markup in it. Skipping this is the single easiest way to end up with the real classes silently matching nothing and the "real" preview rendering as unstyled div soup - worse than the standalone branch, and easy to miss if you never actually look at the render (see the mandatory verify step below). Don't blanket-copy the ancestor's OWN layout classes if they carry real-app-specific sizing (e.g. a `flex:1; overflow:hidden` meant for a fixed app shell) that would clip a taller scrolling preview page - take only the class needed for CSS selector scope, not any layout side effects that fight the preview's own shape.
   - Name every scratch file with a `mockup-` prefix (`mockup-<idea>.html/.ts/.css`, matching this skill's own name) so orphaned scratch routes are one `grep`/`Glob` away from being found and cleaned up.
   - A pushable, interactive board built from the project's real `.ts` modules goes through `bundle-board.mjs` and `verify-board.cjs`, see "Interactive boards: bundle and verify" below.
4. **Standalone-file branch.** Build a single static HTML/CSS file using Tailwind CDN + Kenney icons as CSS masks (`refs/kenney-ui.md`; Phosphor CDN only for a project that names it), following the Staging section below. Save it to `.for_bepy/mockups/` (gitignored scratch, same convention as `.for_bepy/screenshots/`; create the folder if missing). This file is visual-only and is NEVER copied into the real implementation - Flutter can't consume HTML, and greenfield has no real components yet to have used instead. Real implementation is always written clean afterward.
5. **Spliced-CSS branch.** Build a single static HTML file whose `<style>` block is the project's own real stylesheet(s) concatenated in at build time, so the preview gets the real cascade and real selectors while never touching the dev's running server - see the trigger condition in step 2.
   - Write the markup to a `.for_bepy/mockups/mockup-<idea>.src.html` scratch file (same `mockup-` prefix and `.for_bepy/mockups/` home as the standalone branch), with a `<!--APP_CSS-->` marker where the real CSS should land.
   - Write a small node build script (`.for_bepy/mockups/mockup-<idea>-build.mjs`) that reads the project's real stylesheet(s) (e.g. `src/styles/*.css`), concatenates them, and replaces the `<!--APP_CSS-->` marker in the `.src.html` with the result, writing the generated `.for_bepy/mockups/mockup-<idea>.html` - the file that actually gets previewed and shown to the dev. Never hand-edit the generated file; re-run the build script after every edit to the `.src.html` or the real stylesheets.
   - **Reused CSS is frequently scoped to an ancestor class**, same caveat as the real-component branch (step 3) - check the real stylesheet for the selector's ancestor gate and wrap the spliced markup in it.
   - Proven, not speculative: countoff (2026-09-07) used exactly this to catch an inline `color` silently overriding `.disc { color: var(--bg) }`, and a 6px flex `gap` on `.stage-where` splitting a sentence into two flex items - defects hand-rolled CSS could not have surfaced.
   - If the board must run the project's real modules (not just its CSS) and be interactive, use the bundle path in "Interactive boards: bundle and verify" below instead of a hand-copied build script.
   - If the page contains ANY `<iframe>` (framed real pages, a `srcdoc` simulation, a same-origin scratch file), see "Iframes in a pushed page" below before pushing - the Conductor panel sandboxes the pushed page and a plain Playwright tab verify does not catch the breakage.
6. **Verify before showing the dev - actually look, don't assume the wiring worked.** Fetch/render the page and READ BACK a screenshot yourself before calling it ready. Confirm the real classes/CSS actually applied (a card should look like a card - bordered, backgrounded, padded - not bare unstyled text) and nothing silently failed to import/scope. A preview that compiles without error is not the same as a preview that rendered correctly - this is a distinct, non-skippable check from step 7's "capture a screenshot for the dev," which happens after this one passes, not instead of it.

   These checks apply to the Spliced-CSS branch (step 5) exactly as written, not as an analogy - the whole point of that branch is that the real rules are in play, so a passing check there is exactly as meaningful as in the real-component branch.

   A page that contains any `<iframe>`, in any branch, also owes the sandboxed-wrapper check in "Iframes in a pushed page" below before it is pushed.

   Four non-negotiable checks, each catching a different silent failure a screenshot glance misses:
   - **Gated selectors:** grep the reused stylesheet(s) for the selectors being copied, and for any gated/compound one (`.ancestor .foo`, `#some-id .foo`, a rule depending on a custom property defined elsewhere) either satisfy the gate in the preview markup/imports or note in the mockup's header comment what was hand-copied instead.
   - **Render call site, not just the stylesheet:** a CSS file can be well-formed, compile cleanly, and still describe a mode that is unconditionally dead at runtime (a leftover toggle whose code path was removed, while the CSS and its own header comment describing the toggle were not). Before trusting a component's CSS file(s) as the source of truth for what it currently looks like, grep the component's actual render function (the TS/JS/Dart that assembles the class list or conditional markup) for the literal class names/branches being reused. If a CSS file's own header comment mentions a toggle/setting/mode, treat that as a flag to verify the toggle still has a live code path in the render function, not just that the CSS still exists and parses. This differs from the gated-selectors check above: that one catches a scoping miss (the selector needs an ancestor class the preview markup forgot to add), this one catches a dead code path (the selector's branch is never reached by the component at all, regardless of scope).
   - **Computed style, not a glance:** add an `evaluate` step reading `getComputedStyle(el)` (background/border/color, etc.) for at least one reused element and compare it against the stylesheet's actual rule - a component's children can look plausible while the parent's chrome silently failed to apply. The step's return value prints directly to the console as `evaluate: <value>` (JSON-stringified unless already a string, add a `label` field when a plan has several evaluates) - read it from there, no need to render it into the page and screenshot it.
   - **Geometric/numeric claims, measured:** if the mockup asserts square, centered, aligned, N px, same width, etc., add an `evaluate` step calling `getBoundingClientRect()` on the relevant element(s) and compare the actual numbers against the claim before stating it as fact - a screenshot is evidence the page rendered, not that the claimed property is true. When the claim is about overflow/scrolling, measure the element that actually scrolls, not just the outer wrapper - walk descendants for `scrollWidth > clientWidth + 2`, since an inner scroller (e.g. a table) can overflow while the card wrapping it reports no overflow at all. `getBoundingClientRect()` needs a DOM box - on a canvas-rendered surface (e.g. Flutter web/CanvasKit) with nothing to query, measure the screenshot's pixels instead with `skills/screenshot/measure-box.py` (see `screenshot/SKILL.md`'s measure mode).

   Use the shared `screenshot-helper.cjs` at `C:/Users/tecno/.claude/skills/screenshot/screenshot-helper.cjs` (same script `/screenshot` uses) to take the screenshot. Pass a bare filename as `out` (e.g. `mockup-<idea>.png`, no directory) and it auto-resolves into this session's `.for_bepy/screenshots/<pid>-<start-ticks>/` (throwaway verification shots, the per-session folder scheme) - no id to hand-build. If interaction the helper's `--plan` can't express forces a Playwright MCP capture instead, see `screenshot/SKILL.md`'s "Playwright MCP is not the capture path" section first - the MCP does not land in this folder on its own. Pick the mode per round, re-deciding each time rather than reusing the prior round's mode by habit:

   - No interaction needed, the page is correct on load - use `--url <url> --screenshot <out.png>` alone.
   - One click needed, and the selector's characters are all within `A-Za-z0-9_.:#[]=,-` and spaces - add `--click <selector>` to the same call.
   - The selector uses other characters (`>`, `~`, `+`, quotes, and similar), or the round needs more than one action - fall back to `--plan <plan.json>`, expressing each action as its own `{"type": ...}` step (`click`, `hover`, `selectOption`, `wait`, `scroll`, `waitForSelector`, `refresh`, `evaluate`, `screenshot`).
   - Step JSON shape per type: see `screenshot/SKILL.md`'s step-type table (same script, same types) for the full schema, including the `evaluate` IIFE requirement (`js` runs via `page.evaluate(step.js)` as code, not a function reference - it must be a self-invoking `(function(){...})()`, not a bare `() => {...}`).
   - Prefer `--plan` over `--click` even for an in-range selector if it contains a space: inside plan JSON the selector is just a string value with no shell-quoting risk, while a space in a constructed command line can silently split into extra argv tokens if quoting is dropped. If `--click` is used with a space-containing selector anyway, quote the whole selector in the constructed command (e.g. `--click ".foo .bar"`).
   - An animation or transition needs to settle before the shot - add `--wait <ms>` in screenshot mode, or a `{"type":"wait","ms":...}` step in plan mode.
   - Never combine `--click` or `--wait` with `--plan` in the same invocation - the script rejects that combination and tells you to move them into plan steps instead.

   When using `--plan`, write the plan JSON to `.for_bepy/mockup-step-<id>.json` where `<id>` is
   `tools/rename-session.ps1 -GetId`'s output (`<pid>-<start-ticks>`, never a hand-rolled walk -
   see todo 60), start-ticks included because Windows recycles PIDs and a crashed session's stale
   file would otherwise be picked up as your own - a fixed shared name collides when two concurrent sessions in the same repo both run mockup rounds (Music Guesser session, 2026-08-01, found the file already owned by a concurrent favicon session). Reuse and overwrite this same per-session path every round; don't name a new file per round. Delete it once step 8's disposal decision fires, not after each round - step 8 owns this; nothing else cleans it, since `/disk-doctor` only ages out `.for_bepy/screenshots/`.
7. **Show it to the dev.**
   - **Standalone-file branch:** push it with `/preview <file>` so it auto-opens in Claude Conductor's in-app preview panel (Joe 2026-07-30, after verifying the panel's push-render path works: "i want all /mockup to always do /preview" - this re-reverses the 2026-07-24 browser-open default, which existed only because pushed previews used to silently never appear). If `/preview` reports Conductor unreachable (connection refused on 127.0.0.1:27182), follow its own fallback (open the file directly in the browser), then still capture a screenshot via `SendUserFile` so the dev has it in-chat too.
   - **Spliced-CSS branch:** same as the standalone-file branch - push the generated `.html` (never the `.src.html`) with `/preview <file>`, same fallback if Conductor is unreachable.
   - **Real-component branch:** unchanged - bring the scratch route up via `/supervised-run` (it's a live dev-server route, not a static file `/preview` can push), give the dev the URL, and capture a screenshot via `SendUserFile`.
8. **Dispose of every scratch artifact this run created, gated on whether a human was there to see it.** Once the dev has seen the preview, the skill's job is done - do not auto-continue into real implementation, that is a separate step the dev starts deliberately.

   **Signal: attended vs unattended.** Attended = an interactive session and the dev has responded/interacted since the preview went up. Unattended = running under `/autopilot`, or no dev response since the preview went up - the trigger this step used to key off ("once the dev is done looking") is unobservable here, so treat silence as unattended rather than firing immediately, the worst-case reading.

   - **Attended:** delete the real-component branch's scratch route/files (and stop any process started for them); delete the standalone branch's `.for_bepy/mockups/<idea>.html`; delete the Spliced-CSS branch's `.src.html`, its build script, and the generated `.html`; and delete plan-mode's `.for_bepy/mockup-step-<id>.json`, all automatically without asking, once the dev is done looking. This is `/mockup`'s own disposal - nothing else owns these paths (`/disk-doctor` only ages out `.for_bepy/screenshots/`). An orphaned scratch route with no disposal is the predictable failure mode (dead router entries, or an accidental commit) for the real-component branch's only advantage over the standalone branch, being real, keepable code.
   - **Unattended:** skip deletion entirely - the dev never got to look, and destroying the only interactive copy is worse than a leaked scratch file. Instead, file one `.claude/todos/` task (per `refs/ai-todos-format.md`; Type: task, Origin: ai) listing every artifact path left behind (route files, or the `.for_bepy/mockups`/`mockup-step` paths), so it's tracked rather than either silently deleted or silently forgotten.

   Either case, one exception: if the dev has signalled they want to keep the real-component branch's code as the real implementation, confirm that explicitly before deleting - and it still owes this project's Testing & verification floor before being treated as done, "it's already real code" is not a free pass around that gate.

## Staging (applies to ALL THREE branches)

A preview is not just the component - it's the component made legible. Never ship a bare component floating alone in an unstyled page; that's unreadable and reads as a half-effort. Every preview page gets:

- **A title + one-sentence context blurb** at the top: what this is previewing and why, so the dev doesn't have to reconstruct context from a naked screenshot.
- **A padded "stage"**: the component sits inside a contrasting, bordered container with generous padding (not touching the viewport edges, not floating in a giant blank void). This is what makes a small card or control actually readable at a glance. The page's own outer margin is NOT yours to build: Conductor's panel wraps every pushed page in a centered, padded `page` template (see `/preview`'s "The page standard"), so write no `body` padding, `max-width` or viewport meta. A mockup that is itself an app-shell layout (full-height sidebars, `100vh` panes) must opt out with `<meta name="preview-template" content="bare">`, or the template's padding and 1040px column will squeeze it.
- **Labeled side-by-side sections when comparing options** (e.g. "V1" / "V2", or named variants) - each option gets its own full stage, generously sized, and rendered at its real target size, never scaled down to fit the board. That's the operative rule: an 8-variant board once drew "i cant see anything properly" because everything was shrunk to fit one screen, not because there were too many variants (see project memory on focused mockups). Absent a request for breadth, 2-3 options remains the soft default; iterate one direction at a time rather than dumping every idea in one crowded pass.
  - **Explicit-request exception:** if the dev asks for a specific count above 2-3, or for all the variants under discussion, honor it at true size, don't refuse or silently cap - state the count up front (e.g. "showing all 6 variants below"). Every option still gets its own clearly-labeled, generously-padded full card (title, one-line pitch, size ladder or relevant states); this mitigation is what makes a larger count legible (Hubbub favicon session, 2026-08-01: 12 concepts, each a full card, held up legible at 16px in a tab-strip check). If the full board no longer fits one viewport at true size, that's fine - capture it in sections instead of shrinking anything, via anchor ids plus URL fragments for a multi-shot screenshot (2026-07-29 session: 6 variants at true 390px width in a 3-across grid needed two screenshots, one per row, and every one stayed legible).
  - A per-variant one-line tradeoff caption under each stage is what makes a wide board actually usable - it lets the dev compare options without re-deriving each one's cost.
- **Live simulator controls for interactive/time-dependent states** (hover, urgent/error, empty, loading, countdown-style live values) - controls that flip the actual rendered state live (a choice between options is a native `<select>` dropdown, a plain yes/no or on/off is a switch, a continuous value is a slider; never chip rows, pill rows or button groups as options, buttons or toggles in a mockup, Joe 2026-11-05), rather than prose describing what it would look like, or a single static snapshot that hides the states that matter most (an urgency/escalation state is often the whole point of the preview).
- **A "Today" vs "Proposed" comparison when the mockup replaces or fixes existing shipped UI.** Render the CURRENT real component/markup (reuse the actual existing function/route, don't hand-describe it) side by side with the new one, both labeled. An improvement argued in the abstract is far weaker than one shown as a visible before/after - this is especially true for a bugfix-flavored redesign, where the "before" IS the bug.
- **A realistic-size stage in addition to the generously-padded one**, whenever the target surface has a fixed real-world container (a taskbar popup, a sidebar of known width, a phone viewport). The wide/spacious stage is for judging detail; a second stage clamped to the actual real width/height is for judging whether it still holds up cramped into where it will actually live. Skip this second stage only when the surface has no fixed constraint (e.g. a full responsive web page).
  - **Container queries versus viewport media queries - check before clamping.** Grep the component for `@container`/`@[...]` (container query) versus `sm:`/`md:`/`lg:` (viewport media query). A container query reads the stage's own width and fires correctly when clamped. A viewport media query reads the browser's actual viewport, so a 390px-wide stage sitting inside a wide browser window still evaluates against the wide viewport and silently renders the desktop branch - a layout the app never produces at that size. For a viewport-query breakpoint, resize the real browser viewport instead of the stage, and capture that as a separate shot explicitly labeled "real-viewport capture" so it isn't mistaken for the clamped stage.
  - A board mixing a clamped-width stage with a real-viewport capture must label which is which - an unlabeled fake-width stage next to a real one is worse than showing either alone.
- **A small "SCRATCH / PREVIEW ONLY" watermark or badge** rendered on the page itself (not just in the filename) - so a screenshot shared out of context (Slack, a later session) can't be mistaken for real shipped UI.
- A short closing note under each stage explaining the behavior/logic it demonstrates, when that isn't obvious from looking (e.g. what triggers a color or state change).

This staging scaffolding is intentionally the same regardless of which branch built the component - the dev's ability to *judge* the design shouldn't depend on which technical path was cheaper to reuse.

## Iframes in a pushed page

Any `<iframe>` in a page pushed to Conductor's preview panel via `/preview` gets verified inside an `<iframe sandbox="allow-scripts">` wrapper first, whatever it loads: a framed real route (e.g. `<iframe src="http://127.0.0.1:<port>/...">`), a `srcdoc` simulation of a narrow viewport, or a same-origin scratch file. Never trust a plain Playwright tab for this - the panel itself hosts the pushed page inside a sandboxed iframe, so the pushed page's own iframes are nested inside a sandbox, and a sandboxed wrapper has an opaque origin the plain-tab check never exercises. A nested `srcdoc` iframe carrying an external `<script src="https://unpkg.com/...">` threw `Uncaught SyntaxError: Unexpected end of input` in the panel and broke the entire preview, while the same page rendered fine in a plain tab (claude_usage_in_taskbar account-chip mockup, 2026-10-20).

**Drop the iframe when it is not load-bearing.** If the iframe only exists to simulate a width or `@media` breakpoint, copy the real CSS rule's exact declared property values into a mockup-only class and apply it unconditionally in the same document - no nested frame, no sandbox boundary, and the panel renders it. Keep the iframe only when the demonstration needs a real page's own scripts or routing.

The opaque origin breaks two things a plain tab hides when the iframe frames a real page:
- `iframe.contentDocument` of a same-server child frame is `null` across an opaque origin, so any variant-switching logic that reaches into a child frame's DOM directly silently does nothing - buttons appear to work but nothing changes.
- Every font and `type="module"` script fetch from inside the opaque-origin frame becomes a cross-origin request and gets blocked by CORS, so a framed real page can lose its font and its JS entirely.

The pattern that survives the sandbox boundary:
1. Make scratch copies of each real page being framed (`mockup-*.html`, same directory so relative paths still resolve) and add one extra `<script defer src="/mockup-inject.js">` - `defer` matters, an inject script running in `<head>` without it runs before `document.body` exists.
2. The injected script applies variants on `postMessage` from the board and posts `{mk:'ready'}` to `parent` on load; the board answers with the current state and broadcasts on every click. `postMessage` crosses an opaque origin fine - `contentDocument` does not.
3. Serve the framed pages from a scratch static server that adds `Access-Control-Allow-Origin: *` (run via `/supervised-run` as an ephemeral entry), so fonts and module scripts load under the opaque origin instead of failing CORS.

Confirm the fix actually works by clicking through the board inside the sandboxed wrapper, not just the plain tab, before showing the dev.

## Interactive boards: bundle and verify

For a board whose controls run the web project's REAL modules (real render functions, real CSS), a new board needs only `.for_bepy/mockups/mockup-<idea>.src.html` plus the `.ts` it imports. Never copy a previous board's build/verify script. Both commands run from the project root (so `vite` resolves from the project's own `node_modules`; nothing is installed for you, and a missing `vite` exits 3 telling you to pass `--project <dir>` or `BOARD_PROJECT`):

```
node C:/Users/tecno/.claude/skills/mockup/bundle-board.mjs .for_bepy/mockups/mockup-<idea>.src.html .for_bepy/mockups/mockup-<idea>.html
node C:/Users/tecno/.claude/skills/mockup/verify-board.cjs .for_bepy/mockups/mockup-<idea>.html .for_bepy/screenshots/<id>/ .for_bepy/mockup-step-<id>.json
```

- **bundle-board** runs a vite build (`configFile:false`) and inlines JS and CSS into one self-contained HTML, escapes `</script`, `<!--`, `</body>`, `<head`, `<html` inside the inlined code, and fails if any local file reference or those literals remain in a hand-written inline script or comment.
- **verify-board** loads the board inside `<iframe sandbox="allow-scripts">` and drives it with REAL mouse and keyboard events from the plan (step types and plan shape are in the script's header comment: `click`, `hover`, `type`, `press`, `waitFor`, `expectText`, `expectCount`, `expectAttr`, `expectVisible`, `shot`). It exits 1 on any failed step, `pageerror`, `console.error`, panel diagnostics banner, or dead (empty) body, and prints each result. Read its output and the final screenshot before showing the dev. Run it with real clicks on every control the board offers, not just a load check: this caught a focus refresh swallowing the first click that a plain tab missed.
- **Verify through the panel's real route.** Default `--route panel` builds the document with the app's own `buildPreviewDocumentHtml` (transpiled from `<project>/src/views/sessions/preview-panel-document.ts`, or `--panel-doc <ts>`), POSTs it to the running Conductor app at `http://127.0.0.1:27182/hooks/preview-render`, and drives `GET /hooks/preview-render/<id>` in the sandboxed iframe. A theme-picker board passed a hand-made `data:` iframe with every interaction green and then rendered dead in the panel ("we should make sure the /mockup actually works when you hand it over to me", Joe, 2026-10-20). `--route local` (srcdoc, no server) exists for when Conductor is down; if you use it, say the panel route was not exercised. If the endpoint is unreachable the script exits 3 rather than silently falling back.
- **Gotcha, `</body>`:** never put a literal `</body>`, `<head` or `<html` inside an inline script or comment of a pushed page. The panel splices its diagnostics `<script>` into the raw text at `</body>`, so a string holding it closes the board's own script early and everything after it silently dies. Build such strings at runtime (`'<' + '/body>'`). Both scripts fail on it.
- **Gotcha, clipboard:** the sandbox denies `navigator.clipboard`, so a copy button throws in the panel. Stub it in the board (`navigator.clipboard ??= { writeText: async () => {} }`, or wrap the call in try/catch) and show the copied text in the UI instead; verify-board reports the throw as a `pageerror`.
- **Gotcha, CSS order:** the bundled real CSS loads AFTER the board's own `<style>`, so a board override with equal specificity silently loses. Prefix every board override with the component's root class (`.view-drafts .card {...}`, not `.card {...}`), and confirm with an `evaluate`-style computed-style check or by reading the shot.
- Scratch files follow step 8 disposal: delete the `.src.html`, `.ts`, generated `.html` and plan file once the dev has seen the board (unattended: file the todo listing them).

`test_board_scripts.cjs` in this folder exercises both scripts on a generated sample board (`BOARD_PROJECT=<project with vite> node test_board_scripts.cjs`).

## Breaking a rejection loop (icon/logo rounds)

After 2 rounds of icon/logo concepts get rejected with no specific, actionable feedback (just "I
hate these" / "ugly", not "make X bigger" or "try blue instead"), stop generating another round
blind. Ask a diagnostic question card that splits the critique into execution / subject / palette
/ reference-style, so precise answers surface without the dev needing to already know what they
want - a reference-image ask or a tool switch is not the escalation, the question card is. Keep
the hand-coded SVG flow as the default for the first round or two; this is the escalation point,
not a ban on the technique. (Hubbub favicon session, 2026-08-01: a reference-image ask and an
AI-tool pivot both failed to break a 4-round rejection deadlock; the question card broke it in the
same session, using neither.)

When re-showing icon concepts after a rejected round, include the previously-rejected version as
an explicit labelled baseline alongside the new ones, not just new variants shown in isolation.
Also render a solid-black silhouette of each icon concept: a shape that reads at a glance in
silhouette is doing the actual work, color and detail can hide a weak base shape.

## Dark-mode / forced-theme extension guard

Preview pages are frequently already dark-themed by design (matching the target app), and a browser dark-mode extension re-processing an already-dark page mangles the colors the dev is trying to judge. Every preview page's `<head>` gets:

```html
<meta name="color-scheme" content="dark">
<meta name="darkreader-lock">
```

`darkreader-lock` is Dark Reader's own documented opt-out (the extension checks for this exact meta tag and skips processing the page entirely - source: darkreader/darkreader GitHub). `color-scheme` is the general browser signal (native form controls/scrollbars render dark, and some other forced-dark implementations respect it too) - include both, since the dev may run a different extension than Dark Reader. If the dev names a specific different plugin, verify its actual opt-out mechanism instead of assuming this one covers it.

## Rules

- No dedicated `mockup-style.md` convention file. When real components exist, the existing codebase already IS the style reference. When falling back to the standalone file, Tailwind CDN + Kenney icons is the default - no extra file needed for that either.
- Never wire a standalone-file mockup into real implementation code, even if it looked exactly right - rebuild it clean.
- Don't skip the brainstorm gate because the ask "sounds simple" - that judgment call is `/brainstorm`'s to make, not `/mockup`'s. Step 1's three-condition exemption is the ONLY sanctioned skip, and only when disclosed in the response.
- Don't skip the Staging section because the real-component branch felt like it should be "just render the real thing" - an under-staged real-component preview is worse than a well-staged standalone one; the dev is judging what they can see, not which branch produced it.
