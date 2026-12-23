<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
# Remember teammates' GitHub usernames and shared projects in the memory bank

**Type:** task
**Origin:** dev
**Summary:** Claude should already know who Joe's collaborators are (for example Dane is GitHub danecrljen) instead of asking Joe for their username.

## Why

Joe, 2026-12-23, in the knjigovodstvo main chat, when asked for Dane's GitHub username: "idk why ur asking me bro, u can literally look it up. we shared some projects together, if u dont remember them, i think one was dashboard-a or rodge. add a todo in ~/.claude that this kind of thing should be remembered in our memory bank".

## Goal

People facts Claude can look up (a teammate's GitHub username, the repos they share with Joe, their role) are saved once in the global vault person file and found by the next session without asking Joe.

## Context

- 2026-12-23 Claude asked Joe twice (a card, then a typed question) for Dane's username. The answer was one command: `gh api repos/SirBepy/dashboard-a/collaborators --jq '.[].login'` and the same for `SirBepy/rodge` both list `SirBepy` and `danecrljen`. Result: Dane = `danecrljen`, invited to `SirBepy/knjigovodstvo` with write access the same day.
- The vault person-file schema and the `/people` skill exist (`refs/global-knowledge-vault.md`). UNVERIFIED whether the person schema has a GitHub username field: check the file first.
- Related rule already in CLAUDE.md: "Unsure who Joe means by a name or role word: /people, never guess".

## Approach

1. Check `refs/global-knowledge-vault.md` and the Dane person file in `C:\Users\tecno\Documents\ObsidianVault\`. Add a github username field and a shared repos line if missing, with the evidence above.
2. Add to the `/people` skill and the Questions rule in CLAUDE.md: before asking Joe for a person's handle, email-free identifiers or shared repos, look it up with `gh api` on the repos Joe shares with them (collaborators list) and record the result in the person file.
3. Consider a save-step check: when Claude resolves a person's handle by lookup, write it to the vault in the same turn.

## Acceptance

- A fresh session asked "invite Dane to repo X" finds `danecrljen` without asking Joe.
- The Dane person file carries the username and the repos with a date and the command that proved it.
- No private data (email) is added to the vault beyond what the schema already holds.
