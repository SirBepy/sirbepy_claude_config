<!-- Claim before executing: .claude/todos/.claims/ per close/ai-todos-format.md -->
<!-- cleanup: last-checked 2026-11-21, complexity=HARD, worth=4, reconfirm-count=1, content-hash=933ea5b3 -->
<!-- duplicate-checked: no existing todo mentions invoice-cinnamon or eposlovanje (grep 2026-11-10). -->
# invoice-cinnamon: send the two monthly emails to Cinnamon

**Type:** skill-improvement
**Origin:** dev
**Summary:** Add step 3 of Joe's invoicing flow to `/invoice-cinnamon`: the two emails to Cinnamon Agency carrying the Clockify export and the invoice PDF, in the template his past emails use.

## Goal

After `invoice.py send`, the skill drafts both emails from Joe's own past Cinnamon emails, with `data/<M>/Clockify_Time_Report_Summary_*.pdf` and `data/<M>/<number>.pdf` attached, and gets them to Joe (or sends them, once he decides that).

## Context

Joe, 2026-11-10, in the vault chat that built the skill: step 3 "is to send two emails to Cinnamon Agency. You will soon have access to Raj, so that step can come later... With Raj, you will be able to read my previous emails and see what these emails look like when I would be sending them to Cinnamon, and what template you should be using." "Raj" was a voice-typing slip for **rodge** (Joe, same chat): `C:\Users\tecno\Desktop\Projects\rodge`, whose MCP reads his mail and has `draft_new_mail`, which writes a Gmail draft he then sends himself from rodge. Read 2026-11-10: rodge's specs list attachments as out of scope (`docs/superpowers/specs/2026-11-06-mcp-design.md:290` "Plain text only: no HTML, no attachments", `2026-11-10-send-from-rodge-design.md:84` "Sending without the person's click (an MCP send tool), scheduled sending, attachments"). Both emails need a PDF attached, so this needs either attachment support added to rodge's `draft_new_mail` (a rodge change, its own repo and backlog) or Joe attaching the two PDFs by hand to a rodge-made draft.

Until this lands, SKILL.md step 6 tells Joe which files to attach by hand.

Update 2026-11-11: the rodge MCP now attaches local files (`draft_new_mail`, then `upload_to_draft` + `curl -T`), and the October 2026 pair was made that way from tabsxlabs@gmail.com. Pattern confirmed from his sent mail via `search_gmail`: a NEW mail each month (not a reply), from tabsxlabs@gmail.com, no cc.
- To `rm@cinnamon.agency`, subject `Clockify - Tabs Labs - <M>.<YYYY>` (month without leading zero), Clockify PDF only.
- To `invoicing@cinnamon.agency`, subject `Tabs Labs - <M>.<YYYY>`, Clockify PDF plus the invoice PDF (January's was named `001-1-1_vizualizacija.pdf`).
- The exact 2026 bodies, pasted by Joe on 2026-11-11, are now in the skill's SKILL.md step 6. A first October pair that paraphrased them was rejected by Joe and redone.
Step 6 now drafts both mails; what is left here is wiring it into a single scripted step and the first-Saturday run (pc-1347). Reading his Sent mail text is a rodge gap, filed on rodge's pc-0148 item 1.

## Approach

1. Once the rodge MCP is connected here, ask Joe: add attachments to rodge's `draft_new_mail`, or text-only drafts he attaches to.
2. Find his last few emails to Cinnamon about invoices (subject, recipients, wording, which attachment goes in which email).
3. Add a step to SKILL.md that drafts both from that template; keep the send gate the same as the invoice gate.
