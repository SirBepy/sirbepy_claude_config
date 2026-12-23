<!-- Claim before executing: .claude/todos/.claims/ per refs/ai-todos-format.md -->
<!-- duplicate-checked: pc-1356 (ticket moves) and pc-1256 (feed 401s) never mention thread, parent or reply -->
# kickoff.py: show comment thread ids and stop top-level replies to a thread question

**Type:** skill-improvement
**Origin:** dev
**Summary:** Make the Shortcut posting flow show which thread a question sits in, so a reply to a question can no longer land as a stray top-level comment.

## Why

Joe, 2026-11-23, sc-56680: a sub posted its reply to Johanna's question as a top-level comment. "this was very very bad, why didnt you respond in the thread, i now deleted your comment cuz it was embarassing". He then asked for a durable fix, not just a note.

## Goal

A reply to a ticket comment is posted under that comment's thread root by default, and the posting sub can see thread structure before posting.

## Context

- `kickoff.py story <id>` prints comments without ids or parent ids (checked 2026-11-23: output shows only date and author), so a sub cannot tell Johanna's question sat under Stevan's root comment 56838.
- The brief said "top-level (no --parent)" and the sub followed it literally. The brief was written without looking at nesting.
- `kickoff.py comment --parent` already exists and works (comment 56870 posted with `--parent 56838`). Shortcut allows one nesting level only (project memory shortcut-comment-reply-one-level-deep).
- Project memory saved: feedback_answer_in_the_thread_not_top_level.md in the zng-app memory dir.

## Approach

1. `kickoff.py story`: print each comment's id and, for replies, its parent id (e.g. `C 56857 (reply to 56838) 2026-11-20 21:32 johannachen:`).
2. `kickoff.py comment`: add `--reply-to <comment id>`, which resolves the thread root itself (root = parent_id or the id), so callers never compute it. Warn on stderr, do not block, when posting top-level while the newest comment is a question or a reply in a thread.
3. zng-kickoff SKILL.md and the post-comment brief template: "a reply answers a comment: name the comment id it answers and use --reply-to; top-level only for a new topic". After posting, call write_draft `sent` for the draft.

## Acceptance

- `kickoff.py story 56680` shows ids and parents.
- `kickoff.py comment 56680 --reply-to 56857 --body-file ...` lands under root 56838.
- The skill text says replies go in the thread.

## Notes

- Done 2026-12-23: story prints comment ids and (reply to <root>); comment --reply-to resolves the thread root, top-level warns on stderr after a question or thread reply; SKILL.md says replies go in the thread and mark the draft sent. Tested, red-check confirmed.
