import contextlib
import io
import os
import sys
import time
import types
import urllib.error
import urllib.parse
import urllib.request
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kickoff  # noqa: E402
import kickoff_core  # noqa: E402
import kickoff_story  # noqa: E402
import kickoff_tickets  # noqa: E402
from kickoff_testlib import run, http_error, StateDirCase  # noqa: E402


class PickableTickets(StateDirCase):
    def story(self, sid, name):
        return {'id': sid, 'name': name, 'workflow_state_id': 1, 'owner_ids': [], 'created_at': kickoff_core.iso(kickoff_core.now_utc()),
                'updated_at': kickoff_core.iso(kickoff_core.now_utc()), 'estimate': None}

    def run_tickets(self, owner_hits, title_hits):
        def api_get(path, token):
            if path == '/workflows':
                return [{'states': [{'id': 1, 'name': 'Backlog'}]}]
            if path == '/members':
                return []
            query = urllib.parse.parse_qs(urllib.parse.urlparse(path).query)['query'][0]
            return {'data': owner_hits if query.startswith('owner:') else title_hits, 'next': None}
        with mock.patch.object(kickoff_core, 'api_get', api_get), mock.patch.object(kickoff_core, 'env', lambda: {'SHORTCUT_API_TOKEN': 't'}):
            return run(kickoff.cmd_tickets)

    def test_fuzzy_title_hit_without_a_frontend_word_is_filtered(self):
        out = self.run_tickets([], [self.story(1, 'Send feedback email'), self.story(2, 'FE: new loan screen'),
                                    self.story(3, 'Web App banner'), self.story(4, 'Frontend cleanup')])
        self.assertNotIn('#1 ', out)
        for sid in ('#2 ', '#3 ', '#4 '):
            self.assertIn(sid, out)

    def test_owner_query_hit_is_kept_whatever_its_title(self):
        out = self.run_tickets([self.story(1, 'Send feedback email')], [])
        self.assertIn('#1 ', out)

    def test_be_titles_are_still_dropped_for_owner_hits(self):
        out = self.run_tickets([self.story(1, 'Implement BE endpoint')], [])
        self.assertNotIn('#1 ', out)


class MineCommand(unittest.TestCase):
    def story(self, sid, state, owners=(kickoff_core.DEV_UUID,), updated='2026-11-10T09:00:00Z'):
        return {'id': sid, 'name': f'Title {sid}', 'workflow_state_id': state, 'owner_ids': list(owners), 'updated_at': updated}

    def run_mine(self, hits, state='In Progress'):
        queries = []

        def api_get(path, token):
            if path == '/workflows':
                return [{'states': [{'id': 1, 'name': 'In Progress'}, {'id': 2, 'name': 'In Progress Review '}]}]
            queries.append(urllib.parse.parse_qs(urllib.parse.urlparse(path).query)['query'][0])
            return {'data': hits, 'next': None}
        with mock.patch.object(kickoff_core, 'api_get', api_get), mock.patch.object(kickoff_core, 'env', lambda: {'SHORTCUT_API_TOKEN': 't'}):
            return run(kickoff.cmd_mine, state=state), queries

    def test_lists_only_the_devs_stories_in_exactly_that_state_oldest_first(self):
        out, queries = self.run_mine([self.story(1, 1, updated='2026-11-12T00:00:00Z'), self.story(2, 2),
                                      self.story(3, 1, owners=('someone-else',)), self.story(4, 1)])
        self.assertEqual(out.splitlines(), ['#4 2026-11-10 | Title 4', '#1 2026-11-12 | Title 1',
                                            '2 stories owned by josipmui in In Progress'])
        self.assertIn('owner:josipmui', queries[0])
        self.assertIn('state:"In Progress"', queries[0])

    def test_an_unknown_state_name_fails_instead_of_printing_a_false_zero(self):
        with self.assertRaises(SystemExit):
            self.run_mine([self.story(1, 1)], state='in progress')

    def test_prints_a_zero_count_when_nothing_matches(self):
        out, _ = self.run_mine([])
        self.assertEqual(out.strip(), '0 stories owned by josipmui in In Progress')


class SearchCap(unittest.TestCase):
    def pages(self, per_page, more):
        def api_get(path, token):
            return {'data': [{'id': 1}] * per_page, 'next': '/api/v3/search/stories?page=2' if more else None}
        return api_get

    def test_a_walk_cut_at_the_cap_with_a_next_page_is_flagged_truncated(self):
        with mock.patch.object(kickoff_core, 'api_get', self.pages(25, True)):
            hits, truncated = kickoff_tickets.search_capped('t', 'q', cap=50)
        self.assertEqual((len(hits), truncated), (50, True))

    def test_a_walk_that_ends_on_its_own_is_not_truncated(self):
        with mock.patch.object(kickoff_core, 'api_get', self.pages(25, False)):
            self.assertEqual(kickoff_tickets.search_capped('t', 'q', cap=50)[1], False)

    def test_mine_warns_on_stderr_when_the_list_is_cut_short(self):
        err = io.StringIO()
        with mock.patch.object(kickoff_core, 'api_get', lambda path, token: [{'states': [{'id': 1, 'name': 'Done'}]}] if path == '/workflows'
                               else {'data': [], 'next': '/api/v3/search/stories?page=2'}), \
                mock.patch.object(kickoff_core, 'env', lambda: {'SHORTCUT_API_TOKEN': 't'}), \
                mock.patch.object(kickoff_tickets, 'search_capped', lambda *a, **k: ([], True)), contextlib.redirect_stderr(err):
            run(kickoff.cmd_mine, state='Done')
        self.assertIn('incomplete', err.getvalue())


class LiveComments(unittest.TestCase):
    def test_drops_deleted_comments_and_sorts_by_created_at(self):
        story = {'comments': [{'id': 3, 'created_at': '2026-11-03'}, {'id': 1}, {'id': 2, 'created_at': '2026-11-02', 'deleted': True},
                              {'id': 4, 'created_at': '2026-11-01'}]}
        self.assertEqual([c['id'] for c in kickoff_core.live_comments(story)], [1, 4, 3])
        self.assertEqual(kickoff_core.live_comments({}), [])


class EligibleCommand(unittest.TestCase):
    def story(self, sid, name='FE: thing', state=2, **kw):
        base = {'id': sid, 'name': name, 'workflow_state_id': state, 'owner_ids': [kickoff_core.DEV_UUID], 'updated_at': '2026-11-10T09:00:00Z',
                'story_type': 'feature', 'custom_fields': [], 'comments': [], 'story_links': []}
        base.update(kw)
        return base

    def field(self, field_id, value):
        return {'field_id': field_id, 'value': value}

    def run_eligible(self, hits, histories=None):
        def api_get(path, token):
            if path == '/workflows':
                return [{'states': [{'id': 1, 'name': 'Backlog'}, {'id': 2, 'name': 'To Do'}, {'id': 3, 'name': 'In Progress'}]}]
            if path == '/members':
                return [{'id': 'qa', 'profile': {'mention_name': 'lenar'}}]
            if path.endswith('/history'):
                return (histories or {}).get(int(path.split('/')[2]), [])
            return {'data': hits, 'next': None}
        with mock.patch.object(kickoff_core, 'api_get', api_get), mock.patch.object(kickoff_core, 'env', lambda: {'SHORTCUT_API_TOKEN': 't'}), \
                mock.patch.object(time, 'sleep'):
            return run(kickoff.cmd_eligible)

    def test_counts_only_the_devs_unblocked_fe_stories_in_backlog_or_to_do(self):
        hits = [self.story(1), self.story(2, state=1), self.story(3, state=3), self.story(4, owner_ids=['someone']),
                self.story(5, blocked=True), self.story(6, name='BE: endpoint'),
                self.story(7, custom_fields=[self.field(kickoff_tickets.FIELD_SKILL_SET, 'Backend')])]
        out = self.run_eligible(hits)
        self.assertIn('2 eligible', out)
        self.assertIn('excluded blocked: 1 (#5)', out)
        self.assertIn('excluded BE-only: 2 (#6, #7)', out)
        for gone in ('#3 ', '#4 '):
            self.assertNotIn(gone, out)

    def test_a_story_blocked_by_an_open_story_is_excluded_but_not_by_a_done_one(self):
        link = lambda state: {'verb': 'blocks', 'object_id': 1, 'subject_id': 9, 'subject_workflow_state_id': state}
        self.assertEqual(kickoff_tickets.exclusion_of(self.story(1, story_links=[link(500018254)])), 'blocked')
        self.assertIsNone(kickoff_tickets.exclusion_of(self.story(1, story_links=[link(500018258)])))

    def test_splits_counts_by_repo_from_the_technical_area_and_by_bucket(self):
        area = lambda v: [self.field(kickoff_tickets.FIELD_TECH_AREA, v)]
        hits = [self.story(1, name='Biller group page', custom_fields=area('Biller Portal')),
                self.story(2, name='Add page-viewed event', custom_fields=area('Web App')),
                self.story(3, name='Fix padding', story_type='bug', custom_fields=area('Web App') + [self.field(kickoff_tickets.FIELD_PRIORITY, 'Low')]),
                self.story(4, name='Fix crash', story_type='bug', custom_fields=area('Admin Portal') + [self.field(kickoff_tickets.FIELD_PRIORITY, 'High')])]
        out = self.run_eligible(hits)
        self.assertIn('by repo: zng-admin 1, zng-app 2, zng-biller 1', out)
        self.assertIn('HP bugs 1, MP/LP bugs 1, Partner/Biller Enablement 1, events 1', out)

    def test_flags_a_qa_bounce_from_history_and_a_comment_waiting_on_the_dev(self):
        history = [{'changed_at': '2026-11-20T10:00:00Z', 'actions': [
            {'entity_type': 'story', 'changes': {'workflow_state_id': {'old': kickoff_tickets.TESTING_STATE_ID, 'new': 500018254}}}]}]
        comment = {'author_id': 'qa', 'created_at': '2026-11-24T17:00:00Z', 'text': 'still broken'}
        out = self.run_eligible([self.story(1, comments=[comment]), self.story(2)], {1: history})
        self.assertIn('QA-bounced 2026-11-20; last comment from lenar 2026-11-24', out)
        self.assertIn('QA-bounced among them: 1', out)

    def test_a_deleted_teammate_comment_does_not_count_as_waiting_on_the_dev(self):
        mine = {'author_id': kickoff_core.DEV_UUID, 'created_at': '2026-11-23T17:00:00Z', 'text': 'on it'}
        gone = {'author_id': 'qa', 'created_at': '2026-11-24T17:00:00Z', 'text': 'oops', 'deleted': True}
        out = self.run_eligible([self.story(1, comments=[gone, mine])])
        self.assertNotIn('last comment from', out)

    def test_flags_a_story_whose_latest_comments_say_it_is_blocked_without_excluding_it(self):
        old = {'author_id': 'qa', 'created_at': '2026-06-02T10:00:00Z', 'text': 'There is no early payoff screen yet, so this is waiting on design.'}
        fine = {'author_id': kickoff_core.DEV_UUID, 'created_at': '2026-11-02T10:00:00Z', 'text': 'Looks good, picking up.'}
        out = self.run_eligible([self.story(1, comments=[old]), self.story(2, comments=[fine])])
        self.assertIn('2 eligible', out)
        flagged = out.split('#1 ')[1].split('#2 ')[0]
        self.assertIn('MAYBE BLOCKED, read before picking (2026-06-02', flagged)
        self.assertNotIn('MAYBE BLOCKED', out.split('#2 ')[1])

    def test_a_blocked_hint_only_reads_the_last_few_comments(self):
        blocked = {'created_at': '2026-01-01T00:00:00Z', 'text': 'blocked on BE'}
        later = [{'created_at': f'2026-02-0{i}T00:00:00Z', 'text': 'fine'} for i in range(1, 4)]
        self.assertEqual(kickoff_tickets.blocked_hint([blocked] + later), '')
        self.assertTrue(kickoff_tickets.blocked_hint(later + [blocked]).startswith('2026-01-01'))

    def test_a_link_without_the_blockers_state_does_not_block(self):
        link = {'verb': 'blocks', 'object_id': 1, 'subject_id': 9}
        self.assertIsNone(kickoff_tickets.exclusion_of(self.story(1, story_links=[link])))

    def test_blocker_flag_title_and_database_area_exclude(self):
        db = [self.field(kickoff_tickets.FIELD_TECH_AREA, 'Database')]
        self.assertEqual(kickoff_tickets.exclusion_of(self.story(1, blocker=True)), 'blocked')
        self.assertEqual(kickoff_tickets.exclusion_of(self.story(2, name='Implement BE thing')), 'BE-only')
        self.assertEqual(kickoff_tickets.exclusion_of(self.story(3, custom_fields=db)), 'BE-only')

    def test_a_title_that_merely_says_admin_is_not_the_admin_repo(self):
        self.assertEqual(kickoff_tickets.repo_of(self.story(1, name='FE: show admin-set fee')), 'zng-app')
        self.assertEqual(kickoff_tickets.repo_of(self.story(2, name='AP: Loans table')), 'zng-admin')
        self.assertEqual(kickoff_tickets.repo_of(self.story(3, name='Tidy things')), 'unknown')

    def test_history_failure_means_no_bounce_flag_not_a_crash(self):
        def api_get(path, token):
            if path == '/workflows':
                return [{'states': [{'id': 2, 'name': 'To Do'}]}]
            if path == '/members':
                return []
            if path.endswith('/history'):
                raise http_error(500)
            return {'data': [self.story(1)], 'next': None}
        with mock.patch.object(kickoff_core, 'api_get', api_get), mock.patch.object(kickoff_core, 'env', lambda: {'SHORTCUT_API_TOKEN': 't'}):
            out = run(kickoff.cmd_eligible)
        self.assertIn('1 eligible', out)
        self.assertIn('QA-bounced among them: 0', out)

    def test_a_move_out_of_testing_to_done_is_not_a_bounce(self):
        history = [{'changed_at': '2026-11-20T10:00:00Z', 'actions': [
            {'entity_type': 'story', 'changes': {'workflow_state_id': {'old': kickoff_tickets.TESTING_STATE_ID, 'new': 500018258}}}]}]
        self.assertEqual(kickoff_tickets.bounced_at(history), '')

    def test_a_move_out_of_testing_to_ready_for_deploy_is_not_a_bounce(self):
        history = [{'changed_at': '2026-11-20T10:00:00Z', 'actions': [
            {'entity_type': 'story', 'changes': {'workflow_state_id': {'old': kickoff_tickets.TESTING_STATE_ID, 'new': 500018659}}}]}]
        self.assertEqual(kickoff_tickets.bounced_at(history), '')

    def test_eligible_states_are_the_unstarted_states(self):
        self.assertEqual(kickoff_tickets.ELIGIBLE_STATES, kickoff_core.UNSTARTED_STATES)

    def test_history_is_capped_and_paced_and_the_skip_is_reported(self):
        calls, slept = [], []

        def api_get(path, token):
            if path == '/workflows':
                return [{'states': [{'id': 2, 'name': 'To Do'}]}]
            if path == '/members':
                return []
            if path.endswith('/history'):
                calls.append(path)
                return []
            return {'data': [self.story(i) for i in range(1, 6)], 'next': None}
        with mock.patch.object(kickoff_core, 'api_get', api_get), mock.patch.object(kickoff_core, 'env', lambda: {'SHORTCUT_API_TOKEN': 't'}), \
                mock.patch.object(kickoff_tickets, 'HISTORY_MAX_CALLS', 3), mock.patch.object(time, 'sleep', slept.append):
            out = run(kickoff.cmd_eligible)
        self.assertEqual(len(calls), 3)
        self.assertEqual(slept, [kickoff_tickets.HISTORY_PAUSE_S] * 2)  # between calls, never before the first
        self.assertIn('5 eligible', out)
        self.assertIn('bounce check skipped for the 2 oldest-updated stories', out)

    def test_a_move_into_testing_is_not_a_bounce(self):
        history = [{'changed_at': '2026-11-20T10:00:00Z', 'actions': [
            {'entity_type': 'story', 'changes': {'workflow_state_id': {'old': 500018255, 'new': kickoff_tickets.TESTING_STATE_ID}}}]}]
        self.assertEqual(kickoff_tickets.bounced_at(history), '')

    def test_prints_a_zero_count_when_nothing_matches(self):
        self.assertIn('0 eligible', self.run_eligible([]))


class TicketUndismiss(StateDirCase):
    def dismissed(self):
        return kickoff_core.load('tickets.json', {})

    def test_undismiss_removes_the_entry_so_the_ticket_is_pickable_again(self):
        kickoff_core.save('tickets.json', {'56621': {'updated_at': 'x', 'reason': 'x', 'at': 'y'},
                                      '56700': {'updated_at': 'x', 'reason': 'real', 'at': 'y'}})
        out = run(kickoff.cmd_ticket_undismiss, story_ids=['56621'])
        self.assertEqual(list(self.dismissed()), ['56700'])
        self.assertIn('undismissed: 56621', out)

    def test_an_id_that_was_never_dismissed_is_reported_and_changes_nothing(self):
        kickoff_core.save('tickets.json', {'56700': {'updated_at': 'x', 'reason': 'real', 'at': 'y'}})
        out = run(kickoff.cmd_ticket_undismiss, story_ids=['56621', '56700'])
        self.assertIn('not dismissed: 56621', out)
        self.assertIn('undismissed: 56700', out)
        self.assertEqual(self.dismissed(), {})

    def test_needs_no_token_and_no_network(self):
        kickoff_core.save('tickets.json', {'5': {'updated_at': 'x', 'reason': 'x', 'at': 'y'}})
        with mock.patch.object(kickoff_core, 'env', side_effect=AssertionError('token read')), \
                mock.patch.object(kickoff_core, 'api_get', side_effect=AssertionError('network')):
            run(kickoff.cmd_ticket_undismiss, story_ids=['5'])
        self.assertEqual(self.dismissed(), {})

    def test_cli_registers_ticket_undismiss_with_one_or_more_ids(self):
        with mock.patch.object(sys, 'argv', ['kickoff.py', 'ticket-undismiss', '1', '2']), \
                mock.patch.object(kickoff, 'cmd_ticket_undismiss') as fn:
            kickoff.main()
        self.assertEqual(fn.call_args[0][0].story_ids, ['1', '2'])


class StoryCommand(unittest.TestCase):
    ALICE, BOB = 'uuid-alice', 'uuid-bob'

    def story(self, sid, **extra):
        s = {'id': sid, 'name': f'Title {sid}', 'workflow_state_id': 7, 'owner_ids': [self.ALICE],
             'requested_by_id': self.BOB, 'epic_id': 9, 'blocked': True, 'blocker': False, 'estimate': 3,
             'created_at': '2026-10-01T00:00:00Z', 'updated_at': '2026-10-02T00:00:00Z',
             'story_links': [{'subject_id': sid, 'object_id': 11111, 'verb': 'blocks'}],
             'description': 'Body line one\nBody line two',
             'comments': [{'id': 102, 'parent_id': 101, 'author_id': self.BOB, 'text': 'second', 'created_at': '2026-10-03T09:30:00Z'},
                          {'id': 101, 'parent_id': None, 'author_id': self.ALICE, 'text': 'first', 'created_at': '2026-10-02T08:00:00Z'},
                          {'id': 100, 'author_id': self.ALICE, 'text': 'GONE', 'created_at': '2026-10-02T09:00:00Z', 'deleted': True},
                          {'id': 103, 'author_id': 'uuid-unknown', 'text': 'third', 'created_at': '2026-10-04T10:00:00Z'}]}
        s.update(extra)
        return s

    def story_cmd(self, ids, stories=None, tokens=None):
        stories = stories or {}
        calls = []

        def api_get(path, token):
            calls.append(path)
            if tokens is not None:
                tokens.append(token)
            if path == '/workflows':
                return [{'states': [{'id': 7, 'name': 'In Progress '}]}]
            if path == '/members':
                return [{'id': self.ALICE, 'profile': {'mention_name': 'alice'}},
                        {'id': self.BOB, 'profile': {'mention_name': 'bob'}}]
            if path == '/epics/9':
                return {'name': 'Big Epic'}
            if path.startswith('/stories/'):
                sid = path.split('/')[2]
                if sid in stories:
                    raise http_error(stories[sid])
                return self.story(int(sid))
            raise AssertionError(path)
        with mock.patch.object(kickoff_core, 'api_get', api_get), mock.patch.object(kickoff_core, 'env', lambda: {'SHORTCUT_API_TOKEN': 'sekrit-token'}):
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    kickoff.cmd_story(types.SimpleNamespace(story_ids=ids))
            except SystemExit as e:
                buf.write(f'EXIT {e.code}')
        return buf.getvalue(), calls

    def test_two_tickets_print_with_named_state_people_epic_and_links(self):
        out, calls = self.story_cmd(['56503', '56238'])
        for sid in ('#56503 Title 56503', '#56238 Title 56238'):
            self.assertIn(sid, out)
        self.assertEqual(out.count('state: In Progress |'), 2)
        self.assertIn('owners: alice | requester: bob', out)
        self.assertIn('epic: Big Epic (epic 9)', out)
        self.assertIn('blocked: True', out)
        self.assertIn('link: #56503 blocks #11111', out)
        self.assertIn('Body line two', out)
        self.assertEqual(calls.count('/workflows'), 1)
        self.assertEqual(calls.count('/members'), 1)

    def test_comments_are_chronological_with_author_and_date_and_skip_deleted(self):
        out, _ = self.story_cmd(['56503'])
        self.assertIn('comments: 3', out)
        self.assertIn('C 101 2026-10-02 08:00 alice:', out)
        self.assertIn('C 103 2026-10-04 10:00 ?:', out)
        self.assertNotIn('GONE', out)
        self.assertLess(out.index('first'), out.index('second'))
        self.assertLess(out.index('second'), out.index('third'))

    def test_comment_ids_and_the_parent_of_a_reply_are_printed(self):
        out, _ = self.story_cmd(['56503'])
        self.assertIn('C 102 (reply to 101) 2026-10-03 09:30 bob:', out)
        self.assertNotIn('C 101 (reply to', out)
        self.assertNotIn('C 103 (reply to', out)

    def test_non_digit_id_is_rejected_before_any_request(self):
        out, calls = self.story_cmd(['56503', '../members'])
        self.assertIn('digits only', out)
        self.assertIn('EXIT 1', out)
        self.assertEqual(calls, [])

    def test_long_description_is_truncated(self):
        long = 'x' * (kickoff_story.STORY_DESC_MAX + 50)
        with mock.patch.object(kickoff_core, 'api_get', lambda p, t: {'/workflows': [], '/members': []}.get(p) if p in ('/workflows', '/members')
                               else self.story(1, description=long, epic_id=None)):
            with mock.patch.object(kickoff_core, 'env', lambda: {'SHORTCUT_API_TOKEN': 't'}):
                out = run(kickoff.cmd_story, story_ids=['1'])
        self.assertIn('[+50 chars]', out)
        self.assertNotIn('x' * (kickoff_story.STORY_DESC_MAX + 1), out)

    def test_http_error_on_one_ticket_still_prints_the_rest_then_exits_nonzero(self):
        out, _ = self.story_cmd(['404', '56503'], stories={'404': 404})
        self.assertIn('#404: HTTP 404', out)
        self.assertIn('#56503 Title 56503', out)
        self.assertIn('EXIT 1', out)

    def test_token_is_sent_but_never_printed(self):
        tokens = []
        out, _ = self.story_cmd(['56503'], tokens=tokens)
        self.assertIn('sekrit-token', tokens)
        self.assertNotIn('sekrit-token', out)

    def test_cli_registers_story_with_one_or_more_ids(self):
        with mock.patch.object(sys, 'argv', ['kickoff.py', 'story', '1', '2']), \
                mock.patch.object(kickoff, 'cmd_story') as fn:
            kickoff.main()
        self.assertEqual(fn.call_args[0][0].story_ids, ['1', '2'])


if __name__ == '__main__':
    unittest.main()
