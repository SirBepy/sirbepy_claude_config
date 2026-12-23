"""Build the ONE deals page from a results JSON and templates/deals-preview.html.

    python build_deals_page.py results.json --out deals.html [--template path]
    python build_deals_page.py --example                     # prints the example results JSON path

The page is then pushed with the show_preview tool (or /preview) under one stable slug, e.g.
shop-search-<topic>-<date>. Always build it from this template; never hand-write the HTML.

results.json (see ../templates/deals-results.example.json):
  title, intro                 strings
  picks   [{rank, shop, what, total, why, links:[{text,url}]}]    1 to 3 recommended cards, green
  actions ["..."]              optional "What to do" bullets
  rows    [{shop, what, total (number, the sort key), pick (1..3 or null), status, status_text,
            sources ["app"|"web"], details [[label, value],...], links:[{text,url}]}]
          status: current | announced | bad | none. A pick can be neither "bad" (not in stock) nor
          "announced" (a future campaign is not a price): the builder refuses it.
  sort_line, footnote          optional strings (sort_line defaults to the standard sentence)
  sections [{title, blocks:[{heading, text, table:{columns, rows:[[cell,...]]}, muted}]}]   collapsed
          cell: "text" or {text, url, n (right-align), tag (cur|ann|bad|rec|app|web)}
  not_verified                 optional string, the amber box at the bottom

Inline markup in any string: [[cur|CURRENT]] makes a tag (cur, ann, bad, rec, app, web); **bold**.
Everything else is HTML-escaped. Green means recommended, and nothing else.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
TEMPLATE = SKILL_DIR / "templates" / "deals-preview.html"
EXAMPLE = SKILL_DIR / "templates" / "deals-results.example.json"

_TAG = re.compile(r"\[\[(cur|ann|bad|rec|app|web)\|(.+?)\]\]")
_BOLD = re.compile(r"\*\*(.+?)\*\*")
STATUS_TAG = {"current": ("cur", "CURRENT"), "announced": ("ann", "ANNOUNCED"), "bad": ("bad", "NOT IN STOCK")}
SOURCE_TAG = {"app": ("app", "APP"), "web": ("web", "WEB"), "browser": ("web", "BROWSER")}
TAG_KINDS = frozenset({"cur", "ann", "bad", "rec", "app", "web"})  # the only values that may reach a class attribute


def esc(s) -> str:
    out = html.escape(str(s if s is not None else ""))
    out = _TAG.sub(lambda m: f'<span class="tag {m[1]}">{m[2]}</span>', out)
    return _BOLD.sub(r"<b>\1</b>", out)


def tag(kind: str, text: str) -> str:
    if kind not in TAG_KINDS:
        raise ValueError(f"unknown tag {kind!r}: use one of {sorted(TAG_KINDS)}")
    return f'<span class="tag {kind}">{html.escape(text)}</span>'


def safe_url(url) -> str:
    """The input is agent-written, so a `javascript:` or `data:` href is refused rather than rendered."""
    u = str(url).strip()
    if not re.match(r"https?://", u, re.I):
        raise ValueError(f"link url {u!r} is not http(s)")
    return html.escape(u, quote=True)


def links(items) -> str:
    return " | ".join(f'<a href="{safe_url(l["url"])}">{esc(l["text"])}</a>' for l in items or [])


def money(v) -> str:
    return f"{v:.2f}" if isinstance(v, (int, float)) else esc(v)


def validate(res: dict) -> None:
    picks = res.get("picks") or []
    if not 1 <= len(picks) <= 3:
        raise ValueError("picks must hold 1 to 3 recommended cards")
    for r in res.get("rows") or []:
        n = r.get("pick")
        if n is None:
            continue
        if not 1 <= n <= len(picks):
            raise ValueError(f"row {r.get('shop')!r}: pick {n} has no matching card")
        if r.get("status") in ("bad", "announced"):
            raise ValueError(f"row {r.get('shop')!r} is {r['status']} and cannot be a recommended pick")


def render_picks(picks) -> str:
    return "\n".join(
        '<div class="card">'
        f'<div class="rank">{esc(p["rank"])}</div><div class="shop">{esc(p["shop"])}</div><div>{esc(p["what"])}</div>'
        f'<div class="total">{esc(p["total"])}</div><div class="why">{esc(p["why"])}</div>{links(p.get("links"))}</div>'
        for p in picks)


def render_actions(actions) -> str:
    if not actions:
        return ""
    return '<div class="box"><b>What to do</b><ul>' + "".join(f"<li>{esc(a)}</li>" for a in actions) + "</ul></div>"


def render_rows(rows) -> str:
    ordered = sorted(rows, key=lambda r: (r.get("total") is None, r.get("total") or 0))
    out = []
    for i, r in enumerate(ordered, 1):
        tags = []
        if r.get("pick"):
            tags.append(tag("rec", f"PICK {r['pick']}"))
        if r.get("status") in STATUS_TAG:
            kind, text = STATUS_TAG[r["status"]]
            tags.append(tag(kind, r.get("status_text") or text))
        details = "".join(f"<dt>{esc(k)}</dt><dd>{esc(v)}</dd>" for k, v in r.get("details") or [])
        srcs = " ".join(tag(*SOURCE_TAG[s]) for s in r.get("sources") or [] if s in SOURCE_TAG)
        if srcs:
            details += f"<dt>Read via</dt><dd>{srcs}</dd>"
        link_html = links(r.get("links"))
        out.append(
            f'<details class="row{" green" if r.get("pick") else ""}"><summary><span>{i}</span>'
            f'<span><b>{esc(r["shop"])}</b></span><span>{esc(r.get("what", ""))}</span>'
            f'<span class="t">{money(r.get("total"))}</span><span>{" ".join(tags)}</span></summary>'
            f'<div class="d">{link_html}<dl>{details}</dl></div></details>')
    return "\n\n".join(out)


def cell(c) -> str:
    if isinstance(c, dict):
        text = esc(c.get("text", ""))
        if c.get("tag"):
            text = tag(c["tag"], str(c.get("text", "")))
        if c.get("url"):
            text = f'<a href="{safe_url(c["url"])}">{text}</a>'
        return f'<td class="n">{text}</td>' if c.get("n") else f"<td>{text}</td>"
    return f"<td>{esc(c)}</td>"


def render_sections(sections) -> str:
    out = []
    for s in sections or []:
        body = []
        for b in s.get("blocks") or []:
            if b.get("heading"):
                body.append(f"<h3>{esc(b['heading'])}</h3>")
            if b.get("text"):
                body.append(f"<p>{esc(b['text'])}</p>")
            t = b.get("table")
            if t:
                head = "".join(f"<th>{esc(c)}</th>" for c in t["columns"])
                trs = "".join("<tr>" + "".join(cell(c) for c in row) + "</tr>" for row in t["rows"])
                body.append(f"<table><tr>{head}</tr>{trs}</table>")
            if b.get("muted"):
                body.append(f'<p class="muted">{esc(b["muted"])}</p>')
        out.append(f'<details class="sec"><summary>{esc(s["title"])}</summary>\n' + "\n".join(body) + "\n</details>")
    return "\n\n".join(out)


def build(res: dict, template: str | None = None) -> str:
    validate(res)
    template = template if template is not None else TEMPLATE.read_text(encoding="utf-8")
    n_picks = len(res["picks"])
    sort_line = res.get("sort_line") or (
        "**Sorted by total price, cheapest first.** Green rows are my "
        f"{n_picks} recommended picks and are not necessarily the cheapest. Click a row for the details.")
    fills = {
        "TITLE": esc(res["title"]), "INTRO": esc(res.get("intro", "")), "PICKS": render_picks(res["picks"]),
        "ACTIONS": render_actions(res.get("actions")), "SORT_LINE": esc(sort_line),
        "ROWS": render_rows(res.get("rows") or []), "FOOTNOTE": esc(res.get("footnote", "")),
        "SECTIONS": render_sections(res.get("sections")),
        "NOT_VERIFIED": f'<div class="warn"><b>Not verified:</b> {esc(res["not_verified"])}</div>' if res.get("not_verified") else "",
    }
    page = template
    for key, val in fills.items():
        page = page.replace("{{" + key + "}}", val)
    left = re.findall(r"\{\{[A-Z_]+\}\}", page)
    if left:
        raise ValueError(f"template placeholders left unfilled: {left}")
    return page


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("results", nargs="?")
    ap.add_argument("--out", default="deals.html")
    ap.add_argument("--template")
    ap.add_argument("--example", action="store_true")
    a = ap.parse_args()
    if a.example:
        print(EXAMPLE)
        return
    if not a.results:
        ap.error("give a results.json")
    res = json.load(open(a.results, encoding="utf-8"))
    tpl = Path(a.template).read_text(encoding="utf-8") if a.template else None
    try:
        Path(a.out).write_text(build(res, tpl), encoding="utf-8")
    except ValueError as e:
        print(f"REFUSED: {e}")
        sys.exit(1)
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()
