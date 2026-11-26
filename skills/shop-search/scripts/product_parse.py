"""Generic product readers: Croatian prices, condition markers, ld+json, embedded JSON blobs.

Pure functions, no network. Prefer machine-readable data over CSS: ld+json (schema.org)
first, then an embedded `var x = [...]` blob, then card markup (see listing_scan.py).
"""

from __future__ import annotations

import json
import re

# Croatian formatting: "." thousands, "," decimals. "1.319,99 €" -> 1319.99
_AMOUNT = re.compile(r"(\d{1,3}(?:\.\d{3})*|\d+),(\d{2})")
# Whole-euro prices ("99 €", "1.309 €") only when a currency token follows, so a bare spec
# figure such as "256GB" can never read as a 256 EUR price. The decimal form is tried first.
_AMOUNT_WHOLE = re.compile(r"(\d{1,3}(?:\.\d{3})*|\d+)\s*(?:€|eur\b|kn\b)", re.IGNORECASE)
# "419.99" straight out of JSON. At most 2 decimals: "1.319" is a Croatian thousands figure, not 1.319.
_PLAIN = re.compile(r"^\s*(\d+(?:\.\d{1,2})?)\s*$")


def parse_price(raw) -> float | None:
    """Float EUR from a shop's price text, a JSON number or a plain "419.99" string; None if unreadable."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return float(raw)
    raw = str(raw)
    m = _AMOUNT.search(raw)
    if m:
        return float(f"{m.group(1).replace('.', '')}.{m.group(2)}")
    m = _AMOUNT_WHOLE.search(raw)
    if m:
        return float(m.group(1).replace(".", ""))
    m = _PLAIN.match(raw)
    return float(m.group(1)) if m else None


# Shops flag non-new stock in the product name. Word-anchored: a bare "demo" substring would
# mark a new phone whose model contains those letters as ex-display.
_CONDITION_RE = {
    "used": re.compile(r"\brabljen\w*|\bobnovljen\w*|\brefurbished\b|\brecertified\b|\bgebraucht\b", re.I),
    "display": re.compile(r"\bizlo[zž]ben\w*|\bdemo\b|\bopen[ -]?box\b|\bb-ware\b", re.I),
}


def detect_condition(name: str | None) -> str:
    for condition, pattern in _CONDITION_RE.items():
        if name and pattern.search(name):
            return condition
    return "new"


_LD_SCRIPT = re.compile(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.S | re.I)


def ld_json_nodes(html: str) -> list[dict]:
    """Every dict found in every ld+json block, flattened out of arrays and @graph wrappers."""
    out: list[dict] = []

    def walk(x):
        if isinstance(x, list):
            for i in x:
                walk(i)
        elif isinstance(x, dict):
            out.append(x)
            if "@graph" in x:
                walk(x["@graph"])

    for raw in _LD_SCRIPT.findall(html):
        try:
            walk(json.loads(raw.strip()))
        except ValueError:
            continue
    return out


def _types(node: dict) -> set[str]:
    t = node.get("@type")
    return set(t) if isinstance(t, list) else {t} if t else set()


def _offer_fields(offers) -> dict:
    """price/currency/in_stock/url from an Offer, a list of Offers or an AggregateOffer."""
    if isinstance(offers, list):
        offers = next((o for o in offers if isinstance(o, dict)), {})
    offers = offers or {}
    price = offers.get("price", offers.get("lowPrice"))
    avail = str(offers.get("availability") or "")
    return {
        "price": parse_price(price),
        "currency": offers.get("priceCurrency") or "EUR",
        "in_stock": avail.endswith("InStock") if avail else None,
        "url": offers.get("url"),
    }


def _brand(node: dict) -> str | None:
    b = node.get("brand")
    return (b.get("name") if isinstance(b, dict) else b) or None


def products_from_ldjson(html: str, base_url: str = "", prefer: str | None = None) -> list[dict]:
    """Normalised products from schema.org markup.

    Reads Product (also inside ItemList / BuyAction / ProductGroup.hasVariant). `prefer`:
      "buyaction" - use only BuyAction.object products (refurbed monitors: the ProductGroup's
                    own variant offer can be stale, OutOfStock or 0, while the BuyAction is live)
      "group"     - use only ProductGroup variants (refurbed phones)
      None        - every Product found, deduplicated by (name, price).
    Rows: name, price, currency, in_stock (True/False/None), url, sku, brand, condition.
    """
    nodes = ld_json_nodes(html)
    found: list[dict] = []

    def add(p: dict, parent_name: str | None = None, parent_brand: str | None = None):
        fields = _offer_fields(p.get("offers"))
        name = p.get("name") or parent_name
        if not name or fields["price"] is None:
            return
        size = p.get("size")
        if parent_name and size and size not in name:
            name = f"{name} {size}"
        cond = str((p.get("offers") or {}).get("itemCondition", "")) if isinstance(p.get("offers"), dict) else ""
        found.append({
            "name": " ".join(str(name).split()),
            "price": fields["price"], "currency": fields["currency"], "in_stock": fields["in_stock"],
            "url": fields["url"] or p.get("url") or base_url, "sku": p.get("sku") or p.get("mpn"),
            "brand": _brand(p) or parent_brand,
            "condition": "used" if "Refurbished" in cond or "Used" in cond else detect_condition(name),
        })

    for n in nodes:
        t = _types(n)
        if prefer == "buyaction":
            obj = n.get("object")
            if "BuyAction" in t and isinstance(obj, dict) and "Product" in _types(obj):
                add(obj)
            continue
        if prefer == "group":
            if "ProductGroup" in t:
                for v in n.get("hasVariant") or []:
                    if isinstance(v, dict):
                        add(v, n.get("name"), _brand(n))
            continue
        if "Product" in t:
            add(n)
        elif "ProductGroup" in t:
            for v in n.get("hasVariant") or []:
                if isinstance(v, dict):
                    add(v, n.get("name"), _brand(n))
        elif "ItemList" in t:
            for el in n.get("itemListElement") or []:
                item = el.get("item") if isinstance(el, dict) and "item" in el else el
                if isinstance(item, dict) and "Product" in _types(item):
                    add(item)
    seen, uniq = set(), []
    for p in found:
        key = (p["name"], p["price"])
        if key not in seen:
            seen.add(key)
            uniq.append(p)
    return uniq


def embedded_json(html: str, marker: str):
    """Decode the JSON value that follows `marker` (e.g. "var product_list = ").

    Decodes only the JSON prefix with raw_decode: the blob is followed by a bare `;`, and a
    product description can itself contain a literal "];", so hunting for a closing "];" breaks.
    Returns None when the marker is absent or the value is not valid JSON.
    """
    idx = html.find(marker)
    if idx == -1:
        return None
    try:
        value, _ = json.JSONDecoder().raw_decode(html, idx + len(marker))
    except ValueError:
        return None
    return value
