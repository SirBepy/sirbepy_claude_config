---
name: shop-search
description: Search Croatian and EU shops for the best deal on a product, net of VAT. Black Friday prices, price comparison.
---

# /shop-search

> Find the best deal on a product across Croatian and EU shops, net of VAT, with every price dated and re-checkable.

Find the best price for a product across Croatian and EU shops without the old shop-scraper app. Everything needed is in this folder:
`shops.md` (every shop: platform, URLs, quirks, what is dropped), `categories.md` (how phone, monitor, hdd, dock are classified and
scored, the CMR/SMR rule), `scripts/` (standalone, stdlib only, Python 3.10+), `templates/` (the one results page).

## Rule zero (never negotiable)

Honest User-Agent, robots.txt obeyed, Crawl-delay honored, 3 s between requests to a host. A 403, CAPTCHA or bot challenge means the
shop is dropped: never spoof a browser, never rotate IPs, never solve a challenge, never run a headless browser against a wall.
eBay and classifieds are read by hand only. Amazon.de and Amazon.it may be read with an isolated Playwright browser (step 5).
`scripts/polite_fetch.py` enforces this for every script.

## Coverage rule (never negotiable)

A default run reads EVERY shop in the `shops.md` roster that matches the category, never a handful. A re-check (Black Friday, Cyber
Monday, "check again") reads the SAME roster as the first check, never a subset. Keep a read log (`[{"host","status","note"}]`) as you
go and finish with `python scripts/coverage.py --log read.json --category hdd [--baseline first.json]`. The answer lists every shop
unread and why (no DNS, 403, robots, not stocked, not reached): "not found" is not "no deal", and a short list is never presented as
the whole market. Exit code 1 means the answer is not complete yet.

## Workflow

1. **Ask first, in one question card:** the product (exact model or the requirements), the budget, how many units, the deadline.
   Black Friday or a campaign date changes what "now" means.
2. **The buyer is a PDV-paying company.** Compare NET of VAT, never the sticker price. Croatian gross / 1.25. EU B2B with a valid
   VAT ID is 0 percent VAT on the invoice (reverse charge): strip the seller country's rate from the gross price instead
   (Austria / 1.20). Add shipping, net. `python scripts/vat.py --help`. Whether shipping VAT also comes off is unverified per shop: say so.
3. **Croatian shops, with the scripts:** `python scripts/listing_scan.py <listing url> --category hdd|monitor|phone|dock --json rows.json`
   per shop listing from `shops.md`. Rows come back classified (specs, condition, match key). `python scripts/score.py rows.json --category hdd --tb 4`
   ranks them (best two-brand pair, docks). For a shop with no preset the generic reader uses schema.org ld+json; if it finds
   nothing, read the page by hand. Scanned prices are GROSS: scores and pairs compare them as given, so convert to net with
   `vat.py` before presenting totals or mixing in an EU price. hgspot.hr takes about two minutes per page by design (Crawl-delay 120).
4. **Web-only Croatian and EU B2B shops and comparison sites:** read the shop's own public product page (the list is in `shops.md`).
   Comparison sites (Heise Preisvergleich, nabava.net) find shops; never quote their price: re-read it on the shop's page.
   For an unknown shop run `python scripts/probe_shop.py <host>` first (robots, crawl delay, platform, bot wall verdict).
   **Discovery of new local shops:** every run, search nabava.net and Heise for the product, plus a web search for the model plus
   "cijena". Any Croatian shop that appears and is not in the roster gets `probe_shop.py`, then a product-page read, then a new row
   in the `shops.md` roster. Comparison sites are for finding shops only.
5. **Amazon.de and Amazon.it (Playwright, allowed by the dev 2026-11-30):** follow the "Amazon" section in `shops.md`: isolated browser,
   honest user agent, no login, no ordering, low rate, stop on the first captcha and log it as unread. Amazon-sold offers only.
   eBay and classifieds: by hand or skip.
6. **Check the claim:** "Black Friday price" and "lowest price" are verified against the shop's own price-history line or
   `scripts/history.py` (append-only SQLite, `--db` on listing_scan). A campaign banner is ANNOUNCED, not a price.
7. **Present ONE preview page.** Write a results JSON and **ALWAYS build the page from `templates/deals-preview.html` with
   `python scripts/build_deals_page.py results.json --out deals.html`** (the layout and field list are in
   `templates/deals-results.example.json`), then push it with show_preview under one stable slug (`shop-search-<topic>-<date>`).
   Never hand-write the HTML. Layout: 3 green recommended cards first (green means recommended, nothing else), then one price-sorted list
   with a stated sort line, details folded per row, group sections and the dock table collapsed. Tags: CURRENT, ANNOUNCED, NOT IN STOCK,
   APP (read by the scripts) or WEB (read by hand). Always end with a "Not verified" box.

## Honesty rules for the answer

- Every price carries the date it was read and a way to re-check. Prices are stale after a day: say so.
- Never recommend a drive whose CMR or part number is UNKNOWN for a NAS. Never mix SMR in a pair.
- Every answer carries the coverage output: shops read, shops unread with the reason, any shop the baseline read that this run did not.
- State what could not be read (bot-walled, no DNS, delivery to Croatia unconfirmed, R1 invoice not stated). "Not found" is not "no deal".
- A same-brand cheaper pair is a different pick from the two-brand safe pair: label both.

## Scripts (all in `scripts/`; the runnable ones print `--help`)

| Script | Does |
|---|---|
| `polite_fetch.py` | The only way scripts touch the network: robots incl. wildcards, crawl delay, honest UA, wall detection |
| `listing_scan.py` | Shop listing to classified rows (presets for the 6 app shops, hgspot JSON blob, generic ld+json, `--fixture` offline) |
| `classify.py`, `product_parse.py`, `mini_dom.py` | Name parsers (hdd/monitor/phone), price and condition, ld+json, a tiny HTML selector engine |
| `score.py` | Scorers, CMR safe offers, best two-brand pair, docks, ranking |
| `vat.py` | Net and landed cost: domestic, EU B2B, non-EU |
| `history.py` | Append-only price history in SQLite, trend per match key |
| `probe_shop.py` | robots, crawl delay, platform fingerprint, DROP verdict |
| `coverage.py` | Read log vs the `shops.md` roster (and a first-check baseline): lists every unread shop |
| `build_deals_page.py` | Results JSON plus the template to the one deals page |
| `test_shop_search.py` | Offline tests: `python scripts/test_shop_search.py` (run after any script change) |

Set `SHOP_SEARCH_CONTACT` to a contact address to add it to the User-Agent; unset, the UA stays honest without one.
The company VAT ID is never written into this skill: when a shop needs it, ask the dev at that step.

## MANDATORY final step: update this skill (after every use)

Before ending the turn, review what this run taught that a future run would otherwise rediscover:

- a shop quirk, a shop that now works, a shop that is bot-walled or dropped, a changed URL or selector
- a new parser, preset or script worth keeping, or a bug found in a bundled script
- a classifier rule (a new CMR line, SMR part number, accessory word, condition marker)
- a price trap (fake was-price, cash-price discount, shipping surprise) or a better workflow step

If anything qualifies, **in the same turn**: put new scripts in `scripts/` (stdlib only, with a test in `test_shop_search.py`),
new facts in `shops.md` or `categories.md` (state the date and what was read), run `python scripts/test_shop_search.py` and
`python ci/check_skill_frontmatter.py` from the `~/.claude` repo, then commit by path with `/commit` in the `~/.claude` repo.
If nothing new was learned, say "shop-search: nothing new learned" in the closing message and skip the edit. Never save secrets,
tokens, the company VAT ID or OIB, or one-off prices as lasting facts.
