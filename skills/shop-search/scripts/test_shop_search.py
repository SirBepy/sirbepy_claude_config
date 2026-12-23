"""Offline self-tests for the shop-search scripts. Run: python test_shop_search.py

No network, no real sleeps: the fetcher takes a fake opener, clock and sleep.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import build_deals_page  # noqa: E402
import history  # noqa: E402
import listing_scan  # noqa: E402
import mini_dom  # noqa: E402
import probe_shop  # noqa: E402
import product_parse  # noqa: E402
import score  # noqa: E402
import vat  # noqa: E402
from classify import device_key, is_excluded, match_key, parse_specs  # noqa: E402
from polite_fetch import Blocked, PoliteFetcher  # noqa: E402

IRONWOLF = 'Tvrdi disk 4TB SEAGATE IronWolf NAS ST4000VN006, HDD, SATA3, 256MB cache, 5400 okr./min, 3.5", za desktop'
REDPLUS = 'Tvrdi disk 4 TB WESTERN DIGITAL Red Plus WD40EFPX, SATA3, 256MB cache, 5400 okr./min, 3.5" NAS'
SMR = 'Tvrdi disk 4TB SEAGATE Barracuda ST4000DM004, SATA3, 256MB cache, 5400 okr./min, 3.5"'
BLUE = 'Tvrdi disk 4TB WESTERN DIGITAL Blue WD40EZAX, SATA3, 256MB cache, 5400 okr./min, 3.5"'


class FakeSite:
    """Scripted opener: pages maps url -> (status, body); counts hits and records request times."""

    def __init__(self, pages, clock):
        self.pages, self.clock, self.calls = pages, clock, []

    def __call__(self, url, headers, timeout):
        self.calls.append((url, self.clock(), headers["User-Agent"]))
        status, body = self.pages.get(url, (404, ""))
        return status, {"Content-Type": "text/html; charset=utf-8"}, body.encode(), url


class Clock:
    def __init__(self):
        self.t = 0.0
        self.slept = []

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.slept.append(s)
        self.t += s


def fetcher(pages):
    clock = Clock()
    site = FakeSite(pages, clock)
    return PoliteFetcher(opener=site, sleep=clock.sleep, clock=clock), site, clock


class PoliteFetchTest(unittest.TestCase):
    def test_honest_ua_and_robots_checked_first(self):
        f, site, _ = fetcher({"https://s.hr/robots.txt": (200, "User-agent: *\nDisallow: /private/\n"),
                              "https://s.hr/a": (200, "<html>ok</html>")})
        self.assertEqual(f.get("https://s.hr/a").text, "<html>ok</html>")
        self.assertEqual(site.calls[0][0], "https://s.hr/robots.txt")
        self.assertTrue(site.calls[0][2].startswith("shop-search/"))
        self.assertNotIn("Claude", site.calls[0][2])

    def test_robots_disallow_raises_and_makes_no_request(self):
        f, site, _ = fetcher({"https://s.hr/robots.txt": (200, "User-agent: *\nDisallow: /*?*page=\n"),
                              "https://s.hr/x?page=2": (200, "secret")})
        with self.assertRaises(Blocked):
            f.get("https://s.hr/x?page=2")
        self.assertEqual([c[0] for c in site.calls], ["https://s.hr/robots.txt"])

    def test_crawl_delay_is_honoured_not_just_the_floor(self):
        f, _, clock = fetcher({"https://s.hr/robots.txt": (200, "User-agent: *\nCrawl-delay: 120\n"),
                               "https://s.hr/a": (200, "a"), "https://s.hr/b": (200, "b")})
        f.get("https://s.hr/a")
        t_a = clock.t
        f.get("https://s.hr/b")
        self.assertGreaterEqual(clock.t - t_a, 120)

    def test_floor_delay_without_crawl_delay(self):
        f, _, clock = fetcher({"https://s.hr/robots.txt": (404, ""), "https://s.hr/a": (200, "a"),
                               "https://s.hr/b": (200, "b")})
        f.get("https://s.hr/a")
        t_a = clock.t
        f.get("https://s.hr/b")
        self.assertGreaterEqual(clock.t - t_a, 3.0)

    def test_403_is_a_wall_never_retried_or_bypassed(self):
        f, site, _ = fetcher({"https://s.hr/robots.txt": (200, ""), "https://s.hr/a": (403, "Forbidden")})
        with self.assertRaises(Blocked):
            f.get("https://s.hr/a")
        self.assertEqual(sum(1 for c in site.calls if c[0] == "https://s.hr/a"), 1)

    def test_challenge_page_with_200_is_a_wall(self):
        f, _, _ = fetcher({"https://s.hr/robots.txt": (200, ""), "https://s.hr/a": (200, "<title>Just a moment...</title>")})
        with self.assertRaises(Blocked):
            f.get("https://s.hr/a")
        r = f.get("https://s.hr/a", strict=False)
        self.assertTrue(r.bot_wall)

    def test_forbidden_robots_txt_means_do_not_crawl(self):
        f, _, _ = fetcher({"https://s.hr/robots.txt": (403, "no"), "https://s.hr/a": (200, "a")})
        with self.assertRaises(Blocked):
            f.get("https://s.hr/a")

    def _scripted(self, table):
        clock = Clock()
        calls = []

        def opener(url, headers, timeout):
            calls.append(url)
            status, hdrs, body = table.get(url, (404, {}, ""))
            return status, hdrs, body.encode(), url

        return PoliteFetcher(opener=opener, sleep=clock.sleep, clock=clock), calls

    def test_challenge_served_as_503_is_a_wall_not_retried(self):
        f, calls = self._scripted({"https://s.hr/robots.txt": (200, {}, ""),
                                   "https://s.hr/a": (503, {}, "<title>Just a moment...</title>")})
        with self.assertRaises(Blocked):
            f.get("https://s.hr/a")
        self.assertEqual(calls.count("https://s.hr/a"), 1)

    def test_redirect_to_another_site_or_a_disallowed_path_is_not_followed(self):
        table = {"https://s.hr/robots.txt": (200, {}, "User-agent: *\nDisallow: /private/\n"),
                 "https://s.hr/a": (301, {"Location": "https://other.com/x"}, ""),
                 "https://s.hr/b": (302, {"Location": "/private/y"}, ""),
                 "https://s.hr/c": (301, {"Location": "https://www.s.hr/d"}, ""),
                 "https://www.s.hr/robots.txt": (200, {}, ""), "https://www.s.hr/d": (200, {}, "landed")}
        f, calls = self._scripted(table)
        with self.assertRaises(Blocked):
            f.get("https://s.hr/a")
        with self.assertRaises(Blocked):
            f.get("https://s.hr/b")
        self.assertNotIn("https://other.com/x", calls)
        self.assertNotIn("https://s.hr/private/y", calls)
        self.assertEqual(f.get("https://s.hr/c").text, "landed")

    def test_allow_wins_an_equal_length_wildcard_tie(self):
        from polite_fetch import wildcard_disallowed
        txt = "User-agent: *\nDisallow: /*?a=\nAllow: /*?a=\n"
        self.assertFalse(wildcard_disallowed(txt, "shop-search/1.0", "/x?a=1"))
        self.assertTrue(wildcard_disallowed("User-agent: *\nDisallow: /*?a=\n", "shop-search/1.0", "/x?a=1"))

    def test_429_backs_off_then_succeeds(self):
        clock = Clock()
        seq = iter([(429, ""), (200, "fine")])
        pages = {"https://s.hr/robots.txt": (200, "")}

        def opener(url, headers, timeout):
            if url in pages:
                s, b = pages[url]
            else:
                s, b = next(seq)
            return s, {}, b.encode(), url

        f = PoliteFetcher(opener=opener, sleep=clock.sleep, clock=clock)
        self.assertEqual(f.get("https://s.hr/a").text, "fine")

    def test_robots_429_and_408_deny_like_5xx(self):
        for status in (429, 408, 503):
            f, site, _ = fetcher({"https://s.hr/robots.txt": (status, ""), "https://s.hr/a": (200, "a")})
            with self.assertRaises(Blocked, msg=str(status)):
                f.get("https://s.hr/a")
            self.assertNotIn("https://s.hr/a", [c[0] for c in site.calls])

    def _retry_site(self, retry_headers, script):
        clock = Clock()
        calls = []
        seq = iter(script)

        def opener(url, headers, timeout):
            calls.append(url)
            if url.endswith("/robots.txt"):
                return 200, {}, b"", url
            s, h, b = next(seq)
            return s, h, b.encode(), url

        return PoliteFetcher(opener=opener, sleep=clock.sleep, clock=clock), calls, clock

    def test_retry_after_seconds_is_slept_at_least(self):
        f, calls, clock = self._retry_site(None, [(429, {"Retry-After": "40"}, ""), (200, {}, "fine")])
        self.assertEqual(f.get("https://s.hr/a").text, "fine")
        self.assertGreaterEqual(sum(clock.slept), 40)

    def test_retry_after_beyond_the_cap_returns_the_response_without_retrying(self):
        f, calls, _ = self._retry_site(None, [(429, {"Retry-After": "3600"}, "slow down"), (200, {}, "fine")])
        r = f.get("https://s.hr/a")
        self.assertEqual((r.status, calls.count("https://s.hr/a")), (429, 1))

    def test_https_to_http_redirect_is_refused(self):
        table = {"https://s.hr/robots.txt": (200, {}, ""), "https://s.hr/a": (301, {"Location": "http://s.hr/b"}, ""),
                 "http://s.hr/robots.txt": (200, {}, ""), "http://s.hr/b": (200, {}, "plain")}
        f, calls = self._scripted(table)
        with self.assertRaises(Blocked):
            f.get("https://s.hr/a")
        self.assertNotIn("http://s.hr/b", calls)

    def test_delay_is_measured_from_the_response_end_and_shared_across_www(self):
        clock = Clock()
        spans = []

        def opener(url, headers, timeout):
            start = clock()
            clock.t += 2.0  # a slow answer: the politeness gap starts after it, not before
            spans.append((start, clock(), url))
            return 200, {}, b"", url

        f = PoliteFetcher(opener=opener, sleep=clock.sleep, clock=clock)
        f.get("https://s.hr/a")
        f.get("https://www.s.hr/b")
        reqs = [sp for sp in spans if not sp[2].endswith("/robots.txt")]
        self.assertEqual(len(reqs), 2)
        for prev, nxt in zip(spans, spans[1:]):
            if prev[2].startswith("https://s.hr") and nxt[2].startswith("https://s.hr"):
                self.assertGreaterEqual(nxt[0] - prev[1], 3.0)
        a_end = next(sp[1] for sp in spans if sp[2] == "https://s.hr/a")
        b_start = next(sp[0] for sp in spans if sp[2] == "https://www.s.hr/b")
        self.assertGreaterEqual(b_start - a_end, 3.0)


class PriceParseTest(unittest.TestCase):
    def test_croatian_prices(self):
        self.assertEqual(product_parse.parse_price("1.319,99 €"), 1319.99)
        self.assertEqual(product_parse.parse_price("199,99 €"), 199.99)
        self.assertEqual(product_parse.parse_price("1.309 €"), 1309.0)
        self.assertEqual(product_parse.parse_price("99 €"), 99.0)

    def test_bare_spec_figure_is_not_a_price(self):
        self.assertIsNone(product_parse.parse_price("256GB"))
        self.assertIsNone(product_parse.parse_price("1.319"))  # thousands figure without a currency
        self.assertIsNone(product_parse.parse_price(None))

    def test_json_numbers_and_plain_decimals(self):
        self.assertEqual(product_parse.parse_price(419.99), 419.99)
        self.assertEqual(product_parse.parse_price("419.99"), 419.99)

    def test_condition_markers_are_word_anchored(self):
        self.assertEqual(product_parse.detect_condition("RABLJENI - Mobitel XIAOMI"), "used")
        self.assertEqual(product_parse.detect_condition("Demo bez garancije Mobitel"), "display")
        self.assertEqual(product_parse.detect_condition("Mobitel Demonic X"), "new")


LD = """<html><script type="application/ld+json">%s</script></html>"""


class LdJsonTest(unittest.TestCase):
    def test_product_with_offer(self):
        data = {"@type": "Product", "name": "Disk 4TB", "sku": "S1", "brand": {"name": "Seagate"},
                "offers": {"@type": "Offer", "price": "197.11", "priceCurrency": "EUR",
                           "availability": "https://schema.org/InStock", "url": "https://s/x"}}
        rows = product_parse.products_from_ldjson(LD % json.dumps(data))
        self.assertEqual(rows[0]["price"], 197.11)
        self.assertTrue(rows[0]["in_stock"])
        self.assertEqual(rows[0]["brand"], "Seagate")

    def test_itemlist_and_graph_are_flattened(self):
        data = {"@graph": [{"@type": "ItemList", "itemListElement": [
            {"@type": "ListItem", "item": {"@type": "Product", "name": "A", "offers": {"price": 10}}}]}]}
        self.assertEqual(product_parse.products_from_ldjson(LD % json.dumps(data))[0]["name"], "A")

    def test_buyaction_is_read_when_the_group_variant_is_stale(self):
        group = {"@type": "ProductGroup", "name": "Monitor X", "hasVariant": [
            {"@type": "Product", "offers": {"price": 0, "availability": "OutOfStock"}}]}
        buy = {"@type": "BuyAction", "object": {"@type": "Product", "name": "Monitor X 27",
                                                 "offers": {"price": 199.0, "availability": "InStock"}}}
        html = (LD % json.dumps([group, buy]))
        self.assertEqual(product_parse.products_from_ldjson(html, prefer="buyaction")[0]["price"], 199.0)

    def test_group_variants_carry_size(self):
        group = {"@type": "ProductGroup", "name": "iPhone 13", "hasVariant": [
            {"@type": "Product", "size": "128 GB", "offers": {"price": 419.99, "availability": "InStock"}}]}
        rows = product_parse.products_from_ldjson(LD % json.dumps(group), prefer="group")
        self.assertEqual(rows[0]["name"], "iPhone 13 128 GB")

    def test_embedded_json_survives_a_closing_bracket_inside_a_string(self):
        html = 'x var product_list = [{"name": "a ]; b", "price": "1,00"}]; y'
        self.assertEqual(product_parse.embedded_json(html, "var product_list = ")[0]["name"], "a ]; b")
        self.assertIsNone(product_parse.embedded_json("nothing", "var product_list = "))


class MiniDomTest(unittest.TestCase):
    HTML = ('<div id="grid"><div class="card x" data-id="1"><h3>One</h3><p class="sku">S: <span>A1</span></p>'
            '<span class="a">1</span><span class="a b">2</span></div><div class="card" data-id="2">'
            '<button data-id="2">like</button><img alt="pic"></div></div><div id="art-9">z</div>')

    def setUp(self):
        self.root = mini_dom.parse_html(self.HTML)

    def test_class_and_attr_selectors_skip_inner_repeats(self):
        self.assertEqual(len(self.root.select("div.card[data-id]")), 2)
        self.assertEqual(len(self.root.select("[data-id]")), 3)  # the button too: why presets anchor on div.card

    def test_descendant_child_not_and_prefix(self):
        self.assertEqual(self.root.select_one("#grid .card h3").first_text(), "One")
        self.assertEqual(self.root.select_one("p.sku > span").text(), "A1")
        self.assertIsNone(self.root.select_one("#grid > span"))
        self.assertEqual(self.root.select_one("span:not(.b)").text(), "A1")  # first span in doc order is inside p.sku
        self.assertEqual(self.root.select_one('div[id^="art-"]').text(), "z")

    def test_scoped_select_and_void_elements(self):
        card = self.root.select("div.card")[1]
        self.assertEqual(card.select_one("img").attr("alt"), "pic")
        self.assertEqual(card.select_one("button").first_text(), "like")


class ClassifyTest(unittest.TestCase):
    def test_hdd_lines_and_recording(self):
        s = parse_specs(IRONWOLF, "hdd")
        self.assertEqual((s["brand"], s["capacity_tb"], s["form_factor"], s["rpm"], s["cache_mb"]),
                         ("SEAGATE", 4.0, "3.5", 5400, 256))
        self.assertEqual((s["product_line"], s["model_code"], s["recording"]), ("IronWolf", "ST4000VN006", "CMR"))
        self.assertEqual(parse_specs(REDPLUS, "hdd")["product_line"], "Red Plus")
        self.assertEqual(parse_specs("Tvrdi disk 4TB SEAGATE Ironwolf Pro ST4000NT001, 3.5\"", "hdd")["product_line"], "IronWolf Pro")

    def test_smr_and_unknown_are_never_cmr(self):
        self.assertEqual(parse_specs(SMR, "hdd")["recording"], "SMR")
        self.assertEqual(parse_specs('Tvrdi disk 4TB WESTERN DIGITAL Red WD40EFAX, 3.5"', "hdd")["recording"], "SMR")
        blue = parse_specs(BLUE, "hdd")
        self.assertEqual(blue["recording"], "UNKNOWN")
        self.assertTrue(blue["mixed_line"])
        self.assertEqual(parse_specs('Tvrdi disk 4TB TOSHIBA ZZZ-9000, 3.5"', "hdd")["recording"], "UNKNOWN")
        self.assertEqual(parse_specs('Tvrdi disk 8TB SEAGATE Exos 5E8 ST8000NM, 3.5"', "hdd")["recording"], "SMR")

    def test_two_product_lines_in_one_name_is_unknown(self):
        self.assertEqual(parse_specs('Tvrdi disk 4TB SEAGATE BarraCuda Gold ST4000, 3.5"', "hdd")["recording"], "UNKNOWN")

    def test_not_internal_hdd_filter(self):
        for name in ("SSD 1TB Samsung", "Vanjski disk 4TB", "Kućište za HDD 3.5", "2x4TB bundle Seagate", "Tvrdi disk 4TB SAS"):
            self.assertTrue(is_excluded("hdd", name), name)
        self.assertFalse(is_excluded("hdd", IRONWOLF))

    def test_match_key_uses_part_number(self):
        a = match_key(parse_specs(IRONWOLF, "hdd"), "hdd")
        b = match_key(parse_specs("SEAGATE ST4000VN006 IronWolf 4 TB", "hdd"), "hdd")
        self.assertEqual(a, b)

    def test_monitor_fields_and_accessory(self):
        s = parse_specs('Gaming monitor 27" SAMSUNG Odyssey G65B, QHD 2K DQHD, VA, 240Hz', "monitor")
        self.assertEqual((s["brand"], s["size_inches"], s["refresh_hz"], s["panel_type"]), ("SAMSUNG", 27.0, 240, "VA"))
        self.assertEqual(s["resolution"], "DQHD")
        self.assertTrue(is_excluded("monitor", "Nosač za monitor VESA"))
        self.assertFalse(is_excluded("monitor", "Apple Studio Display - VESA mount adapter (Stand not included)"))
        self.assertFalse(is_excluded("monitor", 'Monitor DELL 27", s nosačem'))

    def test_phone_fields(self):
        s = parse_specs('Mobitel SAMSUNG Galaxy S24 Ultra, 6.8", 12GB, 256GB, Android 14, sivi', "phone")
        self.assertEqual((s["brand"], s["model"], s["ram_gb"], s["storage_gb"], s["os"], s["colour"]),
                         ("SAMSUNG", "Galaxy S24 Ultra", 12, 256, "Android 14", "sivi"))
        self.assertEqual(parse_specs("RABLJENI - Mobitel APPLE iPhone 14, 6,1\", 128 GB, iOS, plavi", "phone")["storage_gb"], 128)
        self.assertIsNone(parse_specs("Mobitel APPLE iPhone 16e, 128GB", "phone")["ram_gb"])
        self.assertNotEqual(device_key(parse_specs("Mobitel SAMSUNG Galaxy S26+, 6.7\", 12GB, 256GB", "phone"), "phone"),
                            device_key(parse_specs("Mobitel SAMSUNG Galaxy S26, 6.3\", 12GB, 256GB", "phone"), "phone"))

    def test_unknown_category_is_loud(self):
        with self.assertRaises(KeyError):
            parse_specs("x", "laptop")


def row(name, price, shop="a.hr", cat="hdd", cond="new"):
    specs = parse_specs(name, cat)
    return {"shop": shop, "name": name, "price": price, "condition": cond, "category": cat, "url": f"https://{shop}/{name[:8]}{price}",
            "brand": specs["brand"], "specs": specs}


class ScoreTest(unittest.TestCase):
    def test_cmr_nas_outscores_unknown_outscores_smr(self):
        c, u, s = (score.hdd_quality_score(parse_specs(n, "hdd")) for n in (IRONWOLF, BLUE, SMR))
        self.assertGreater(c, u)
        self.assertGreater(u, s)

    def test_pair_is_two_brands_and_never_uses_unknown(self):
        rows = score.enrich([row(IRONWOLF, 200, "a.hr"), row(IRONWOLF + " b", 201, "b.hr"), row(REDPLUS, 230, "c.hr"),
                             row(BLUE, 100, "d.hr"), row(SMR, 90, "e.hr"), row(IRONWOLF, 150, "f.hr", cond="used")], "hdd")
        safe = score.safe_offers(rows, 4.0)
        self.assertEqual([r["price"] for r in safe], [200, 201, 230])
        pair = score.best_pair(safe)
        self.assertEqual(sorted(r["brand"] for r in pair), ["SEAGATE", "WESTERN DIGITAL"])
        self.assertEqual(pair[0]["price"] + pair[1]["price"], 430)
        self.assertEqual([r["price"] for r in score.unknown_offers(rows, 4.0)], [100])

    def test_dock_vs_laptop_dock_vs_enclosure(self):
        docks = [row('Docking stanica ICY BOX 1x SATA 2.5/3.5 HDD na USB 3.0', 33, cat="dock"),
                 row("Docking stanica laptop USB-C HDMI LAN", 40, cat="dock"),
                 row('Kućište za tvrdi disk ICY BOX 1x 3.5 SATA HDD USB 3.0', 28, cat="dock")]
        self.assertEqual([r["price"] for r in score.dock_candidates(docks)], [33])
        self.assertEqual([r["price"] for r in score.enclosure_candidates(docks)], [28])

    def test_stale_rows_are_dropped_per_shop(self):
        old = dict(row(IRONWOLF, 1), last_seen="2026-11-25T01:00:00+00:00")
        new = dict(row(IRONWOLF, 2), last_seen="2026-11-25T09:00:00+00:00")
        self.assertEqual(score.drop_stale([old, new]), [new])

    def test_nas_bonus_follows_the_cmr_line_set(self):
        from classify import CMR_LINES

        base = {"recording": "CMR", "form_factor": "3.5", "cache_mb": 0}
        plain = score.hdd_quality_score(dict(base, product_line="barracuda"))
        for line in CMR_LINES:
            self.assertEqual(round(score.hdd_quality_score(dict(base, product_line=line)) - plain, 4), 0.10, line)

    def test_monitor_score_orders_by_quality(self):
        hi = score.monitor_quality_score(parse_specs('Monitor 32" LG UHD OLED 240Hz', "monitor"))
        lo = score.monitor_quality_score(parse_specs('Monitor 24" LG FHD TN 60Hz', "monitor"))
        self.assertGreater(hi, lo)


class VatTest(unittest.TestCase):
    def test_domestic_net(self):
        r = vat.landed(210.30, qty=2, shipping=5.00)
        self.assertEqual(r["unit_net"], 168.24)
        self.assertEqual(r["total_net"], 340.48)  # 2 x 168.24 + 4.00 net shipping

    def test_eu_b2b_strips_the_seller_country_rate(self):
        r = vat.landed(197.11, vat_pct=20, qty=2, shipping=14.90, shipping_is_gross=False, route="eu_b2b")
        self.assertEqual(r["unit_net"], 164.26)
        self.assertEqual(r["total_net"], 343.42)
        self.assertTrue(r["notes"])

    def test_cli_refuses_a_non_domestic_route_without_the_sellers_rate(self):
        import subprocess
        run = lambda *a: subprocess.run([sys.executable, str(HERE / "vat.py"), *a], capture_output=True, text=True)  # noqa: E731
        self.assertNotEqual(run("197.11", "--route", "eu_b2b").returncode, 0)
        self.assertEqual(run("197.11", "--route", "eu_b2b", "--vat", "20").returncode, 0)
        self.assertEqual(run("210.30").returncode, 0)

    def test_bad_route_is_refused(self):
        with self.assertRaises(ValueError):
            vat.landed(1, route="smuggle")


class HistoryTest(unittest.TestCase):
    def test_append_only_dedupe_and_trend(self):
        with tempfile.TemporaryDirectory() as d:
            conn = history.connect(Path(d) / "h.sqlite3")
            r = dict(row(IRONWOLF, 249.99, "links.hr"), match_key="k", sku="X")
            self.assertTrue(history.record(conn, r, now="2026-11-01T00:00:00+00:00"))
            self.assertFalse(history.record(conn, r, now="2026-11-02T00:00:00+00:00"))  # unchanged: nothing written
            self.assertTrue(history.record(conn, dict(r, price=229.99), now="2026-11-03T00:00:00+00:00"))
            self.assertEqual([t["price"] for t in history.trend(conn, "k")], [249.99, 229.99])
            snap = history.snapshot(conn, "hdd")
            self.assertEqual((len(snap), snap[0]["price"]), (1, 229.99))
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM price_observations").fetchone()[0], 2)
            conn.close()

    def test_snapshot_separates_last_price_change_from_last_seen(self):
        with tempfile.TemporaryDirectory() as d:
            conn = history.connect(Path(d) / "h.sqlite3")
            r = dict(row(IRONWOLF, 249.99, "links.hr"), match_key="k")
            history.record(conn, r, now="2026-11-01T00:00:00+00:00")
            history.record(conn, r, now="2026-11-20T00:00:00+00:00")  # same price: seen again, no new observation
            snap = history.snapshot(conn, "hdd")[0]
            self.assertEqual(snap["last_seen"], "2026-11-20T00:00:00+00:00")
            self.assertEqual(snap["price_changed_at"], "2026-11-01T00:00:00+00:00")
            conn.close()

    def test_show_prints_last_seen_not_the_price_change_time(self):
        import contextlib
        import io

        with tempfile.TemporaryDirectory() as d:
            db = str(Path(d) / "h.sqlite3")
            conn = history.connect(db)
            r = dict(row(IRONWOLF, 249.99, "links.hr"), match_key="k")
            history.record(conn, r, now="2026-11-01T00:00:00+00:00")
            history.record(conn, r, now="2026-11-20T00:00:00+00:00")
            conn.close()
            out = io.StringIO()
            old_argv = sys.argv
            sys.argv = ["history.py", "--db", db, "show", "--category", "hdd"]
            try:
                with contextlib.redirect_stdout(out):
                    history.main()
            finally:
                sys.argv = old_argv
            self.assertIn("[2026-11-20T00:00]", out.getvalue())
            self.assertNotIn("2026-11-01", out.getvalue())


LINKS_HTML = """<div class="card" data-productid="1"><h3>%s</h3>
<div class="product-price"><span class="active">249,99 €</span><span class="inactive">279,99 €</span></div>
<a class="card-link" href="/hr/disk-1">x</a><p class="sku">Šifra: <span>ABC1</span></p><button data-productid="1">like</button></div>
<div class="card" data-productid="2"><h3>SSD 1TB Samsung 870 EVO</h3><div class="product-price"><span class="active">79,99 €</span></div>
<a class="card-link" href="/hr/ssd">x</a></div>""" % IRONWOLF


class ListingScanTest(unittest.TestCase):
    def test_links_card_preset_reads_and_drops_the_ssd(self):
        rows = listing_scan.scan("https://www.links.hr/hr/tvrdi-diskovi", "hdd", None, html=LINKS_HTML)
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["price"], r["was_price"], r["sku"], r["shop"]), (249.99, 279.99, "ABC1", "links.hr"))
        self.assertEqual(r["url"], "https://www.links.hr/hr/disk-1")
        self.assertEqual(r["specs"]["recording"], "CMR")
        kept = listing_scan.scan("https://www.links.hr/x", "hdd", None, html=LINKS_HTML, keep_excluded=True)
        self.assertEqual(len(kept), 2)

    def test_bigbang_glyph_price_and_mikronis_url_from_image_link(self):
        bb = ('<article class="cp"><a href="/disk-p-1/"><span class="cp-title">%s</span></a><div class="current-price">'
              '<span class="p-w"><span>1</span><span>.</span><span>319</span><span>,</span><span>99</span><span>€</span></span></div>'
              '<span class="old-price">1.400,00 €</span></article>' % REDPLUS)
        r = listing_scan.scan("https://www.bigbang.hr/hdd/", "hdd", None, html=bb)[0]
        self.assertEqual((r["price"], r["was_price"]), (1319.99, 1400.0))
        mk = ('<div class="prod-item"><div class="item-pic"><a href="/proizvod/disk/54512"><img></a></div>'
              '<ul><li class="item-title"><a title="%s" onclick="x()">t</a></li><li class="item-price"><a>199,99 €</a></li></ul></div>' % IRONWOLF)
        r = listing_scan.scan("https://www.mikronis.hr/hdd/", "hdd", None, html=mk)[0]
        self.assertEqual((r["price"], r["sku"], r["url"]), (199.99, "54512", "https://www.mikronis.hr/proizvod/disk/54512"))

    def test_hgspot_blob_and_sale_price(self):
        item = {"name": REDPLUS, "price": "230,00", "sale_price": "199,00", "href": "/d1", "model": "M1"}
        blob = "var product_list = " + json.dumps([item]) + "; </script>"
        r = listing_scan.scan("https://www.hgspot.hr/tvrdi-diskovi", "hdd", None, html=blob)[0]
        self.assertEqual((r["price"], r["was_price"], r["sku"]), (199.0, 230.0, "M1"))

    def test_generic_host_falls_back_to_ldjson(self):
        data = {"@type": "Product", "name": IRONWOLF, "offers": {"price": "205.00", "availability": "InStock"}}
        r = listing_scan.scan("https://www.unknown-shop.eu/p/1", "hdd", None, html=LD % json.dumps(data))[0]
        self.assertEqual((r["price"], r["shop"], r["in_stock"]), (205.0, "unknown-shop.eu", True))

    def test_unreadable_host_yields_no_rows_instead_of_guessing(self):
        self.assertEqual(listing_scan.scan("https://www.nope.hr/x", "hdd", None, html="<html>js app shell</html>"), [])

    def test_pagination_stops_on_an_empty_page_and_respects_the_page_cap(self):
        pages = {"https://www.links.hr/robots.txt": (200, ""), "https://www.links.hr/l": (200, LINKS_HTML),
                 "https://www.links.hr/l?pagenumber=2": (200, LINKS_HTML), "https://www.links.hr/l?pagenumber=3": (200, "<html></html>")}
        f, site, _ = fetcher(pages)
        rows = listing_scan.scan("https://www.links.hr/l", "hdd", f, max_pages=5)
        self.assertEqual(len(rows), 2)
        self.assertEqual(len([c for c in site.calls if "pagenumber=3" in c[0]]), 1)
        self.assertEqual(len([c for c in site.calls if "pagenumber=4" in c[0]]), 0)
        f, site, _ = fetcher(pages)
        listing_scan.scan("https://www.links.hr/l", "hdd", f, max_pages=1)
        self.assertEqual(len([c for c in site.calls if "pagenumber" in c[0]]), 0)

    def test_elipso_never_requests_page_two(self):
        f, site, _ = fetcher({"https://www.elipso.hr/robots.txt": (200, "User-agent: *\nDisallow: /*?*page=\n"),
                              "https://www.elipso.hr/x/": (200, '<div id="art-5"><img alt="Tvrdi disk 4TB SEAGATE IronWolf ST4000VN006 3.5&quot;">'
                                                              '<a href="/p5"></a><div class="artikl-price-container"><span class="fs-4">210,00 €</span></div></div>')})
        rows = listing_scan.scan("https://www.elipso.hr/x/", "hdd", f, max_pages=3)
        self.assertEqual([r["sku"] for r in rows], ["5"])
        self.assertEqual([c[0] for c in site.calls if "page" in c[0] and "robots" not in c[0]], [])

    def test_page_url_keeps_the_listing_filters(self):
        self.assertEqual(listing_scan.page_url("https://links.hr/hdd?cat=3&brand=x", "?pagenumber={n}", 2),
                         "https://links.hr/hdd?cat=3&brand=x&pagenumber=2")
        self.assertEqual(listing_scan.page_url("https://links.hr/hdd?p=1&cat=3", "?p={n}&s=12", 3),
                         "https://links.hr/hdd?cat=3&p=3&s=12")
        self.assertEqual(listing_scan.page_url("https://links.hr/hdd", "?pagenumber={n}", 2), "https://links.hr/hdd?pagenumber=2")

    def test_zero_and_negative_prices_are_dropped(self):
        raw = [{"name": IRONWOLF, "price_raw": p, "was_raw": None, "url": f"https://x.hr/{p}", "sku": None}
               for p in ("0,00", -5.0, "100,00")]
        self.assertEqual([r["price"] for r in listing_scan.to_rows(raw, "x.hr", "hdd")], [100.0])

    def test_non_2xx_listing_status_is_an_error_not_an_empty_listing(self):
        f, _, _ = fetcher({"https://www.links.hr/robots.txt": (200, ""), "https://www.links.hr/l": (500, "oops")})
        with self.assertRaises(listing_scan.FetchError):
            listing_scan.scan("https://www.links.hr/l", "hdd", f)


class BuildDealsPageTest(unittest.TestCase):
    def setUp(self):
        self.res = json.loads(build_deals_page.EXAMPLE.read_text(encoding="utf-8"))

    def test_example_builds_with_green_picks_sorted_rows_and_collapsed_sections(self):
        page = build_deals_page.build(self.res)
        self.assertNotIn("{{", page)
        self.assertEqual(page.count('class="card"'), 3)
        self.assertEqual(page.count('class="row green"'), 3)
        self.assertIn("details class=\"sec\"", page)
        order = [page.index(f'<span class="t">{p}</span>') for p in ("340.48", "343.42", "363.59", "364.15")]
        self.assertEqual(order, sorted(order))  # cheapest first
        self.assertIn('<span class="tag ann">ANNOUNCED</span>', page)
        self.assertIn("NOT IN STOCK", page)

    def test_text_is_escaped(self):
        self.res["picks"][0]["why"] = "<script>alert(1)</script>"
        self.assertNotIn("<script>alert(1)", build_deals_page.build(self.res))

    def test_an_out_of_stock_or_announced_row_cannot_be_a_pick(self):
        for status in ("bad", "announced"):
            res = json.loads(json.dumps(self.res))
            res["rows"][1]["status"] = status
            with self.assertRaises(ValueError):
                build_deals_page.build(res)

    def test_needs_one_to_three_picks(self):
        self.res["picks"] = []
        with self.assertRaises(ValueError):
            build_deals_page.build(self.res)

    def test_a_non_http_link_is_refused_in_every_place_a_link_renders(self):
        for bad in ("javascript:alert(1)", "data:text/html,x", "  JAVASCRIPT:x", "//evil.example/x"):
            res = json.loads(json.dumps(self.res))
            res["picks"][0]["links"] = [{"text": "x", "url": bad}]
            with self.assertRaises(ValueError, msg=bad):
                build_deals_page.build(res)
            res = json.loads(json.dumps(self.res))
            res["sections"][0]["blocks"][0]["table"]["rows"][0][2]["url"] = bad
            with self.assertRaises(ValueError, msg=bad):
                build_deals_page.build(res)

    def test_a_cell_tag_outside_the_known_kinds_cannot_reach_a_class_attribute(self):
        self.res["sections"][0]["blocks"][0]["table"]["rows"][0][2]["tag"] = 'cur" onmouseover="x'
        with self.assertRaises(ValueError):
            build_deals_page.build(self.res)

    def test_https_links_still_render(self):
        self.assertIn('<a href="https://tech24.hr/', build_deals_page.build(self.res))


class ProbeShopTest(unittest.TestCase):
    def test_fingerprint_needs_real_tokens_and_reads_headers(self):
        self.assertEqual(probe_shop.fingerprint("<script src='https://cdn.shopify.com/x.js'>", {}), ["Shopify"])
        self.assertEqual(probe_shop.fingerprint("<p>navtext</p>", {}), [])  # bare "vtex" substring is not VTEX
        self.assertEqual(probe_shop.fingerprint("", {"X-ShopId": "1"}), ["Shopify"])
        self.assertEqual(probe_shop.fingerprint('<script type="application/ld+json">', {}), ["has ld+json"])

    @staticmethod
    def _fetcher(pages):
        """pages: url -> (status, content_type, body); anything else is a 404 HTML page."""
        clock = Clock()

        def opener(url, headers, timeout):
            status, ctype, body = pages.get(url, (404, "text/html", "not found"))
            return status, {"Content-Type": ctype}, body.encode(), url

        return PoliteFetcher(opener=opener, sleep=clock.sleep, clock=clock)

    def test_readable_shop_records_platform_and_only_real_json_endpoints(self):
        base = "https://s.hr"
        f = self._fetcher({
            base + "/robots.txt": (200, "text/plain", "User-agent: *\nCrawl-delay: 10\n"),
            base + "/": (200, "text/html", "<html>cdn.shopify.com</html>"),
            base + "/products.json?limit=1": (200, "application/json; charset=utf-8", '{"products": []}'),
            base + "/wp-json/wc/store/products?per_page=1": (200, "text/html", "<html>soft 404 homepage</html>"),
            base + "/rest/V1/store/storeConfigs": (200, "application/json", "{not json"),
        })
        out = probe_shop.probe("s.hr", f)
        self.assertEqual(out["verdict"], "ok")
        self.assertEqual(out["platform"], ["Shopify"])
        self.assertEqual(out["robots"]["crawl_delay"], 10)
        self.assertEqual(out["pacing_s"], 10.0)
        ep = out["json_endpoints"]
        self.assertTrue(ep["/products.json?limit=1"]["json_ok"])
        self.assertEqual(ep["/products.json?limit=1"]["top_level"], ["products"])
        self.assertNotIn("json_ok", ep["/wp-json/wc/store/products?per_page=1"])  # a 200 HTML page proves nothing
        self.assertFalse(ep["/rest/V1/store/storeConfigs"]["json_ok"])

    def test_unreadable_robots_drops_the_shop_without_touching_the_homepage(self):
        out = probe_shop.probe("s.hr", self._fetcher({"https://s.hr/robots.txt": (403, "text/html", "no")}))
        self.assertTrue(out["verdict"].startswith("DROP: robots.txt"))
        self.assertNotIn("homepage_status", out)

    def test_bot_wall_drops_the_shop_and_probes_no_json_endpoint(self):
        out = probe_shop.probe("s.hr", self._fetcher({"https://s.hr/robots.txt": (200, "text/plain", ""),
                                                      "https://s.hr/": (403, "text/html", "Just a moment...")}))
        self.assertTrue(out["verdict"].startswith("DROP: bot wall"))
        self.assertEqual(out["json_endpoints"], {})

    def test_a_robots_disallowed_json_endpoint_is_skipped_silently(self):
        f = self._fetcher({"https://s.hr/robots.txt": (200, "text/plain", "User-agent: *\nDisallow: /products.json\n"),
                           "https://s.hr/": (200, "text/html", "<html></html>")})
        self.assertNotIn("/products.json?limit=1", probe_shop.probe("s.hr", f)["json_endpoints"])


class CoverageTests(unittest.TestCase):
    ROSTER = (
        "# x\n## Shop roster\n\n| host | cats | how |\n|---|---|---|\n"
        "| links.hr | all | scan |\n| bazzar.hr | all | hand |\n| refurbed.hr | phone | page |\n\n## Next\n| z | all | q |\n"
    )

    def setUp(self):
        import coverage as cov

        self.cov = cov
        self.roster = cov.load_roster(self.ROSTER)

    def test_roster_stops_at_next_heading_and_skips_header(self):
        self.assertEqual([r["host"] for r in self.roster], ["links.hr", "bazzar.hr", "refurbed.hr"])

    def test_missing_shop_is_reported_not_attempted_and_category_filters(self):
        res = self.cov.check(self.roster, [{"host": "links.hr", "status": "read"}], "hdd")
        self.assertEqual(res["read"], ["links.hr"])
        self.assertEqual(res["unread"], [("bazzar.hr", "not attempted")])  # refurbed is phone-only

    def test_unread_keeps_its_reason(self):
        log = [{"host": "links.hr", "status": "read"}, {"host": "bazzar.hr", "status": "unread", "note": "403"}]
        self.assertEqual(self.cov.check(self.roster, log, "hdd")["unread"], [("bazzar.hr", "403")])

    def test_recheck_subset_of_first_check_is_flagged(self):
        first = [{"host": "links.hr", "status": "read"}, {"host": "bazzar.hr", "status": "read"}]
        now = [{"host": "links.hr", "status": "read"}]
        self.assertEqual(self.cov.check(self.roster, now, "hdd", first)["regressed"], ["bazzar.hr"])

    def test_real_shops_md_has_a_roster(self):
        roster = self.cov.load_roster(self.cov.SHOPS_MD.read_text(encoding="utf-8"))
        hosts = {r["host"] for r in roster}
        self.assertTrue({"links.hr", "tech24.hr", "amazon.de", "amazon.it"} <= hosts)


if __name__ == "__main__":
    unittest.main()
