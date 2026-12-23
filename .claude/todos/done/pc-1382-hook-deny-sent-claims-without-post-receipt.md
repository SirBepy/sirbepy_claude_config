<!-- Claim before executing: .claims/ per refs/ai-todos-format.md -->
<!-- duplicate-checked: grepped todos and done/ for posted, sent claim, receipt; pc-1329 (urllib bypass) and pc-1217 (night window) guard posting itself, none guard a claim that a post happened -->
# Hook: deny a send_message that says a ticket post was sent or is posting, without a receipt

**Type:** task
**Origin:** ai
**Summary:** A PreToolUse hook on mcp__cc_conductor__send_message should deny text that says posted, posting, sent or replied about an sc-N, unless this session has a matching receipt: a kickoff.py comment result, or a sub finish whose verdict says Posted.

## Why

- 2026-11-20, sc-56680: the zng-app hub told Joe "The reply to Stevan is posting now" 7 s after a bare subchat send, with no receipt. The post did not happen for 10 hours, and Joe asked "is it that i just cant trust you anymore?"
- Postmortem: C:\Users\tecno\AppData\Roaming\claude-conductor\preview-history.versions\7664255a-0848-4fb1-abf5-ae4987f8aa29-v1.html, fix 5.
- Fixes 1-4 and 7 are code fixes in the Conductor repo (sub "sub writes notice fixes", 2026-11-21). This one is the model-side guard that covers any future path.
- Joe asked for it on 2026-11-20: "we gotta make sure things like this stop happening".

## Approach

1. Read the existing hooks in C:\Users\tecno\.claude\hooks\ for the transcript-scan pattern (outbound-verify hooks already match kickoff.py calls).
2. Match the claim words near an sc-N or a story URL in the send_message text and verdict.
3. Look back in the session transcript for a kickoff.py comment tool result for that story, or a subchat finish rider with a Posted verdict. Deny with a one-line fix when neither exists.
4. Write a test_*.py that fails without the hook.

## Acceptance

- "posting now" about sc-N with no receipt is denied. The same text after a successful kickoff.py comment passes.

## Notes

- 2026-12-23 (/finish-todos G4): hooks/send-message-receipt-guard.py (PreToolUse on send_message, settings.json entry added before the em-dash-guard one) denies a posted/posting/sent/replied/commented claim within 80 chars of an sc-N or story URL unless the transcript holds a receipt for that story: a successful kickoff.py comment/describe result, a successful Shortcut comment tool result, or a hand-back line saying Posted that names the story. Negated or planned wording (not posted, will be posted) passes. Fails closed: no or unreadable transcript denies; an internal error denies only when the text already holds a claim. Receipt is any time in the session, not tied to the specific post. post_message and finish_subchat text are not guarded. Tests in hooks/test_send_message_receipt_guard.py, red-checked.
