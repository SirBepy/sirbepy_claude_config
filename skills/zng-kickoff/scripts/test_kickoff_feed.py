import contextlib
import io
import os
import sys
import tempfile
import types
import urllib.error
import urllib.parse
import urllib.request
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kickoff  # noqa: E402
import kickoff_core  # noqa: E402
import kickoff_feed  # noqa: E402
from kickoff_testlib import run, http_error, FakeResponse, StateDirCase  # noqa: E402


class StoryOf(unittest.TestCase):
    def test_prefers_story_action_over_reference(self):
        e = {'actions': [{'entity_type': 'story', 'id': 1, 'name': 'A'}],
             'references': [{'entity_type': 'story', 'id': 2, 'name': 'B'}]}
        self.assertEqual(kickoff_feed.story_of(e), (1, 'A'))

    def test_falls_back_to_int_primary_id(self):
        self.assertEqual(kickoff_feed.story_of({'primary_id': 7}), (7, None))

    def test_unresolvable_event(self):
        self.assertEqual(kickoff_feed.story_of({'primary_id': 'x'}), (None, None))


class HandledMarks(unittest.TestCase):
    def test_handle_records_a_mark_per_story(self):
        with tempfile.TemporaryDirectory() as root:
            orig = kickoff_core.STATE_DIR
            kickoff_core.STATE_DIR = root
            try:
                run(kickoff.cmd_handle, story_ids=['56481', '56423'], note='answered')
                handled = kickoff_core.load('feed.json', {})['handled']
                self.assertEqual(sorted(handled), ['56423', '56481'])
                self.assertEqual(handled['56481']['note'], 'answered')
            finally:
                kickoff_core.STATE_DIR = orig


class FeedAuthRetry(StateDirCase):
    def setUp(self):
        super().setUp()
        self.seen = []

    def urlopen(self, *statuses):
        queue = list(statuses)

        def fake(req, timeout=None):
            self.seen.append(req.get_header('User-agent'))
            status = queue.pop(0)
            if status != 200:
                raise http_error(status)
            return FakeResponse(b'{"data": [], "start": null}')
        return mock.patch.object(urllib.request, 'urlopen', fake)

    def feed(self):
        self.out = io.StringIO()
        env = {'SHORTCUT_SID': 'abc', 'SHORTCUT_TENANT_ORG': 'o', 'SHORTCUT_TENANT_WS': 'w'}
        with mock.patch.object(kickoff_core, 'env', lambda: env), contextlib.redirect_stdout(self.out):
            kickoff.cmd_feed(types.SimpleNamespace(days=1))
        return self.out.getvalue()

    def test_first_401_retries_once_with_the_full_header_set(self):
        with self.urlopen(401, 200):
            out = self.feed()
        self.assertIn('fetched 0 events', out)
        self.assertEqual(self.seen[0], None)
        self.assertIn('Mozilla', self.seen[1])

    def test_two_401s_report_a_dead_cookie(self):
        with self.urlopen(401, 401):
            with self.assertRaises(SystemExit):
                self.feed()
        self.assertEqual(len(self.seen), 2)
        self.assertIn('SHORTCUT_SID is dead', self.out.getvalue())

    def test_a_500_is_not_retried(self):
        with self.urlopen(500):
            with self.assertRaises(SystemExit):
                self.feed()
        self.assertEqual(len(self.seen), 1)


class FeedPageCap(StateDirCase):
    OLD_MARK = '2026-01-01T00:00:00.000Z'

    def feed_with_pages(self, start):
        kickoff_core.save('feed.json', {'high_water': self.OLD_MARK, 'events': {}, 'handled': {}})
        newest = kickoff_core.iso(kickoff_core.now_utc())
        calls = []

        def page(before, cookie, org, ws, full=False):
            calls.append(before)
            n = len(calls)
            return {'data': [{'id': f'e{n}', 'changed_at': newest}], 'start': start}
        env = {'SHORTCUT_SID': 'abc', 'SHORTCUT_TENANT_ORG': 'o', 'SHORTCUT_TENANT_WS': 'w'}
        with mock.patch.object(kickoff_feed, 'fetch_page', page), mock.patch.object(kickoff_core, 'env', lambda: env):
            out = run(kickoff.cmd_feed, days=1)
        return out, calls, newest

    def test_cap_hit_warns_and_keeps_the_old_high_water(self):
        out, calls, _ = self.feed_with_pages('2026-06-01T00:00:00.000Z')
        self.assertEqual(len(calls), kickoff_core.FEED_MAX_PAGES)
        self.assertIn('WARNING', out)
        self.assertEqual(kickoff_core.load('feed.json', {})['high_water'], self.OLD_MARK)

    def test_reaching_the_mark_advances_the_high_water(self):
        out, calls, newest = self.feed_with_pages(self.OLD_MARK)
        self.assertEqual(len(calls), 1)
        self.assertNotIn('WARNING', out)
        self.assertEqual(kickoff_core.load('feed.json', {})['high_water'], newest)

    def test_a_capped_walk_resumes_below_its_cursor_and_then_advances(self):
        kickoff_core.save('feed.json', {'high_water': self.OLD_MARK, 'events': {}, 'handled': {}})
        newest = kickoff_core.iso(kickoff_core.now_utc())
        calls = []
        env = {'SHORTCUT_SID': 'abc', 'SHORTCUT_TENANT_ORG': 'o', 'SHORTCUT_TENANT_WS': 'w'}

        def descending(before, cookie, org, ws, full=False):
            calls.append(before)
            n = len(calls)
            return {'data': [{'id': f'e{n}', 'changed_at': newest}], 'start': f'2026-09-{(n % 28) + 1:02d}T00:00:00.000Z'}

        def finishing(before, cookie, org, ws, full=False):
            calls.append(before)
            return {'data': [{'id': 'last', 'changed_at': newest}], 'start': self.OLD_MARK}
        with mock.patch.object(kickoff_core, 'env', lambda: env):
            with mock.patch.object(kickoff_feed, 'fetch_page', descending):
                run(kickoff.cmd_feed, days=1)
            cursor = kickoff_core.load('feed.json', {})['resume_before']
            self.assertTrue(cursor)
            calls.clear()
            with mock.patch.object(kickoff_feed, 'fetch_page', finishing):
                out = run(kickoff.cmd_feed, days=1)
        self.assertEqual(calls, [cursor])
        self.assertNotIn('WARNING', out)
        saved = kickoff_core.load('feed.json', {})
        self.assertEqual(saved['high_water'], newest)
        self.assertIsNone(saved['resume_before'])


def feed_event(eid, story, member='someone', at='2026-11-02T10:00:00.000Z', reasons=(), actions=()):
    return {'id': eid, 'changed_at': at, 'member_id': member, 'actor_name': 'A',
            'reasons': [{'reason': r} for r in reasons], 'actions': list(actions),
            'references': [{'entity_type': 'story', 'id': story, 'name': f'Story {story}'}]}


class AggregateTickets(unittest.TestCase):
    def test_dev_authored_events_do_not_count_as_activity(self):
        t = kickoff_feed.aggregate_tickets([feed_event('1', 5, member=kickoff_core.DEV_UUID)])['5']
        self.assertEqual(t['last'], '')

    def test_last_is_the_newest_non_dev_event(self):
        events = [feed_event('1', 5, at='2026-11-01T00:00:00.000Z'),
                  feed_event('2', 5, at='2026-11-02T00:00:00.000Z'),
                  feed_event('3', 5, member=kickoff_core.DEV_UUID, at='2026-11-03T00:00:00.000Z')]
        self.assertEqual(kickoff_feed.aggregate_tickets(events)['5']['last'], '2026-11-02T00:00:00.000Z')

    def test_comments_collect_and_flag_a_dev_mention(self):
        comment = {'entity_type': 'story-comment', 'action': 'create', 'text': 'hi\nthere', 'mention_ids': [kickoff_core.DEV_UUID]}
        t = kickoff_feed.aggregate_tickets([feed_event('1', 5, actions=[comment])])['5']
        self.assertEqual(len(t['comments']), 1)
        self.assertTrue(t['comments'][0][2])
        self.assertEqual(t['comments'][0][3], 'hi there')

    def test_noise_only_is_followers_and_group_assignment_without_comments(self):
        noisy = kickoff_feed.aggregate_tickets([feed_event('1', 5, reasons=['follower'])])['5']
        self.assertTrue(kickoff_feed.is_noise_only(noisy))
        real = kickoff_feed.aggregate_tickets([feed_event('2', 6, reasons=['follower', 'mention'])])['6']
        self.assertFalse(kickoff_feed.is_noise_only(real))


if __name__ == '__main__':
    unittest.main()
