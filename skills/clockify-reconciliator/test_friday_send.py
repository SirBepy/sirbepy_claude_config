#!/usr/bin/env python3
"""Self-contained test for friday_send.py: builds a throwaway skill folder, never touches the real .friday/.

Run: python test_friday_send.py
"""
import datetime
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "friday_send.py"
FRIDAY = "2026-12-04"
MON, SUN = "2026-11-30", "2026-12-06"
PNG_NAME = f"hubstaff-weekly-{MON}_to_{SUN}.png"


def run(skill: Path, *args):
    env = dict(os.environ, CLOCKIFY_SKILL_DIR=str(skill))
    p = subprocess.run([sys.executable, str(SCRIPT), *args], env=env, capture_output=True, text=True, timeout=30)
    return p.returncode, json.loads(p.stdout)


class FridaySend(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.skill = Path(self._tmp.name) / "skill"
        self.skill.mkdir()
        # The real settings and pool, so a broken real file fails this test.
        for name in ("friday.json", "openers.txt"):
            (self.skill / name).write_text((HERE / name).read_text(encoding="utf-8"), encoding="utf-8")
        self.shots = Path(self._tmp.name) / "shots"
        self.shots.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def pool(self):
        return [l.strip() for l in (self.skill / "openers.txt").read_text(encoding="utf-8").splitlines() if l.strip()]

    def send_n(self, n, start=datetime.date(2026, 12, 4)):
        got = []
        for i in range(n):
            day = (start + datetime.timedelta(days=7 * i)).isoformat()
            code, out = run(self.skill, "messages", "--date", day, "--commit")
            self.assertEqual(code, 0, out)
            got.append(out["messages"][1]["text"])
        return got

    # ---- settings and the real pool -----------------------------------------------------------

    def test_real_pool_is_about_forty_unique_and_has_joes_examples(self):
        pool = self.pool()
        self.assertGreaterEqual(len(pool), 38)
        self.assertEqual(len(pool), len(set(pool)))
        for joes in ("Heyo, evo schedulane poruke opet", "Evo schedulane poruke sa satima", "Evo vec sati za ovaj tjedan",
                     "Ej, evo schedulane poruke", "Eyo, evo ga"):
            self.assertIn(joes, pool)
        self.assertFalse(any(chr(8212) in o for o in pool), "no em dashes")

    def test_times_are_one_setting(self):
        code, s = run(self.skill, "settings")
        self.assertEqual((s["run_time"], s["send_time"]), ("15:30", "16:00"))

    def test_local_file_supplies_addresses_and_send_override(self):
        (self.skill / "friday.local.json").write_text(json.dumps(
            {"addresses": {"kristina": "k@example.com"}, "send": {"mode": "rodge"}}), encoding="utf-8")
        s = run(self.skill, "settings")[1]
        self.assertEqual(s["recipients"][0]["address"], "k@example.com")
        self.assertIsNone(s["recipients"][1]["address"])
        self.assertEqual(s["send"]["mode"], "rodge")

    # ---- message texts ------------------------------------------------------------------------

    def test_kristina_text_is_fixed_and_hrvoje_gets_an_opener(self):
        code, out = run(self.skill, "messages", "--date", FRIDAY)
        k, h = out["messages"]
        self.assertEqual(k["text"], "Bok Kristina\nEvo HubStaff screenshot sa satima za ovaj tjedan")
        self.assertIn(h["text"], self.pool())
        self.assertEqual(out["week"], f"{MON}..{SUN}")

    def test_preview_never_advances_the_cursor(self):
        a = run(self.skill, "messages", "--date", FRIDAY)[1]
        b = run(self.skill, "messages", "--date", FRIDAY)[1]
        self.assertEqual(a, b)
        self.assertFalse((self.skill / ".friday" / "opener-state.json").exists())
        run(self.skill, "dry-run", "--date", FRIDAY)
        self.assertFalse((self.skill / ".friday").exists(), "dry run writes nothing")

    # ---- rotation -----------------------------------------------------------------------------

    def test_no_repeat_until_every_opener_is_used(self):
        n = len(self.pool())
        got = self.send_n(n)
        self.assertEqual(sorted(got), sorted(self.pool()))

    def test_second_cycle_does_not_start_with_the_last_opener_and_stays_distinct(self):
        n = len(self.pool())
        got = self.send_n(2 * n)
        self.assertNotEqual(got[n - 1], got[n])
        self.assertEqual(sorted(got[n:]), sorted(self.pool()))

    def test_cursor_survives_a_new_process_and_skips_used(self):
        first = self.send_n(1)[0]
        state = json.loads((self.skill / ".friday" / "opener-state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["used"], [first])
        code, out = run(self.skill, "messages", "--date", "2026-12-11")
        self.assertNotEqual(out["messages"][1]["text"], first)

    def test_corrupt_state_starts_a_fresh_cycle(self):
        (self.skill / ".friday").mkdir()
        (self.skill / ".friday" / "opener-state.json").write_text("{nope", encoding="utf-8")
        code, out = run(self.skill, "messages", "--date", FRIDAY, "--commit")
        self.assertEqual(code, 0)
        self.assertIn(out["messages"][1]["text"], self.pool())

    def test_pool_edit_keeps_used_openers_used(self):
        self.send_n(3)
        used = json.loads((self.skill / ".friday" / "opener-state.json").read_text(encoding="utf-8"))["used"]
        extra = "Eyo, nova poruka za test"
        (self.skill / "openers.txt").write_text("\n".join(self.pool() + [extra]) + "\n", encoding="utf-8")
        more = self.send_n(len(self.pool()) - 3, start=datetime.date(2027, 1, 1))
        self.assertTrue(set(used).isdisjoint(more))
        self.assertIn(extra, more)

    # ---- the Friday run result and the 16:00 readiness check ---------------------------------

    def png(self, name=PNG_NAME, size=80 * 1024, mtime=None):
        p = self.shots / name
        p.write_bytes(b"\x89PNG" + b"0" * size)
        if mtime is not None:
            os.utime(p, (mtime, mtime))
        return p

    def record_ok(self, png):
        return run(self.skill, "record", "--date", FRIDAY, "--status", "ok", "--png", str(png), "--hours", "20.0")

    def fresh_mtime(self):
        return datetime.datetime(2026, 12, 4, 15, 40).timestamp()

    def test_ready_when_run_ok_and_png_fresh(self):
        self.record_ok(self.png(mtime=self.fresh_mtime()))
        code, out = run(self.skill, "check-ready", "--date", FRIDAY)
        self.assertEqual(code, 0, out)
        self.assertTrue(out["ready"])

    def test_verify_png_checks_the_file_without_a_record(self):
        good = self.png(mtime=self.fresh_mtime())
        code, out = run(self.skill, "verify-png", "--date", FRIDAY, "--png", str(good))
        self.assertEqual(code, 0, out)
        friday_named = self.png(name=f"hubstaff-weekly-{MON}_to_2026-12-04.png", mtime=self.fresh_mtime())
        code, out = run(self.skill, "verify-png", "--date", FRIDAY, "--png", str(friday_named))
        self.assertEqual(code, 1)
        self.assertIn("not this week's", out["reason"])
        self.assertFalse((self.skill / ".friday" / f"{FRIDAY}.json").exists(), "verify-png writes no record")

    def test_not_ready_when_no_run_recorded(self):
        code, out = run(self.skill, "check-ready", "--date", FRIDAY)
        self.assertEqual(code, 1)
        self.assertIn("did not record", out["reason"])

    def test_not_ready_when_run_failed_and_reason_is_passed_on(self):
        run(self.skill, "record", "--date", FRIDAY, "--status", "failed", "--reason", "HubStaff total 19h 30m vs Clockify 20h")
        code, out = run(self.skill, "check-ready", "--date", FRIDAY)
        self.assertEqual(code, 1)
        self.assertIn("19h 30m", out["reason"])

    def test_not_ready_for_a_stale_png(self):
        self.record_ok(self.png(mtime=datetime.datetime(2026, 11, 27, 15, 40).timestamp()))
        code, out = run(self.skill, "check-ready", "--date", FRIDAY)
        self.assertEqual(code, 1)
        self.assertIn("stale", out["reason"])

    def test_not_ready_for_last_weeks_file_name(self):
        self.record_ok(self.png(name="hubstaff-weekly-2026-11-23_to_2026-11-29.png", mtime=self.fresh_mtime()))
        code, out = run(self.skill, "check-ready", "--date", FRIDAY)
        self.assertEqual(code, 1)
        self.assertIn("not this week's", out["reason"])

    def test_not_ready_for_a_tiny_png(self):
        self.record_ok(self.png(size=1000, mtime=self.fresh_mtime()))
        code, out = run(self.skill, "check-ready", "--date", FRIDAY)
        self.assertEqual(code, 1)
        self.assertIn("did not load", out["reason"])

    def test_record_ok_without_png_is_refused(self):
        code, out = run(self.skill, "record", "--date", FRIDAY, "--status", "ok")
        self.assertEqual(code, 1)

    def test_bad_date_is_refused(self):
        code, out = run(self.skill, "messages", "--date", "12/04/2026")
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
