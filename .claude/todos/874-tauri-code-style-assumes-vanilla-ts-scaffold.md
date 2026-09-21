<!-- Claim before executing: .claude/todos/.claims/ per close/ai-todos-format.md -->
<!-- duplicate-checked -->
# code-style/tauri.md assumes the vanilla-TS/lit-html scaffold; React Tauri forks mismatch it

**Type:** skill-improvement
**Origin:** ai

## Goal

A Tauri project whose frontend is React (or any non-lit-html stack) gets applicable
code-style guidance instead of a greenfield template that never described it.

## Context

Surfaced by a /code-check pass in bepys-video-editor (2026-09-21, a Clypra fork: Tauri +
React 19 + Zustand). `~/.claude/code-style/tauri.md` prescribes vanilla TS + lit-html,
`src/views/<view>/`, `src/shared/formatters.ts`, plain per-feature CSS - a scaffold spec.
The fork's real architecture is `src/components/`, `src/lib/<domain>/`, Zustand stores,
Tailwind classes. The reviewer had to spend a step deciding the doc does not bind, and a
less careful pass could have filed bogus "move formatters to src/shared" findings.

## Approach

Either (a) add a scope note at the top of tauri.md ("this describes the preferred
GREENFIELD scaffold; for an existing/forked codebase, follow its established structure -
only the Rust module rules and the ~300-line split rule carry over"), or (b) split the
file into stack-detection variants (tauri-lit.md vs tauri-react.md). (a) is one paragraph
and probably enough.

## Acceptance

- A code-check/convention pass on a React-based Tauri repo can cite tauri.md's own text to
  conclude which rules bind, without judgment-call reconciliation.
