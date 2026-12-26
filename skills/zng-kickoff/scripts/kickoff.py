"""State + fetch helper for /zng-kickoff. Run with `python -I`; it sets its own UTF-8 stdout.

Subcommands:
  leftovers                         unpushed commits, dirty files and todo claims per ZNG repo, then
                                    the unsent drafts every chat in the project left
  drafts                            just the unsent-drafts part of leftovers
  feed [--days N] [--show-answered] fetch Shortcut activity newer than the last run, print tickets
                                    with activity after their handled mark. A teammate comment settled by a later
                                    state move (RESOLVED) is hidden and recorded as a handled mark; --show-answered
                                    lists the hidden ones with the reason
  handle <story_id>... [--note T]   mark tickets handled; they resurface only on newer activity
  answered <story_id>... --channel C [--note T]
                                    handled, plus record that the dev answered outside Shortcut (C: slack,
                                    call, in-person, ...). Copied drafts that name the ticket do this on their own.
  todos                             per-repo counts, plus todos that are new or changed since triage
  todo-verdict <repo> <file> <urgent|not-urgent> [--reason T]
  tickets                           pickable unstarted FE tickets, minus dismissed-and-unchanged ones
  ticket-dismiss <story_id>... --reason T
  ticket-undismiss <story_id>...    undo a dismissal (state file only, no network)
  sentry-disposition <issue_id>:<count>... --disposition D [--reason T]
                                    record a Sentry disposition (D: fixed, wont-fix, blocked-upstream, noise) with
                                    the event count seen now; Invoke-SentryTriage.ps1 hides the issue until it
                                    regresses or its count jumps past that count
  mine --state NAME                 read-only: the dev's own stories in one workflow state, oldest update first;
                                    warns on stderr when the search stopped at 500 with more on offer
  eligible                          read-only: the dev's pickable stories (Backlog / To Do, not blocked, not BE-only) with
                                    repo, priority, bucket and QA-bounce flags, then counts by repo and bucket
  story <story_id>...               read-only: print each ticket with named state, owners, requester,
                                    epic, links, description and every comment with its id, parent id (for
                                    a reply), author and date
  comment <story_id> --body-file P [--reply-to <comment_id> | --parent <comment_id>] [--approved-at ISO]
                                    post P (UTF-8, sent as is) as a comment; prints the new comment id.
                                    --reply-to names the comment being answered and posts under its thread
                                    root; a top-level post warns on stderr when the newest comment (not the
                                    dev's) is a question or a thread reply
  describe <story_id> --body-file P [--approved-at ISO]
                                    replace the description with P; prints the story id and updated_at
                                    comment, describe and create (per --relates story) refuse, exit 1, when anyone but the
                                    dev commented, moved or re-described the story after the text was approved.
                                    The approval time is the outbound-verify hook's record for the text;
                                    --approved-at (never a future time) only fills in when there is no record,
                                    and must be the real verification time. Otherwise verify again.
  move <story_id>... --state <id|exact name>
                                    set the workflow state; prints old -> new per story
  create --title T --body-file P [--owner MENTION] [--state <id|exact name>] [--epic ID]
         [--type feature|bug|chore] [--label NAME]... [--relates STORY_ID]...
                                    create a story in the ZNG ENG team (default state To Do, type feature);
                                    prints the new id and its app URL, then links each --relates
  The token is read inside the script. comment, describe and create are gated by the outbound-verify hook.
  create and describe are transport only: invoke /ticket first (skills/ticket/SKILL.md); a ticket body
  never holds an "Ask" section, an open question, or a "confirm X / ask Y before building" line.

State lives in ~/.claude/state/zng-kickoff/ (gitignored, machine-local).
"""
import argparse
import os
import sys

# `python -I` leaves the script's folder off sys.path, and the subcommands live in siblings.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kickoff_core  # noqa: E402
import kickoff_tickets  # noqa: E402
from kickoff_drafts import cmd_leftovers, cmd_drafts  # noqa: E402
from kickoff_feed import cmd_feed, cmd_handle  # noqa: E402
from kickoff_todos import cmd_todos, cmd_todo_verdict  # noqa: E402
from kickoff_tickets import (cmd_tickets, cmd_mine, cmd_eligible, cmd_ticket_dismiss,  # noqa: E402
                             cmd_ticket_undismiss, cmd_sentry_disposition)
from kickoff_story import cmd_story  # noqa: E402
from kickoff_writes import cmd_comment, cmd_describe, cmd_move, cmd_create, body_key  # noqa: E402,F401  (body_key: hooks/test_outbound_verify_guard.py)


def utf8_stdout(stream):
    # `python -I` ignores PYTHONIOENCODING, and a piped Windows stdout is cp1250 here, so one
    # arrow or emoji in a comment or ticket title would crash the whole run mid-print.
    stream.reconfigure(encoding='utf-8', errors='replace')


def main():
    utf8_stdout(sys.stdout)
    p = argparse.ArgumentParser(allow_abbrev=False)
    sub = p.add_subparsers(dest='cmd', required=True)
    sub.add_parser('leftovers').set_defaults(fn=cmd_leftovers)
    sub.add_parser('drafts').set_defaults(fn=cmd_drafts)
    f = sub.add_parser('feed')
    f.add_argument('--days', type=int, default=3, help='first-run lookback only')
    f.add_argument('--show-answered', action='store_true')
    f.set_defaults(fn=cmd_feed)
    h = sub.add_parser('handle')
    h.add_argument('story_ids', nargs='+')
    h.add_argument('--note')
    h.set_defaults(fn=cmd_handle)
    a = sub.add_parser('answered')
    a.add_argument('story_ids', nargs='+')
    a.add_argument('--channel', required=True)
    a.add_argument('--note')
    a.set_defaults(fn=cmd_handle)
    sub.add_parser('todos').set_defaults(fn=cmd_todos)
    v = sub.add_parser('todo-verdict')
    v.add_argument('repo', choices=kickoff_core.REPOS)
    v.add_argument('file', help='todo filename, or its numeric id')
    v.add_argument('verdict', choices=['urgent', 'not-urgent'])
    v.add_argument('--reason')
    v.set_defaults(fn=cmd_todo_verdict)
    sub.add_parser('tickets').set_defaults(fn=cmd_tickets)
    sub.add_parser('eligible').set_defaults(fn=cmd_eligible)
    mi = sub.add_parser('mine')
    mi.add_argument('--state', required=True, help='exact workflow state name, e.g. "In Progress"')
    mi.set_defaults(fn=cmd_mine)
    st = sub.add_parser('story')
    st.add_argument('story_ids', nargs='+')
    st.set_defaults(fn=cmd_story)
    approved_help = 'ISO time the text was verified; used only when the hook left no approval record for it'
    # allow_abbrev=False: the outbound hook only sees the exact `--body-file`, so `--body` must not alias it.
    c = sub.add_parser('comment', allow_abbrev=False)
    c.add_argument('story_id')
    c.add_argument('--body-file', required=True)
    c.add_argument('--parent', help='id of the thread root to reply under (prefer --reply-to)')
    c.add_argument('--reply-to', help='id of the comment this answers; the script finds its thread root')
    c.add_argument('--approved-at', help=approved_help)
    c.set_defaults(fn=cmd_comment)
    de = sub.add_parser('describe', allow_abbrev=False)
    de.add_argument('story_id')
    de.add_argument('--body-file', required=True)
    de.add_argument('--approved-at', help=approved_help)
    de.set_defaults(fn=cmd_describe)
    mv = sub.add_parser('move', allow_abbrev=False)
    mv.add_argument('story_ids', nargs='+')
    mv.add_argument('--state', required=True, help='workflow state id or exact state name')
    mv.set_defaults(fn=cmd_move)
    cr = sub.add_parser('create', allow_abbrev=False)
    cr.add_argument('--title', required=True)
    cr.add_argument('--body-file', required=True)
    cr.add_argument('--owner', help='mention name, e.g. josipmui')
    cr.add_argument('--state', help='workflow state id or exact state name (default: ENG To Do)')
    cr.add_argument('--epic', help='epic id')
    cr.add_argument('--type', choices=['feature', 'bug', 'chore'], default='feature')
    cr.add_argument('--label', action='append', default=[], help='label name, repeatable')
    cr.add_argument('--relates', action='append', default=[], help='story id to link with "relates to", repeatable')
    cr.add_argument('--approved-at', help=approved_help)
    cr.set_defaults(fn=cmd_create)
    d =sub.add_parser('ticket-dismiss')
    d.add_argument('story_ids', nargs='+')
    d.add_argument('--reason', required=True)
    d.set_defaults(fn=cmd_ticket_dismiss)
    ud = sub.add_parser('ticket-undismiss')
    ud.add_argument('story_ids', nargs='+')
    ud.set_defaults(fn=cmd_ticket_undismiss)
    sd = sub.add_parser('sentry-disposition')
    sd.add_argument('issues', nargs='+', help='<numeric issue id>:<event count now>')
    sd.add_argument('--disposition', required=True, choices=kickoff_tickets.SENTRY_DISPOSITIONS)
    sd.add_argument('--reason')
    sd.set_defaults(fn=cmd_sentry_disposition)
    args = p.parse_args()
    args.fn(args)


if __name__ == '__main__':
    main()
