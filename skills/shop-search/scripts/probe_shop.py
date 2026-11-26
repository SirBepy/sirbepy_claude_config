"""Probe a shop's public surface before reading it: robots.txt, Crawl-delay, bot wall, platform.

    python probe_shop.py www.example.hr other.example.eu            # human summary
    python probe_shop.py www.example.hr --json probe.json           # also write machine output

Per host it does at most: robots.txt, the homepage, three well-known JSON endpoints, all paced by the
host's own Crawl-delay (3 s floor). A bot wall (403, "just a moment", datadome ...) is recorded and the
host is reported as DROP: rule zero says a shop that cannot be read politely is a shop we do not read.

Traps this tool already caught: a 200 on /products.json proves nothing (soft 404 serves the homepage:
check content-type and that the body parses); platform fingerprints are regexes, confirm a claim with a
second signal; a robots.txt can Disallow exactly the pagination query string (elipso.hr: /*?*page=).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from polite_fetch import UA, Blocked, PoliteFetcher  # noqa: E402

# Cheap, public GETs, ordered by how cheap they are to serve.
JSON_PROBES = ["/products.json?limit=1", "/wp-json/wc/store/products?per_page=1", "/rest/V1/store/storeConfigs"]

# Anchored on paths/tokens that only appear for real: a bare `vtex` substring matches "navtext".
SIGNATURES = [
    (r"cdn\.shopify\.com|x-shopid", "Shopify"),
    (r"/wp-json/|woocommerce", "WooCommerce"),
    (r"x-magento|mage/requirejs|/static/version\d+/", "Magento"),
    (r"__next_data__|/_next/static", "Next.js"),
    (r"\bvtex\b|vtexassets\.com|/api/catalog_system/", "VTEX"),
    (r"addproducttocart|__requestverificationtoken", "nopCommerce (ASP.NET)"),
    (r"algolia(net|search)?\.(com|net)", "Algolia (search)"),
    (r"cdn\.nuxt|__nuxt__|__nuxt_data__", "Nuxt"),
    (r"ld\+json", "has ld+json"),
    (r"var product_list\s*=", "embedded product_list blob"),
]


def fingerprint(text: str, headers: dict) -> list[str]:
    hay = (text[:400_000] + " " + " ".join(f"{k}:{v}" for k, v in headers.items())).lower()
    return sorted({name for pat, name in SIGNATURES if re.search(pat, hay)})


def probe(host: str, fetcher: PoliteFetcher | None = None) -> dict:
    f = fetcher or PoliteFetcher()
    base = f"https://{host}"
    out: dict = {"host": host, "ua": UA, "robots": {}, "json_endpoints": {}, "platform": [], "errors": [], "verdict": "ok"}
    rp = f.robots(base + "/")
    if isinstance(rp, str):
        out["robots"] = {"status": "unreadable or 401/403/5xx", "crawl_delay": None}
        out["verdict"] = "DROP: robots.txt unreadable or forbidden"
        return out
    out["robots"] = {"crawl_delay": rp.crawl_delay(f.ua) or rp.crawl_delay("*"), "sitemaps": rp.site_maps() or []}
    out["pacing_s"] = f.delay_for(base + "/")
    try:
        r = f.get(base + "/", strict=False)
    except Blocked as e:
        out["verdict"] = f"DROP: {e}"
        return out
    out.update(homepage_status=r.status, final_url=r.url, server=r.headers.get("Server") or r.headers.get("server"),
               platform=fingerprint(r.text, r.headers), bot_wall=r.bot_wall)
    if r.bot_wall:
        out["verdict"] = f"DROP: bot wall (status {r.status}). Never bypass; read it by hand in a browser or skip."
        return out
    for path in JSON_PROBES:
        try:
            r = f.get(base + path, strict=False)
        except Blocked:
            continue  # disallowed by robots.txt: skip silently
        ctype = (r.headers.get("Content-Type") or r.headers.get("content-type") or "").split(";")[0]
        rec = {"status": r.status, "content_type": ctype, "bytes": len(r.text)}
        if r.status == 200 and "json" in ctype:
            try:
                data = json.loads(r.text)
                rec["json_ok"] = True
                rec["top_level"] = list(data)[:8] if isinstance(data, dict) else f"list[{len(data)}]"
            except ValueError:
                rec["json_ok"] = False
        out["json_endpoints"][path] = rec
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("hosts", nargs="+")
    ap.add_argument("--json", help="also write the full result list here")
    a = ap.parse_args()
    print(f"Probing {len(a.hosts)} host(s) as: {UA}\n")
    # One fetcher per host: the politeness clock is per host anyway, so threads never share a delay.
    with ThreadPoolExecutor(max_workers=min(5, len(a.hosts))) as pool:
        results = list(pool.map(probe, [h.removeprefix("https://").strip("/") for h in a.hosts]))
    for r in results:
        rb = r["robots"]
        print(f"{r['host']:>30}  crawl_delay={rb.get('crawl_delay') or '-'}  home={r.get('homepage_status', '-')}  "
              f"platform={', '.join(r['platform']) or '?'}  => {r['verdict']}")
        live = [p for p, v in r["json_endpoints"].items() if v.get("json_ok")]
        if live:
            print(f"{'':>30}  JSON endpoints: {', '.join(live)}")
    if a.json:
        Path(a.json).write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
