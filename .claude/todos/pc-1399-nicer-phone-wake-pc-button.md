<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
# Make the phone "Wake PC" button look and feel better

**Type:** task
**Origin:** dev
**Summary:** The one-tap Wake PC button on Joe's phone looks and feels better than the plain HTTP Shortcuts one.

## Why

Joe, 2026-12-08: improving the button on the phone is not that important, "we could add that as a to-do and then look into it later".

## Goal

Look into a nicer phone button or small app for waking the PC.

## Context

Today it is an HTTP Shortcuts shortcut: WireGuard tunnel `home` on, FRITZ!Box TR-064 Wake-on-LAN request, tunnel off. Source: `C:\Users\tecno\.claude\.for_bepy\wake-pc-shortcut.json`. Original build: `.claude/todos/done/pc-1062-finish-remote-wake-on-lan-via-fritzbox-wireguard.md`. A daily 12:00 power-on through the BIOS RTC alarm was chosen the same day and does not need the phone.

## Approach

Compare restyling the HTTP Shortcuts widget with a small own app, and show Joe the options before building.

## Acceptance

- Joe picks a look and one tap still wakes the PC from mobile data.

## Decided

- 2026-12-23 (Joe, /finish-todos card): restyle the HTTP Shortcuts widget; mockup first, Joe picks the look.

## Notes

- 2026-12-23: Joe chose to restyle the HTTP Shortcuts widget, mockup first.
- 2026-12-23: mockup built at `.claude/todos/notes/1399-wake-pc-widget-mockup.html`: three looks (A square tile, B wide pill with subtitle, C dark tile with ring). Icon image, name and colour only; no live state or custom motion in HTTP Shortcuts.

## Open questions

- Joe picks A, B or C. Then his physical step on the phone: set the icon, colour and name on the Wake PC shortcut and re-add the widget, then check one tap still wakes the PC on mobile data. Not applied from here.
