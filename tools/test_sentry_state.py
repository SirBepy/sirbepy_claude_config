"""Tests for scripts/SentryState.ps1 (snapshot merge, disposition resurfacing) and
kickoff.py's sentry-disposition writer. Run directly: python tools/test_sentry_state.py

The PowerShell half runs under pwsh and is skipped when pwsh is absent.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HELPER = os.path.join(ROOT, 'scripts', 'SentryState.ps1')
sys.path.insert(0, os.path.join(ROOT, 'skills', 'zng-kickoff', 'scripts'))
import kickoff  # noqa: E402
import kickoff_core  # noqa: E402

PWSH = shutil.which('pwsh') or shutil.which('pwsh', path=os.path.expanduser('~/.local/bin'))


def pwsh(body, env=None):
    script = f". '{HELPER}'\n{body}"
    r = subprocess.run([PWSH, '-NoProfile', '-NonInteractive', '-Command', script],
                       capture_output=True, text=True, env={**os.environ, **(env or {})})
    if r.returncode != 0:
        raise AssertionError(r.stderr + r.stdout)
    return r.stdout.strip()


@unittest.skipUnless(PWSH, 'pwsh not installed')
class MergeSnapshot(unittest.TestCase):
    def test_failed_project_keeps_its_previous_entries(self):
        out = pwsh("""
$prev = @{ '1' = @{ count = 5; project = 'zng-app' }; '2' = @{ count = 7; project = 'zng-admin' } }
$issues = @([pscustomobject]@{ id = '9'; events = 3; project = 'zng-app' })
$m = Merge-SentrySnapshot $prev $issues @('zng-app') $true
($m.Keys | Sort-Object) -join ','
$m['2'].count
""")
        # issue 1 resolved in a healthy project (dropped), issue 2 belongs to the failed one (kept)
        self.assertEqual(out.split(), ['2,9', '7'])

    def test_unmatched_slug_keeps_entries_too(self):
        out = pwsh("""
$prev = @{ '4' = @{ count = 2; project = 'zng-biller' } }
$m = Merge-SentrySnapshot $prev @() @('zng-app', 'zng-admin') $true
$m.Keys -join ','
""")
        self.assertEqual(out, '4')

    def test_all_projects_ok_replaces_everything(self):
        out = pwsh("""
$prev = @{ '4' = @{ count = 2; project = 'zng-app' } }
$issues = @([pscustomobject]@{ id = '5'; events = 8; project = 'zng-app' })
$m = Merge-SentrySnapshot $prev $issues @('zng-app') $false
$m.Keys -join ','
""")
        self.assertEqual(out, '5')

    def test_legacy_int_entry_is_kept_only_when_something_failed(self):
        out = pwsh("""
$prev = @{ '4' = @{ count = 2; project = $null } }
$a = Merge-SentrySnapshot $prev @() @('zng-app') $true
$b = Merge-SentrySnapshot $prev @() @('zng-app') $false
"$($a.Count) $($b.Count)"
""")
        self.assertEqual(out, '1 0')

    def test_a_fetch_that_hit_the_cap_counts_as_partial(self):
        out = pwsh("""
$a = Test-SentryFetchTruncated 'https://sentry.io/next' $false
$b = Test-SentryFetchTruncated $null $false
$c = Test-SentryFetchTruncated 'https://sentry.io/next' $true
"$a $b $c"
""")
        self.assertEqual(out, 'True False False')

    def test_read_snapshot_accepts_legacy_and_new_format(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'snap.json')
            with open(path, 'w') as f:
                json.dump({'1': 12, '2': {'count': 3, 'project': 'zng-app'}}, f)
            out = pwsh(f"""
$s = Read-SentrySnapshot '{path}'
"$($s['1'].count)|$($s['1'].project)|$($s['2'].count)|$($s['2'].project)"
""")
        self.assertEqual(out, '12||3|zng-app')


@unittest.skipUnless(PWSH, 'pwsh not installed')
class Resurface(unittest.TestCase):
    def check(self, base, events, regr):
        flag = '$true' if regr else '$false'
        return pwsh(f"Test-SentryResurfaced ([pscustomobject]@{{ count = {base} }}) {events} {flag}") == 'True'

    def test_unchanged_stays_hidden(self):
        self.assertFalse(self.check(40, 45, False))

    def test_count_jump_resurfaces(self):
        self.assertTrue(self.check(40, 60, False))
        self.assertTrue(self.check(3, 13, False))

    def test_small_issue_needs_the_ten_event_floor(self):
        self.assertFalse(self.check(3, 12, False))

    def test_regression_resurfaces(self):
        self.assertTrue(self.check(40, 40, True))

    def test_disposition_file_round_trip_via_kickoff_writer(self):
        with tempfile.TemporaryDirectory() as d:
            orig = kickoff_core.STATE_DIR
            kickoff_core.STATE_DIR = d
            try:
                kickoff.cmd_sentry_disposition(types.SimpleNamespace(
                    issues=['123:40'], disposition='noise', reason='extension'))
            finally:
                kickoff_core.STATE_DIR = orig
            out = pwsh("""
$d = Read-SentryDispositions (Get-SentryDispositionPath)
"$($d['123'].disposition) $($d['123'].count)"
""", env={'ZNG_KICKOFF_STATE_DIR': d})
        self.assertEqual(out, 'noise 40')


class KickoffWriter(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.orig = kickoff_core.STATE_DIR
        kickoff_core.STATE_DIR = self.tmp.name

    def tearDown(self):
        kickoff_core.STATE_DIR = self.orig
        self.tmp.cleanup()

    def run_cmd(self, issues):
        kickoff.cmd_sentry_disposition(types.SimpleNamespace(issues=issues, disposition='wont-fix', reason=None))

    def test_records_count_and_disposition(self):
        self.run_cmd(['7:12', '8:3'])
        store = kickoff_core.load('sentry.json', {})
        self.assertEqual(store['7']['count'], 12)
        self.assertEqual(store['8']['disposition'], 'wont-fix')

    def test_later_call_keeps_earlier_entries(self):
        self.run_cmd(['7:12'])
        self.run_cmd(['8:3'])
        self.assertEqual(sorted(kickoff_core.load('sentry.json', {})), ['7', '8'])

    def test_rejects_a_spec_without_a_count(self):
        with self.assertRaises(SystemExit):
            self.run_cmd(['7'])


if __name__ == '__main__':
    unittest.main()
