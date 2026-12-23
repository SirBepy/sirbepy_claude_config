<!-- duplicate-checked: pc-0041, pc-0247 and pc-1204 only share vocabulary (projects, pages); none is about building landing pages with the project-landing-page skill. -->
# pc-1405 - Landing pages for the rest of Joe's projects with /project-landing-page

**Type:** feature
**Origin:** dev
**Created:** 2026-12-02
**Summary:** Build a sirbepy.dev/<project> landing page for each real app or tool Joe owns, using the global `project-landing-page` skill, when he needs something to work on.

## Why

/conductor and /hubbub landing pages were built on 2026-12-02 (site repo `sirbepy.github.io`, branch work from sub 8f12de68). Joe asked for the same for his other projects but said "dont add a todo anywhere for now, just add a todo in the global ~/.claude folder to remind me to do it eventually". It is a pick-up-when-bored item, not urgent.

## Goal

Run `/project-landing-page` per project, one at a time. Candidate list (real apps and tools, not games, forks or client repos): server_supervisor, sirbepy_tauri_kit, countoff, cueline, pomalo, pomodoro-overlay, productivity_tracker, flashcards, mindful, mod-updater, no_sleep, windows_taskbar_widgets, joes_tabs, video_script_assistant, shop-scraper, rodge, green_screen, mass_send_message, asset-vault, sirbepy_assistant. Joe decides which are worth a page.

## Context

- Skill: `C:\Users\tecno\.claude\skills\project-landing-page\SKILL.md`. Data-driven: one `src/data/landingPages/<slug>.js` per project plus a page entry in the site repo; `_template.js` documents every optional block.
- Screenshots land in `C:\Users\tecno\Desktop\Projects\job-hunt\.for_bepy\project-shots\<project>\` and are reusable for decks.
- Joe's feedback that shaped the skill: variants first in /preview with toggles, no pill buttons, hover-only popovers, hold-a-shot shows it full-window, no real name in the footer.

## Decided

- 2026-12-23 (Joe, /finish-todos card): do not run now. Possibly soon, but only after all the actually important todos are done. Renamed from pc-1390 (the id collided with pc-1390-friday-hubstaff-send).

## Notes

- 2026-12-23: Joe said "we could potentially work on this soon, but first let's do all the actually important to-dos." Stays open, low priority.
