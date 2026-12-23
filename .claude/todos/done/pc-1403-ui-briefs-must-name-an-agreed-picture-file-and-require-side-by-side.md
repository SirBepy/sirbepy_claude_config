<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
# UI briefs that build an agreed design name a picture FILE and require an agreed-vs-built side by side

**Type:** rule
**Origin:** dev
**Summary:** A UI brief that builds a design Joe approved names a committed picture file of it and needs an agreed|built side by side per state, so a wrong build cannot pass review.

## Why

Joe, 2026-12-17, about the built Plan card in Claude Conductor (an empty header band, a 420px stopgap height, grey unsticky section lines, Done not dimmed, no queued arrow): "this is not the design we agreed on and its very very very bad that it was never caught". An audit (Conductor sub plan-card-agreed-vs-built-audit) found 13 gaps; the agreed page was never in any build sub's reach, because it lived only as a preview slug and a planner transcript line. Joe approved this rule on the audit's answer card.

## Context

- The Conductor memory built-ui-must-be-compared-to-the-agreed-picture holds the incident.
- This is global work (the rule belongs in `~/.claude/CLAUDE.md` "Design exists = match it" and `refs/ui-polish.md`). Do NOT start it from a project session unless Joe says so there.

## Rule to add

- A UI brief that builds an agreed design names a FILE of the agreed picture (a committed `docs/design/*.html` or PNG). Never only a preview slug or a transcript line: preview pages vanish from the store.
- Its done_when needs an agreed | built side by side per state, each opened with Read, and the reviewer gets those pairs, asked where built differs from agreed.
- A design sub writes its approved page to `docs/design/` before it finishes.
- A markup-only round may not reach a release before its look round lands. A stopgap gets a screenshot like any other UI change.

## Acceptance

The "Design exists = match it" bullet and `refs/ui-polish.md` carry the four lines above, and a UI brief written afterwards names a picture file and a side-by-side.
