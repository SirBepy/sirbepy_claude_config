<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
<!-- cleanup: last-checked 2026-11-21, complexity=HARD, worth=6, reconfirm-count=1, content-hash=33f9dbb3 -->
# Run Playwright e2e browsers on the Mac via mac-pw when the Mac is awake

**Type:** skill-improvement
**Origin:** dev
**Summary:** The e2e skills run Playwright tests with their browsers on Joe's MacBook (through C:\Users\tecno\mac-pw\mac-pw.ps1) whenever the Mac is reachable, so the PC's RAM and CPU are spared.

## Why

Joe, 2026-11-18 (ObsidianVault chat "MacBook as PC helper", session 1b41f079): he wants the MacBook to take over "processes like tests, automated tests, or just general random little servers for testing", without cloning projects on the Mac. On the plan card he picked "Tests without cloning" for Playwright and chose claude_usage_in_taskbar as the first project.

## Goal

When a session runs a Playwright suite (the `/e2e`, `/flutter-e2e`, `/test-report` paths and the push pipeline's e2e step), it uses `mac-pw.ps1` instead of `npx playwright test` if the Mac answers on SSH, and falls back to the local run when it does not.

## Context

- `C:\Users\tecno\mac-pw\mac-pw.ps1` (written 2026-11-18): reads the project's Playwright version (`npx --no-install playwright --version`), installs that exact version once into `~/pw-server/<version>` on the Mac, starts `playwright run-server --host 127.0.0.1` over an SSH session with `-L` port forwarding (nothing listens on the LAN), sets `PW_TEST_CONNECT_WS_ENDPOINT` and `PW_TEST_CONNECT_EXPOSE_NETWORK=<loopback>`, runs `npx playwright test <args>`, then kills the tunnel and the remote server by port.
- Verified 2026-11-18 on claude_usage_in_taskbar (Playwright 1.61.1): 3 view-harness specs ran with up to 8 browser processes on the Mac and none on the PC. 6 passed and 2 failed in `theme-picker.view.spec.ts`. The same 2 fail on a plain local run too, so the failures existed before and aren't caused by the Mac. The project's vite dev server on the PC was reached via exposeNetwork with no config change. No ssh, vite or run-server processes were left over afterwards.
- Playwright versions per project on 2026-11-18: claude_usage_in_taskbar 1.61.1, fibo 1.63 (client repo, needs Joe's OK there), cueline 1.63.0, rodge 1.64.1, dashboard-a 1.64.1, revaire-platform 1.63.0. Each version costs about 20 MB on the Mac plus a shared browser cache (539 MB after the first one).
- Mac facts: vault memory `reference_macbook_helper_mac_cam.md` (user josipmuzic, Bonjour name, IP fallback, lid closed = asleep).
- Related Conductor todo for subs on the Mac: claude_usage_in_taskbar `pc-1782`.

## Approach

1. In the e2e skill(s), before a Playwright run: `ssh -o BatchMode=yes -o ConnectTimeout=3 josipmuzic@<mac> true`. If that works, call `mac-pw.ps1 <same args>`. Otherwise run locally as today.
2. Let a project opt out (some suites need a headed browser or local GPU), e.g. a line in the project CLAUDE.md.
3. Flutter web e2e (`/flutter-e2e`) uses Playwright too: check whether it goes through `playwright test` or a custom launcher before wiring it.

## Acceptance

- With the Mac awake, a `/e2e` run in claude_usage_in_taskbar shows browser processes on the Mac and none on the PC, with the same pass/fail result as a local run.
- With the Mac asleep, the same run works locally with no extra wait beyond the 3 s probe.
- No leftover ssh tunnel or remote run-server after either path.
