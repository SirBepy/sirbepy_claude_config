"""Read one shop listing page (or a few) into classified product rows. Polite, stdlib only.

    python listing_scan.py https://www.links.hr/hr/tvrdi-diskovi-hdd-010506 --category hdd --max-pages 2
    python listing_scan.py URL --category monitor --json rows.json --db history.sqlite3
    python listing_scan.py --fixture saved_page.html --shop links.hr --category hdd     # offline

Reader per host (PRESETS below, details in ../shops.md): CSS card presets for links.hr, bigbang.hr,
instar-informatika.hr, mikronis.hr, elipso.hr, futura-it.hr, an embedded-JSON reader for hgspot.hr,
and a generic schema.org ld+json reader for any other host (also use it on a single refurbed.hr
product page). A host with none of these yields zero rows and says so: read it by hand or add a preset.

Every request goes through polite_fetch.PoliteFetcher: robots.txt obeyed, Crawl-delay obeyed
(hgspot.hr declares 120 s, so one page there takes about two minutes by design), honest User-Agent,
a 403 or challenge page stops the run. Prices are the shop's sticker price (gross); convert with vat.py.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))

from classify import is_excluded, match_key, parse_specs  # noqa: E402
from mini_dom import Node, parse_html  # noqa: E402
from polite_fetch import Blocked, PoliteFetcher  # noqa: E402
from product_parse import detect_condition, embedded_json, parse_price, products_from_ldjson  # noqa: E402

# Field spec grammar: "css" = first direct text of the first match; "css@attr" = attribute;
# "@attr" = attribute of the card itself; "css::all" = all descendant text joined. A list = fallbacks.
PRESETS: dict[str, dict] = {
    "links.hr": dict(  # nopCommerce. 64 cards per page, name+price in the listing: never open product pages.
        card="div.card[data-productid]", name="h3", price=".product-price .active",
        was=".product-price .inactive", url="a.card-link@href", sku="p.sku > span", page="?pagenumber={n}"),
    "bigbang.hr": dict(  # Nuxt, server-rendered. Price is one span per glyph, or one text node on the hdd page.
        card="article.cp", name=".cp-title", price=[".current-price .p-w::all", ".current-price::all"],
        was=".old-price", url="a@href", page="?page={n}"),
    "instar-informatika.hr": dict(  # page 1 only (24 cards): later pages come from a POST pager not implemented here.
        card="div.product-item-box[data-product_id]", name="@data-product_name", price=".standard-price",
        was=".pricelistpriceLow.prekrizena span", url="a.productEntityClick@href", sku="@data-product_sifra", page=None),
    "mikronis.hr": dict(  # the name link has no href: the product URL is on the image link.
        card="div.prod-item", name="li.item-title a@title", price="li.item-price a", url="div.item-pic a@href",
        sku_from_url=r"/(\d+)/?$", page="?page={n}"),
    "elipso.hr": dict(  # robots.txt Disallows /*?*page= : page 1 only, on purpose.
        card='div[id^="art-"]', name="img@alt", price=".artikl-price-container .fs-4",
        was=".artikl-old-price .text-decoration-line-through", url="a@href", sku="@id", sku_strip="art-", page=None),
    "futura-it.hr": dict(  # the #list block repeats the catalog with a pinned item: read #grid only.
        card="#grid div.product-item-box.grid.productEntity", name="@data-product_name", price=".price .standard-price",
        was=".price span:not(.standard-price)", url="a.productEntityClick@href", sku=".list-sku", sku_after=":",
        page="?p={n}&s=12"),
    "hgspot.hr": dict(blob="var product_list = "),  # whole category inline as JSON: one GET
}
ALIASES = {"sancta-domenica.hr": "bigbang.hr", "sd.hr": "bigbang.hr"}


class FetchError(Exception):
    """A listing page answered with a non-2xx status (after the fetcher's retries): not the same as "no products"."""


def host_key(url: str) -> str:
    h = urlsplit(url).netloc.lower().removeprefix("www.")
    return ALIASES.get(h, h)


def _read(card: Node, spec) -> str | None:
    for s in spec if isinstance(spec, list) else [spec]:
        if not s:
            continue
        css, _, attr = s.partition("@") if "::all" not in s else (s, "", "")
        if "::all" in s:
            n = card.select_one(s.replace("::all", "")) if s.replace("::all", "") else card
            val = n.text().strip() if n else None
        elif attr:
            n = card.select_one(css) if css else card
            val = n.attr(attr) if n else None
        else:
            n = card.select_one(css)
            val = n.first_text() if n else None
        if val:
            return val
    return None


def read_cards(html: str, preset: dict, base_url: str) -> list[dict]:
    root = parse_html(html)
    out = []
    for card in root.select(preset["card"]):
        sku = _read(card, preset.get("sku"))
        if sku and preset.get("sku_strip"):
            sku = sku.removeprefix(preset["sku_strip"])
        if sku and preset.get("sku_after"):
            sku = sku.split(preset["sku_after"], 1)[1].strip() if preset["sku_after"] in sku else None
        href = _read(card, preset["url"])
        url = urljoin(base_url, href) if href else None
        if not sku and url and preset.get("sku_from_url"):
            m = re.search(preset["sku_from_url"], url)
            sku = m.group(1) if m else None
        out.append({"name": _read(card, preset["name"]), "price_raw": _read(card, preset["price"]),
                    "was_raw": _read(card, preset.get("was")), "url": url, "sku": sku})
    return out


def read_blob(html: str, preset: dict, base_url: str) -> list[dict]:
    products = embedded_json(html, preset["blob"]) or []
    out = []
    for p in products:
        sale = p.get("sale_price")
        on_sale = bool(sale) and sale != "0,00"
        out.append({"name": p.get("name"), "price_raw": sale if on_sale else p.get("price"),
                    "was_raw": p.get("price") if on_sale else None,
                    "url": urljoin(base_url, p.get("href") or ""), "sku": p.get("model")})
    return out


def read_ldjson(html: str, base_url: str) -> list[dict]:
    return [{"name": p["name"], "price_raw": p["price"], "was_raw": None, "url": p["url"] or base_url,
             "sku": p["sku"], "condition": p["condition"], "in_stock": p["in_stock"]}
            for p in products_from_ldjson(html, base_url)]


def to_rows(raw: list[dict], shop: str, category: str, keep_excluded: bool = False) -> list[dict]:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = []
    for r in raw:
        price = parse_price(r["price_raw"])
        if not r["name"] or price is None or price <= 0 or not r["url"]:
            continue  # a missing, zero or negative price would rank first as "free" in a sorted table
        name = " ".join(r["name"].split())
        if not keep_excluded and is_excluded(category, name):
            continue
        specs = parse_specs(name, category)
        rows.append({"shop": shop, "category": category, "name": name, "price": price,
                     "was_price": parse_price(r.get("was_raw")), "currency": "EUR",
                     "condition": r.get("condition") or detect_condition(name), "url": r["url"], "sku": r.get("sku"),
                     "brand": specs.get("brand"), "specs": specs, "match_key": match_key(specs, category),
                     "in_stock": r.get("in_stock"), "scraped_at": now, "last_seen": now})
    return rows


def page_url(base: str, template: str, n: int) -> str:
    """`base` with the template's page parameter merged into its query, so filters (?cat=3) survive on pages 2+."""
    parts = urlsplit(base)
    paging = parse_qsl(template.format(n=n).lstrip("?"), keep_blank_values=True)
    paging_keys = {k for k, _ in paging}
    kept = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k not in paging_keys]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(kept + paging), ""))


def scan(url: str, category: str, fetcher: PoliteFetcher | None, max_pages: int = 1, html: str | None = None,
         shop: str | None = None, keep_excluded: bool = False) -> list[dict]:
    """Rows for one listing URL. `html` (a saved page) skips the network entirely."""
    shop = shop or host_key(url)
    preset = PRESETS.get(shop)
    raw: list[dict] = []
    pages = 1 if html is not None or not preset or "page" not in preset or not preset["page"] else max(1, max_pages)
    for n in range(1, pages + 1):
        target = url if n == 1 else page_url(url, preset["page"], n)
        if html is not None:
            page_html = html
        else:
            resp = fetcher.get(target)
            if not 200 <= resp.status < 300:
                raise FetchError(f"{target} answered HTTP {resp.status}: the page was not read")
            page_html = resp.text
        if preset and "blob" in preset:
            chunk = read_blob(page_html, preset, target)
        elif preset:
            chunk = read_cards(page_html, preset, target)
        else:
            chunk = read_ldjson(page_html, target)
        if not chunk:
            break  # servers answer 200 past the last page: an empty page is the end
        raw.extend(chunk)
    return to_rows(raw, shop, category, keep_excluded)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("url", nargs="?", default="")
    ap.add_argument("--category", required=True, help="hdd | monitor | phone | dock | generic")
    ap.add_argument("--max-pages", type=int, default=1, help="pages per listing (default 1, be gentle)")
    ap.add_argument("--fixture", help="saved HTML file to parse instead of fetching")
    ap.add_argument("--shop", help="host key for --fixture, e.g. links.hr")
    ap.add_argument("--json", help="write rows to this JSON file")
    ap.add_argument("--db", help="append the rows to this history SQLite file")
    ap.add_argument("--keep-excluded", action="store_true", help="keep SSDs, externals, accessories")
    a = ap.parse_args()
    if not a.url and not a.fixture:
        ap.error("give a URL or --fixture")
    if a.fixture and not (a.url or a.shop):
        ap.error("--fixture needs --shop (e.g. links.hr) or the listing URL, to pick the right reader")
    try:
        if a.fixture:
            html = open(a.fixture, encoding="utf-8").read()
            rows = scan(a.url or f"https://{a.shop}/", a.category, None, html=html, shop=a.shop, keep_excluded=a.keep_excluded)
        else:
            rows = scan(a.url, a.category, PoliteFetcher(), a.max_pages, keep_excluded=a.keep_excluded)
    except Blocked as e:
        print(f"BLOCKED: {e}\nRule zero: drop this shop (or read it by hand in a browser); never bypass.")
        sys.exit(1)
    except FetchError as e:
        print(f"FETCH FAILED: {e}\nNot the same as an empty listing: retry later or read it by hand.")
        sys.exit(1)
    for r in sorted(rows, key=lambda r: r["price"]):
        print(f"{r['price']:>9.2f}  {r['condition']:<7} {r['shop']:<24} {r['name'][:90]}")
    print(f"\n{len(rows)} rows" + ("" if rows else ": no reader for this host or no products found (see shops.md)"))
    if a.json:
        json.dump(rows, open(a.json, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if a.db:
        from history import connect, record
        conn = connect(a.db)
        print(f"{sum(record(conn, r) for r in rows)} new price observations stored in {a.db}")


if __name__ == "__main__":
    main()
