"""Self-test for rb_lib.py, scan.py and apply.py. Run: python3 test_scan_apply.py"""

from __future__ import annotations

import copy
import json
import socket
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import apply as ap  # noqa: E402
import rb_lib as rb  # noqa: E402
import scan  # noqa: E402


def fixture(name):
    return json.loads((HERE / "fixtures" / name).read_text(encoding="utf-8"))


def story(**over):
    s = fixture("story_ready_for_deploy.json")
    s.update(over)
    return s


class FakeShortcut:
    """In-memory stand-in for rb.Shortcut; a PUT mutates the stored story like Shortcut does."""

    def __init__(self, stories, histories=None, enum=None, search=None, lossy=False):
        self.stories = {s["id"]: copy.deepcopy(s) for s in stories}
        self.histories = histories or {}
        self.enum = enum or {"values": []}
        self.search = search or []
        self.lossy = lossy
        self.puts = []

    def get(self, path):
        if path.startswith("/stories/") and path.endswith("/history"):
            return self.histories.get(int(path.split("/")[2]), [])
        if path.startswith("/stories/"):
            sid = int(path.split("/")[2])
            if sid not in self.stories:
                raise rb.NotFound(path)
            return copy.deepcopy(self.stories[sid])
        if path.startswith("/custom-fields/"):
            return self.enum
        if path.startswith("/search/stories"):
            return {"data": [{"id": i} for i in self.search]}
        raise AssertionError(path)

    def put(self, path, body):
        sid = int(path.split("/")[2])
        self.puts.append((sid, copy.deepcopy(body)))
        st = self.stories[sid]
        if "custom_fields" in body:
            # lossy=True models Shortcut replacing the array with only what the PUT carried.
            st["custom_fields"] = body["custom_fields"][:1] if self.lossy else body["custom_fields"]
        for k in ("workflow_state_id", "estimate"):
            if k in body:
                st[k] = body[k]


class RejectionTest(unittest.TestCase):
    def test_qa_bounce_out_of_testing_is_a_rejection(self):
        rej = rb.rejection(fixture("history_qa_bounce.json"))
        self.assertEqual(rej["actor"], rb.QA_ID)
        self.assertEqual(rej["at"], "2026-08-03T10:00:00Z")

    def test_qa_moving_it_forward_again_clears_the_rejection(self):
        self.assertIsNone(rb.rejection(fixture("history_requalified.json")))

    def test_dev_pulling_his_own_ticket_back_is_not_a_rejection(self):
        self.assertIsNone(rb.rejection(fixture("history_dev_own_bounce.json")))

    def test_dev_moving_it_forward_after_a_bounce_does_not_clear_it(self):
        history = fixture("history_qa_bounce.json")
        history.append(
            {
                "changed_at": "2026-08-04T09:00:00Z",
                "member_id": rb.DEV_ID,
                "actions": [{"changes": {"workflow_state_id": {"old": 500018254, "new": 500018257}}}],
            }
        )
        self.assertIsNotNone(rb.rejection(history))

    def test_empty_history_is_not_rejected(self):
        self.assertIsNone(rb.rejection([]))


class MergeTest(unittest.TestCase):
    def test_keeps_every_existing_field_and_adds_the_new_one(self):
        existing = story()["custom_fields"]
        merged, applied = rb.merge_custom_fields(existing, [{"field_id": rb.PRIORITY_FIELD, "value_id": "p"}])
        ids = [cf["field_id"] for cf in merged]
        self.assertEqual(ids[:3], [cf["field_id"] for cf in existing])
        self.assertEqual(merged[-1], {"field_id": rb.PRIORITY_FIELD, "value_id": "p"})
        self.assertEqual(len(applied), 1)

    def test_fills_are_insert_only(self):
        existing = story()["custom_fields"]
        merged, applied = rb.merge_custom_fields(existing, [{"field_id": rb.SKILL_SET_FIELD, "value_id": "other"}])
        self.assertEqual(applied, [])
        self.assertEqual(merged[0]["value_id"], "6216069e-e3ed-403b-804c-f678c58b61a7")

    def test_sentinel_release_is_replaced_but_a_concrete_one_is_not(self):
        sentinel = story()["custom_fields"]
        merged, applied = rb.merge_custom_fields(sentinel, [{"field_id": rb.RELEASE_FIELD, "value_id": "fe1"}])
        self.assertEqual(len(applied), 1)
        self.assertEqual([cf["value_id"] for cf in merged if cf["field_id"] == rb.RELEASE_FIELD], ["fe1"])
        concrete = [{"field_id": rb.RELEASE_FIELD, "value_id": "fe0"}]
        merged, applied = rb.merge_custom_fields(concrete, [{"field_id": rb.RELEASE_FIELD, "value_id": "fe1"}])
        self.assertEqual(applied, [])
        self.assertEqual(merged[0]["value_id"], "fe0")


RELEASE_CHANGE = [{"field_id": rb.RELEASE_FIELD, "value_id": "fe-1-1-0-5"}]


class ApplyGuardsTest(unittest.TestCase):
    def run_plan(self, st, item, history=None, **kw):
        client = FakeShortcut([st], histories={st["id"]: history or []}, **kw)
        report = ap.run(client, {"items": [item]}, apply=True)
        return client, report[0]

    def test_a_testing_ticket_is_never_moved(self):
        for gate in ("D", "E"):
            st = story(workflow_state_id=rb.STATE_TESTING)
            client, res = self.run_plan(st, {"id": st["id"], "gate": gate, "changes": RELEASE_CHANGE})
            self.assertEqual(res["action"], "skip", gate)
            self.assertEqual(client.puts, [], gate)
            self.assertEqual(client.stories[st["id"]]["workflow_state_id"], rb.STATE_TESTING)

    def test_gate_d_skips_a_ticket_no_longer_in_ready_for_deploy(self):
        st = story(workflow_state_id=rb.STATE_TODO)
        client, res = self.run_plan(st, {"id": st["id"], "gate": "D", "changes": RELEASE_CHANGE})
        self.assertEqual(res["action"], "skip")
        self.assertIn("state changed", res["reason"])
        self.assertEqual(client.puts, [])

    def test_gate_e_skips_a_ticket_that_left_the_early_states(self):
        st = story(workflow_state_id=rb.STATE_PR_REVIEW)
        client, res = self.run_plan(st, {"id": st["id"], "gate": "E", "changes": []})
        self.assertEqual(res["action"], "skip")
        self.assertEqual(client.puts, [])

    def test_gate_d_moves_a_ready_ticket_to_complete_with_the_full_field_array(self):
        st = story()
        client, res = self.run_plan(st, {"id": st["id"], "gate": "D", "changes": RELEASE_CHANGE, "estimate": 1})
        self.assertEqual(res["action"], "put")
        self.assertTrue(res["verified"], res.get("problems"))
        body = client.puts[0][1]
        self.assertEqual(body["workflow_state_id"], rb.STATE_COMPLETE)
        self.assertEqual(body["estimate"], 1)
        sent_fields = {cf["field_id"] for cf in body["custom_fields"]}
        self.assertEqual(sent_fields, {cf["field_id"] for cf in st["custom_fields"]})
        self.assertEqual(
            {cf["field_id"]: cf["value_id"] for cf in body["custom_fields"]}[rb.RELEASE_FIELD], "fe-1-1-0-5"
        )

    def test_gate_e_moves_early_ticket_to_testing_without_a_release(self):
        st = story(workflow_state_id=rb.STATE_IN_PROGRESS)
        client, res = self.run_plan(st, {"id": st["id"], "gate": "E", "changes": []})
        self.assertEqual(client.puts[0][1], {"workflow_state_id": rb.STATE_TESTING})

    def test_a_rejected_ticket_is_never_moved(self):
        st = story(workflow_state_id=rb.STATE_READY)
        client, res = self.run_plan(
            st, {"id": st["id"], "gate": "D", "changes": RELEASE_CHANGE}, history=fixture("history_qa_bounce.json")
        )
        self.assertEqual(res["action"], "skip")
        self.assertIn("rejected", res["reason"])
        self.assertEqual(client.puts, [])

    def test_estimate_is_only_filled_when_empty(self):
        st = story(estimate=2)
        client, res = self.run_plan(st, {"id": st["id"], "gate": "D", "changes": [], "estimate": 1})
        self.assertNotIn("estimate", client.puts[0][1])

    def test_custom_fields_are_never_partially_put(self):
        # Even a fill-only item with no gate must carry every existing field in its PUT.
        st = story()
        client, res = self.run_plan(
            st, {"id": st["id"], "gate": None, "changes": [{"field_id": rb.PRIORITY_FIELD, "value_id": "p"}]}
        )
        sent = client.puts[0][1]["custom_fields"]
        self.assertTrue({cf["field_id"] for cf in st["custom_fields"]} <= {cf["field_id"] for cf in sent})
        self.assertNotIn("workflow_state_id", client.puts[0][1])

    def test_verification_catches_a_lost_field(self):
        st = story()
        client, res = self.run_plan(st, {"id": st["id"], "gate": "D", "changes": RELEASE_CHANGE}, lossy=True)
        self.assertFalse(res["verified"])
        self.assertTrue(any("lost" in p for p in res["problems"]))

    def test_dry_run_never_puts(self):
        st = story()
        client = FakeShortcut([st])
        report = ap.run(client, {"items": [{"id": st["id"], "gate": "D", "changes": RELEASE_CHANGE}]}, apply=False)
        self.assertEqual(client.puts, [])
        self.assertTrue(report[0]["dry_run"])

    def test_opt_out_keeps_the_fills_but_skips_the_move(self):
        st = story()
        client = FakeShortcut([st])
        ap.run(client, {"items": [{"id": st["id"], "gate": "D", "changes": RELEASE_CHANGE}]}, True, move_to_complete=False)
        self.assertNotIn("workflow_state_id", client.puts[0][1])

    def test_missing_story_is_skipped_not_fatal(self):
        client = FakeShortcut([])
        report = ap.run(client, {"items": [{"id": 1, "gate": "D", "changes": []}]}, apply=True)
        self.assertEqual(report[0]["action"], "skip")

    def test_ungated_item_on_a_rejected_ticket_is_skipped(self):
        st = story(workflow_state_id=rb.STATE_TODO)
        client, res = self.run_plan(
            st,
            {"id": st["id"], "gate": None, "changes": [{"field_id": rb.PRIORITY_FIELD, "value_id": "p"}]},
            history=fixture("history_qa_bounce.json"),
        )
        self.assertEqual(res["action"], "skip")
        self.assertEqual(client.puts, [])

    def test_release_is_never_written_outside_ready_for_deploy(self):
        # Ungated item on a Testing ticket, and a gate E item: the Release change is dropped, the rest stays.
        for gate, state in ((None, rb.STATE_TESTING), ("E", rb.STATE_TODO)):
            st = story(workflow_state_id=state)
            changes = RELEASE_CHANGE + [{"field_id": rb.PRIORITY_FIELD, "value_id": "p"}]
            client, res = self.run_plan(st, {"id": st["id"], "gate": gate, "changes": changes})
            sent = {cf["field_id"]: cf["value_id"] for cf in client.puts[0][1]["custom_fields"]}
            self.assertNotEqual(sent[rb.RELEASE_FIELD], "fe-1-1-0-5", (gate, state))
            self.assertEqual(sent[rb.PRIORITY_FIELD], "p")

    def test_legacy_placeholder_release_is_replaced(self):
        st = story()
        st["custom_fields"][2] = {"field_id": rb.RELEASE_FIELD, "value_id": "legacy-id", "value": "V1.1"}
        client, res = self.run_plan(st, {"id": st["id"], "gate": "D", "changes": RELEASE_CHANGE})
        sent = {cf["field_id"]: cf["value_id"] for cf in client.puts[0][1]["custom_fields"]}
        self.assertEqual(sent[rb.RELEASE_FIELD], "fe-1-1-0-5")

    def test_malformed_change_skips_the_item_instead_of_aborting_the_batch(self):
        st = story()
        client = FakeShortcut([st])
        plan = {"items": [{"id": st["id"], "gate": "D", "changes": [{"field_id": rb.RELEASE_FIELD}]}]}
        report = ap.run(client, plan, apply=True)
        self.assertEqual(report[0]["action"], "skip")
        self.assertEqual(client.puts, [])

    def test_a_failed_reread_after_the_put_still_reports_the_write(self):
        st = story()
        client = FakeShortcut([st])
        real_get, calls = client.get, []

        def flaky(path):
            calls.append(path)
            if path == f"/stories/{st['id']}" and len(calls) > 2:
                raise rb.ApiError("boom")
            return real_get(path)

        client.get = flaky
        report = ap.run(client, {"items": [{"id": st["id"], "gate": "D", "changes": RELEASE_CHANGE}]}, apply=True)
        self.assertEqual(report[0]["action"], "error")
        self.assertTrue(report[0]["written"])


class ClientRetryTest(unittest.TestCase):
    def test_retries_a_tls_timeout_then_succeeds(self):
        calls = []

        def transport(method, path, body):
            calls.append(path)
            if len(calls) < 3:
                raise urllib.error.URLError(socket.timeout("_ssl.c: handshake operation timed out"))
            return 200, '{"ok": 1}'

        sleeps = []
        client = rb.Shortcut(transport=transport, sleep=sleeps.append)
        self.assertEqual(client.get("/stories/1"), {"ok": 1})
        self.assertEqual(len(calls), 3)
        self.assertEqual(len(sleeps), 2)

    def test_retries_429_and_gives_up_after_the_limit(self):
        client = rb.Shortcut(transport=lambda *a: (429, ""), sleep=lambda s: None, retries=2)
        with self.assertRaises(rb.ApiError):
            client.get("/stories/1")

    def test_404_is_not_retried(self):
        calls = []

        def transport(*a):
            calls.append(1)
            return 404, ""

        with self.assertRaises(rb.NotFound):
            rb.Shortcut(transport=transport, sleep=lambda s: None).get("/stories/1")
        self.assertEqual(len(calls), 1)

    def test_default_client_calls_shortcut_through_the_broker_with_the_api_prefix(self):
        seen = []

        def broker(service, method, path, body=None):
            seen.append((service, method, path, body))
            return 200, '{"id": 1}'

        with mock.patch.object(rb.cc_broker, "request", broker):
            self.assertEqual(rb.Shortcut(sleep=lambda s: None).put("/stories/1", {"a": 1}), {"id": 1})
        self.assertEqual(seen, [("shortcut", "PUT", "/api/v3/stories/1", {"a": 1})])

    def test_a_broker_refusal_is_not_retried(self):
        calls = []

        def broker(*a, **k):
            calls.append(1)
            raise rb.cc_broker.BrokerError("broker refused [service_not_bound]")

        with mock.patch.object(rb.cc_broker, "request", broker):
            with self.assertRaisesRegex(rb.ApiError, "service_not_bound"):
                rb.Shortcut(sleep=lambda s: None).get("/stories/1")
        self.assertEqual(len(calls), 1)


class ScopeTest(unittest.TestCase):
    def test_fe_ticket_owned_by_another_dev_is_kept_and_flagged(self):
        st = story(owner_ids=["689917a7-0000-0000-0000-000000000000"])
        decision = scan.scope_decision(st, fe_shas=2, api_shas=0)
        self.assertTrue(decision["keep"])
        self.assertEqual(decision["owned_by"], ["689917a7-0000-0000-0000-000000000000"])

    def test_dev_owned_fe_ticket_has_no_owner_flag(self):
        self.assertNotIn("owned_by", scan.scope_decision(story(), 1, 0))

    def test_be_title_is_dropped_even_when_the_dev_owns_it(self):
        decision = scan.scope_decision(story(name="BE: Add endpoint"), fe_shas=1, api_shas=0)
        self.assertFalse(decision["keep"])

    def test_api_only_commits_are_dropped(self):
        self.assertFalse(scan.scope_decision(story(name="Add endpoint"), fe_shas=0, api_shas=3)["keep"])

    def test_other_workflow_is_dropped(self):
        self.assertFalse(scan.scope_decision(story(workflow_id=999), 1, 0)["keep"])


class FakeGit:
    """Maps (repo, git args) to canned output; unknown calls return empty text."""

    def __init__(self):
        self.tags = {}
        self.log = {}
        self.contains = {}
        self.branches = {}
        self.prefix_log = {}

    def __call__(self, repo, args):
        name = repo.rsplit("/", 1)[1]
        if args[0] == "tag" and "--contains" not in args:
            return "\n".join(self.tags.get(name, []))
        if args[0] == "tag":
            return "\n".join(self.contains.get((name, args[2]), []))
        if args[0] == "branch":
            return "\n".join(self.branches.get((name, args[3]), []))
        if args[0] == "log" and any(a.startswith("--author") for a in args):
            fmt = args[-1]
            return self.prefix_log.get((name, fmt), "")
        if args[0] == "log":
            grep = [a for a in args if a.startswith("--grep=")][0][len("--grep="):]
            return "\n".join(self.log.get((name, grep), []))
        raise AssertionError(args)


class DiscoveryTest(unittest.TestCase):
    def test_prefix_and_bundled_ids_are_found_and_six_digit_numbers_ignored(self):
        git = FakeGit()
        git.prefix_log[("zng-app", "--pretty=%s")] = "54109: Sort\n123456: huge\nno id"
        git.prefix_log[("zng-app", "--pretty=%s %b")] = "54109: Sort (also 54776)\n123456: huge"
        self.assertEqual(scan.discover_ids("/r/zng-app", git), [54109, 54776])

    def test_newest_containing_tag_wins_and_non_version_tags_are_ignored(self):
        git = FakeGit()
        git.contains[("zng-app", "abc")] = ["v1.1.0+4", "Release-7-16-2026", "v1.1.0+5", "scaffold-complete"]
        self.assertEqual(scan.newest_tag("/r/zng-app", "abc", git), "v1.1.0+5")


class ScanEndToEndTest(unittest.TestCase):
    def build(self, stories, histories=None, search=None, never_deployed_biller=False, commitless=()):
        git = FakeGit()
        git.prefix_log[("zng-app", "--pretty=%s")] = "\n".join(f"{s['id']}: x" for s in stories)
        git.tags["zng-app"] = ["v1.1.0+4", "v1.1.0+5"]
        git.tags["zng-admin"] = ["v1.0.0+9"]
        git.tags["zng-biller"] = [] if never_deployed_biller else ["v1.0.0+2"]
        for s in stories:
            git.log[("zng-app", f"^{s['id']}:")] = [f"sha{s['id']}"]
            git.contains[("zng-app", f"sha{s['id']}")] = ["v1.1.0+4", "v1.1.0+5"]
            git.branches[("zng-app", f"sha{s['id']}")] = ["* develop", "  remotes/origin/main"]
        enum = {"values": [{"id": "fe-4", "value": "FE 1.1.0+4"}]}
        client = FakeShortcut(list(stories) + list(commitless), histories or {}, enum=enum, search=search or [])
        with tempfile.TemporaryDirectory() as d:
            out = scan.scan(client, ["zng-app", "zng-admin", "zng-biller"], "/r", Path(d), git=git)
            cached = sorted(p.name for p in Path(d).iterdir())
        return out, cached

    def test_ready_ticket_gets_the_newest_tag_and_a_missing_enum_label(self):
        out, cached = self.build([story(id=54109)])
        item = out["buckets"]["ready_release_unset"][0]
        self.assertEqual(item["proposed_release"], "FE 1.1.0+5")
        self.assertEqual(out["enum_labels_missing"], ["FE 1.1.0+5"])
        self.assertEqual(cached, ["sc_story_54109.json"])

    def test_testing_ticket_is_reported_with_no_release_proposal(self):
        out, _ = self.build([story(id=54761, workflow_state_id=rb.STATE_TESTING)])
        item = out["buckets"]["shipped_testing"][0]
        self.assertIsNone(item["proposed_release"])

    def test_rejected_ticket_lands_in_its_own_bucket(self):
        out, _ = self.build(
            [story(id=55002, workflow_state_id=rb.STATE_TODO)], histories={55002: fixture("history_qa_bounce.json")}
        )
        self.assertIn("rejected", out["buckets"])
        self.assertNotIn("shipped_early", out["buckets"])

    def test_fe_ticket_owned_by_stevan_stays_in_scope_with_a_flag(self):
        stevan = "689917a7-0000-0000-0000-000000000000"
        out, _ = self.build([story(id=56647, owner_ids=[stevan])])
        item = out["buckets"]["ready_release_unset"][0]
        self.assertEqual(item["owned_by"], [stevan])

    def test_be_ticket_is_dropped(self):
        out, _ = self.build([story(id=54525, name="BE: Biller API")])
        self.assertEqual([d["id"] for d in out["dropped"]], [54525])
        self.assertEqual(out["buckets"], {})

    def test_terminal_and_404_ids_are_skipped(self):
        done = story(id=11111, workflow_state_id=rb.STATE_COMPLETE)
        git_ids = [done, story(id=22222)]
        out, _ = self.build(git_ids)
        self.assertEqual([s["id"] for s in out["skipped"] if s["reason"] == "terminal state"], [11111])

    def test_ready_for_deploy_without_a_commit_is_found_and_stale_search_hits_are_not(self):
        live = story(id=60001)
        stale = story(id=60002, workflow_state_id=rb.STATE_COMPLETE)  # search index lags a live move
        out, _ = self.build([story(id=54109)], search=[60001, 60002, 54109], commitless=[live, stale])
        self.assertEqual([i["id"] for i in out["buckets"]["ready_no_commit"]], [60001])
        in_any = [i["id"] for b in out["buckets"].values() for i in b]
        self.assertEqual(in_any.count(54109), 1)
        self.assertNotIn(60002, in_any)

    def test_unshipped_ticket_qa_once_bounced_is_not_reported_as_rejected(self):
        st = story(id=55003, workflow_state_id=rb.STATE_TODO)
        git = FakeGit()
        git.prefix_log[("zng-app", "--pretty=%s")] = "55003: x"
        git.tags["zng-app"] = ["v1.1.0+4"]
        git.log[("zng-app", "^55003:")] = ["sha"]
        git.branches[("zng-app", "sha")] = ["* develop"]
        client = FakeShortcut([st], {55003: fixture("history_qa_bounce.json")})
        with tempfile.TemporaryDirectory() as d:
            out = scan.scan(client, ["zng-app"], "/r", Path(d), git=git)
        self.assertNotIn("rejected", out["buckets"])

    def test_ticket_with_commits_in_two_repos_gets_proposals_not_a_guess(self):
        st = story(id=54200)
        git = FakeGit()
        git.prefix_log[("zng-app", "--pretty=%s")] = "54200: x"
        git.tags["zng-app"] = ["v1.1.0+4"]
        git.tags["zng-admin"] = ["v1.0.0+9"]
        for repo, tag in (("zng-app", "v1.1.0+4"), ("zng-admin", "v1.0.0+9")):
            git.log[(repo, "^54200:")] = ["sha-" + repo]
            git.contains[(repo, "sha-" + repo)] = [tag]
        client = FakeShortcut([st], {}, enum={"values": []})
        with tempfile.TemporaryDirectory() as d:
            out = scan.scan(client, ["zng-app", "zng-admin"], "/r", Path(d), git=git)
        item = out["buckets"]["ready_release_unset"][0]
        self.assertIsNone(item["proposed_release"])
        self.assertEqual({p["label"] for p in item["proposals"]}, {"FE 1.1.0+4", "Admin 1.0.0+9"})
        self.assertEqual(out["enum_labels_missing"], ["Admin 1.0.0+9", "FE 1.1.0+4"])

    def test_search_follows_the_next_cursor(self):
        pages = {
            "/search/stories?q=1": {"data": [{"id": 1}], "next": "/api/v3/search/stories?q=2"},
            "/search/stories?q=2": {"data": [{"id": 2}], "next": None},
        }

        class C:
            def get(self, path):
                return pages[path]

        self.assertEqual([h["id"] for h in scan._search_all(C(), "/search/stories?q=1")], [1, 2])

    def test_broad_grep_fallback_avoids_gnu_only_word_boundaries(self):
        seen = []

        def git(repo, args):
            seen.append(args)
            return ""

        scan.find_shas("/r/zng-app", 54109, git)
        self.assertNotIn("\\b", "".join(a for call in seen for a in call))


class DeployBranchTest(unittest.TestCase):
    def test_branch_checked_out_in_another_worktree_still_counts(self):
        # `git branch --contains` prefixes a branch held by another worktree with "+ ".
        listing = "  feature/x\n+ develop\n  remotes/origin/HEAD -> origin/main\n"
        self.assertTrue(scan.on_deploy_branch("/r", "abc", lambda repo, args: listing))
        self.assertFalse(scan.on_deploy_branch("/r", "abc", lambda repo, args: "  feature/x\n+ feature/y\n"))


if __name__ == "__main__":
    unittest.main()
