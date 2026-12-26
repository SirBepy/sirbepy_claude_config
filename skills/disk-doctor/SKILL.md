---
name: disk-doctor
description: Use when the dev asks what to delete or how to free disk space. Cleanup scan; Claude deletes only approved items.
argument-hint: "(no args - just scan and advise)"
---

# /disk-doctor — Self-Improving Disk Cleanup Advisor

OS-aware cleanup scan. You **advise**, and delete only the items the dev approves one by one on a card (`gate.md`); the dev runs every other delete. The actual scan logic, scan commands, NEVER-TOUCH / KNOWN-SAFE lists, and SCAN LOG all live in a per-platform file. This file is just the router.

## Step 1 — Detect the platform

The environment block at session start states the platform (`win32` = Windows, `darwin` = macOS).

## Step 2 — Load and follow the matching platform file

- **Windows (`win32`)** → Read `windows.md` (in this skill folder) and follow it exactly.
- **macOS (`darwin`)** → Read `macos.md` (in this skill folder) and follow it exactly.
- Any other OS → tell the dev there is no platform file yet and offer to scaffold one from an existing file.

**Speed rule (the dev, 2026-12-23: a scan ran over an hour with no card, "i cant live like htis"):** the first approval card must appear within 5 to 10 minutes and the whole scan finish well under 20. On Windows that means running `quick-scan.ps1` yourself (3 to 4 minutes measured), not dispatching a scout that walks trees one command at a time; `windows.md` "Fast path" has the budget. Never leave a scan command without a timeout, and cut anything still running at minute 10.

Each platform file is fully self-contained: it owns its scan commands, output rules, self-improvement rule, and its own NEVER-TOUCH / KNOWN-SAFE / SCAN LOG sections.

For "is anything orphaned / what is eating my RAM" specifically (Windows), run `skills/disk-doctor/orphan-audit.ps1` - advise-only, reports top consumers, chromium window vs process count, and rootless processes.

## Step 3 — Self-improvement edits go in the platform file

When invoked as `/disk-doctor`, any NEVER-TOUCH / KNOWN-SAFE / SCAN LOG additions are appended directly to the **platform file you loaded** (`windows.md` or `macos.md`), no confirmation step. Never edit this router file for scan findings.
