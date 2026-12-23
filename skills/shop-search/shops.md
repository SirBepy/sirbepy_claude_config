# Shops: how each one is read

Facts below were verified when the shop-scraper app was built (2026-07 to 2026-11-25). Shops change: when a
reader returns 0 rows, run `scripts/probe_shop.py <host>` and `--fixture` a saved page before blaming the
product. Preset selectors live in `scripts/listing_scan.py` `PRESETS`; this file says why they are shaped so.

All prices are the sticker price, gross of 25 percent Croatian PDV. Convert with `scripts/vat.py`.

## Rule zero (applies to every row below)

- Honest User-Agent (`shop-search/1.0 (personal price comparison)`), never ClaudeBot or GPTBot: mall.hr's
  robots.txt Disallows those by name, and claiming to be a browser is spoofing.
- robots.txt obeyed, including wildcard rules (`polite_fetch.py` checks `*` and `$` itself, Python's own parser does not).
- `Crawl-delay` honored by hand, 3 s floor between requests to one host even when none is declared.
- A 403, a CAPTCHA or a challenge page ("just a moment", datadome, cf-chl, incapsula) means the shop is dropped.
  No header tricks, no IP rotation, no headless browser to beat it.
- If the listing carries name and price, never open product pages (links.hr: 227 phones in 6 requests).
- eBay and classifieds (Njuskalo) are never scripted. Read them by hand in the browser, or skip.
- Amazon.de and Amazon.it: Joe lifted the no-reading rule on 2026-11-30, see "Amazon" below for the only allowed method.

## Shop roster (the default run reads EVERY row; `scripts/coverage.py` parses this table)

A default run, and every re-check, covers all rows whose `cats` match the category. Not 4 shops. A shop that cannot be read
stays in the report as unread with its reason. New shops found by the discovery step (see SKILL.md) are added here as rows.

| host | cats | how |
|---|---|---|
| links.hr | all | `listing_scan.py` preset |
| bigbang.hr | phone, monitor, hdd | `listing_scan.py` preset |
| instar-informatika.hr | all | `listing_scan.py` preset, page 1 only |
| hgspot.hr | all | `listing_scan.py` preset, inline JSON blob, 120 s Crawl-delay |
| mikronis.hr | all | `listing_scan.py` preset |
| elipso.hr | phone, monitor | `listing_scan.py` preset, page 1 only by robots |
| futura-it.hr | phone, monitor, hdd | `listing_scan.py` preset |
| refurbed.hr | phone, monitor | product pages only, refurbished |
| senetic.hr | hdd, dock, monitor | product page by hand, `/product/<part number>`; robots blocks its search |
| tech24.hr | hdd, dock, monitor | product page by hand; robots blocks its search, category grid renders empty |
| ipon.hr | hdd, monitor | product page by hand |
| supernet.hr | hdd, monitor | product page by hand |
| geniuzcom.at | hdd | EU B2B product page by hand |
| alternate.de | hdd, monitor | product page by hand, Croatia delivery is a quote |
| tehnomedia.hr | all | no DNS from this machine on 2026-11-27 and 2026-11-30: report unread |
| gigatron.hr | all | no DNS or 403: report unread |
| enter.hr | all | no DNS or 403: report unread |
| bazzar.hr | all | 403: report unread |
| ekupi.hr | all | campaign page only so far, read a product page |
| amazon.de | all | Playwright read, see "Amazon" below |
| amazon.it | all | Playwright read, see "Amazon" below |

Not read at all yet (UNVERIFIED, try the probe, then add a row): Telebit, Protis. Dropped for good: see the dropped table.

## Shops the app crawls (all have `b2b_invoice` true: official retailers that issue an R1 invoice on request)

| Host | Platform | Works | Delay | Categories wired |
|---|---|---|---|---|
| links.hr | nopCommerce on IIS | yes | 3 s | phone, monitor, hdd, dock |
| bigbang.hr | Nuxt/Vue behind Cloudflare, server-rendered | yes | 3 s | phone, monitor, hdd |
| instar-informatika.hr | custom .NET (IIS) | page 1 only | 3 s | phone, monitor, hdd, dock |
| hgspot.hr | custom, Cloudflare | yes, slow | 120 s | phone, monitor, hdd, dock |
| mikronis.hr | custom .NET (IIS) | yes | 3 s | phone, monitor, hdd, dock |
| elipso.hr | custom | page 1 only, by robots | 3 s | phone, monitor |
| futura-it.hr | custom ASP.NET (IIS) | yes | 3 s | phone, monitor, hdd |
| refurbed.hr | multi-tenant marketplace | product pages only | 3 s | phone, monitor (refurbished) |

### links.hr (nopCommerce)

- Listings: `/hr/mobiteli-010301`, `/hr/monitori-010601`, `/hr/tvrdi-diskovi-hdd-010506`, `/hr/eksterna-kucista-i-dodaci-010905`.
  Feature phones at `/hr/klasicni-mobiteli-010302` (not wired). Category URLs end in 6 digits, product URLs in 9+.
- Pagination `?pagenumber=N` (the JS pager hides it behind `data-page`, the server accepts it). 64 cards per page. The server
  answers 200 past the last page: an empty page ends the scan.
- Cards: `div.card[data-productid]`. Anchor on `div.card`: the like button repeats `data-productid`, so the bare attribute
  counted 255 cards where there were 64.
- Price `.product-price .active`, struck-through old price `.product-price .inactive`, name `h3`, link `a.card-link`, SKU `p.sku > span`.
- Product page also shows "price on <date>" history lines (IronWolf 179.99 on 2026-09-10 vs 249.99 on 2026-11-25): a useful honesty
  check on any "Black Friday" claim. Warranty seen: 36 months on the HDD page. Complaints in writing by email.
- Black Friday: daily discounts all November, none were hard drives.

### bigbang.hr (Nuxt, Sancta Domenica)

- `www.bigbang.hr` IS sancta-domenica.hr (301 to here). `sd.hr` does not resolve.
- Listings: `/mobilni-uredaji/mobiteli/smartphone/`, `/klasicni-mobiteli/`, `/racunala-i-it-oprema/racunala-i-monitori/monitori/`,
  `/racunala-i-it-oprema/racunalne-komponente/hdd/ssd-diskovi-ugradni/` (mixed HDD and SSD: the SSDs are dropped by the classifier).
- Pagination `?page=N` (verified disjoint pages, phone page 8 has cards, 9 none). Cards `article.cp`, name `.cp-title`, link `a`.
- robots.txt Disallows `/api/`; irrelevant because the rendered HTML has everything. `__NUXT_DATA__` is a devalue-encoded array: do not decode it.
- Price: on phone and monitor pages one span per glyph (`.current-price .p-w`), so join all descendant text. On the HDD page it is one
  text node: fall back to `.current-price`. Old price `.old-price`.
- Its campaign pages were not readable from the build machine on 2026-11-25 (403 or no DNS): see the dropped table.

### instar-informatika.hr (.NET)

- Listings: `/mobiteli/10/`, `/monitori/59/`, `/hdd-diskovi-2228/2228/`, `/docking-stalci-i-ciscenje/1115/`.
  `/mobiteli-tableti/2/l/` is a promo hub with a best-seller widget, not the catalog.
- Page 1 is plain HTML (24 cards: `div.product-item-box[data-product_id]`); later pages come from a POST `/filter_product` with a JSON
  body and an antiforgery `XSRF-TOKEN` header taken from `html[data-token]` plus cookies, and `currentSearchOption = {...}` in the page.
  It is the site's own pager, not a bot guard, but the skill reads **page 1 only**: the POST pager is not bundled.
  Read the rest by hand or add a pager helper when a deal needs it.
- Name `data-product_name` (HTML-decoded, keeps the real `"` for inches), SKU `data-product_sifra`, price `.standard-price`.
- Trap: the non-crossed "lowest price in the last 30 days" figure (EU Omnibus) can be LOWER than the current price. Only
  `.pricelistpriceLow.prekrizena span` is a real was-price.
- Titles may drop the part number (an IronWolf title showed no ST number and said 5900 rpm): confirm the model before ordering.
- Warranty note seen: 6 months seller liability for commercial contracts.

### hgspot.hr (custom, Cloudflare)

- robots.txt `Crawl-delay: 120`. Scrapy ignores that; this skill does not. One page costs about two minutes, by design.
- Listings: `/mobiteli-i-oprema/mobilni-telefoni/smartphones` (and `/klasicni-mobiteli`), `/it-oprema/monitori/monitori`,
  `/it-oprema/komponente/tvrdi-diskovi`, `/it-oprema/pohrana-podataka/kucista-za-tvrde-diskove`.
- The whole category ships inline as `var product_list = [...];` JSON (hundreds of products in ONE GET, no server pagination, no XHR).
  Decode only the JSON prefix with `raw_decode`: the array is followed by a bare `;` and a description can contain a literal `];`.
- Fields: `name`, `price`, `sale_price` ("0,00" means no sale), `href`, `model` (SKU). Prices are Croatian strings ("230,00").
- Working read method (verified 2026-11-30): the normal category listing is client-rendered for the browser, but the `var product_list`
  blob is in the raw HTML, so `listing_scan.py <listing url> --category hdd` reads it with plain polite_fetch, no browser. The
  campaign page `/akcija/black-friday-2026/ponuda/` is only `{{...}}` templates: never read prices there. Decode the body with
  `errors="replace"`, a few shop pages carry bytes that are not valid UTF-8.
- Shipping seen: 5.99 gross. Warranty: its own guarantee sheet, complaints in writing within 15 days.
- Black Friday: campaign page announced a webshop campaign from 2026-11-27 00:30 to 2026-11-30 23:59 with no storage items listed
  when read: that is ANNOUNCED, not a price. Re-read on the day.
- Doubles as the cheapest source of WD Red Plus 4 TB (WD40EFZZ 230.00) on 2026-11-25.

### mikronis.hr (.NET)

- Listings under `/katalog/...` (phones `elektronika/mobiteli-i-tableti/mobiteli/`, monitors `informatika/racunalna-periferija/monitori-za-racunala/`,
  hdd `informatika/komponente/hdd-i-ssd/hdd/`, docks `informatika/pohrana-podataka/hdd-kucista-i-dock-station/`).
- Server-rendered, 24 cards per page, pagination `?page=N` (robots only disallows `/mini-profiler-resources/*`). `div.prod-item`.
- The name link has an `onclick` and NO href: the product URL is on the image link (`div.item-pic a`). The trailing number of the URL
  (`.../54512`) is the only id the shop exposes, used as the SKU.
- Name from `li.item-title a@title`. Price from `li.item-price a`: promo-code cards nest it differently, anchoring on `.price-now` silently
  dropped every PROMO KOD card. The "najniza cijena u prethodnih 30 dana" figure is not a was-price: ignore it.

### elipso.hr (custom)

- Listings `/mobile/mobiteli/`, `/informatika/monitori/`. Cards `div[id^="art-"]` (id suffix is the SKU), name `img@alt`,
  price `.artikl-price-container .fs-4`, struck-through reference price `.artikl-old-price .text-decoration-line-through` (the only was-price
  the site shows, and it is the Omnibus 30-day low).
- robots.txt: `Disallow: /*?*page=`. So page 2 and up are never requested: the honest crawl is smaller than the catalog (36 phones).
  Do not work around it. It lists only external drives for hdd, so it is not used for internal drives.

### futura-it.hr (ASP.NET)

- Listings `/mobiteli/272/`, `/monitori-71/71/`, `/hard-disk-hdd-35-/37/`. Pagination `?p=N&s=12`.
- The page renders the same catalog twice: `#list` (a "best sellers" template with a pinned first item repeating on every page) and
  `#grid`. Read `#grid div.product-item-box.grid.productEntity` only. The `div.product-box` further down is dead markup.
- Name `data-product_name`, price `.price .standard-price`, SKU `.list-sku` ("Sifra: ..."), link `a.productEntityClick`.
- Quirk: shows a 10 percent cash or bank-transfer price (IronWolf 237.60 against 264.00 list). Say which one you used.
- The monitor page mixes in accessories (stands, mounts): the classifier drops them. Shipping seen: 7.50 gross.

### refurbed.hr (refurbished only)

- The category pages are JS-paginated (`?page=2` returns the same 28 items). The data is in the sitemap tree: `/sitemap.xml` is a
  sitemap index; entries containing `phones/products.xml` (also matches `smartphones`, exclude `headphones` and `accessories`) and
  `monitors/products.xml` list the product pages (about 1369 phone URLs over about 25 sitemaps).
- Each product page has ld+json with BOTH a `ProductGroup` (variants with `size`, offers) and a `BuyAction` wrapping a `Product`.
  The ProductGroup's single-colour variant can be stale (OutOfStock, price 0) while the BuyAction is current. Pick the block by
  category: phone reads ProductGroup variants that are InStock, monitor reads BuyAction. Never sniff which shape is present.
- The brand field is localized into Croatian for English-word brands (Honor became "Postovanje"): trust the brand field only when it is a
  known phone brand, else use the model name (which leads with the real brand). Apple's model does not repeat the brand.
- Every offer is refurbished: condition is set by the shop, not sniffed from the name. Colour is dropped from the name so match keys
  do not split.
- `scripts/` reads a single product page with the generic ld+json reader (`listing_scan.py <product url> --category phone`).
  The sitemap walk (thousands of requests at 3 s) is deliberately not bundled.

## Web-only shops (read by hand from the shop's own page, not in the app)

Read on 2026-11-25 for the 4 TB NAS hunt. Prices are only valid for that day.

| Shop | Platform / how to read | Notes |
|---|---|---|
| Senetic.hr | product page `/product/<part number>`, plain HTML | checkout has a "buying as company" selector; RMA portal for company returns; shipping 10.50 gross; 14-day return is consumer-only |
| Tech24.hr | `tech24.hr/proizvod/<slug>/` | supplier stock, 7 to 11 working days; shipping 5.00 gross; page shows an old price with a date; 24 months warranty |
| iPon.hr (iponcomp.hr) | `/shop/proizvod/<slug>/<id>` | showed not in stock when read; business buyers get 12 months per its terms, no withdrawal for business |
| Supernet.hr | product page | IronWolf 216.00, terms state R1, 3 years |
| geniuzcom.at (Austria) | `geniuzcom.at/<slug>`, shows net and gross, price history line on page | EU B2B: 0 percent VAT with a valid VAT ID (reverse charge), shipping 14.90 per parcel via Austrian Post; the IronWolf page said "not available in your delivery country": check the cart; AGB gives business buyers 1 year statutory warranty, withdrawal is consumer-only |
| alternate.de | product page | Croatia delivery is a quote request only (UPS 16.90 or 18.90), VAT-free sale not stated: ask the shop |
| Heise Preisvergleich (DE/AT) | public comparison pages | found shops and price ranges; never trust a row until read on the shop's own page |
| nabava.net (HR) | public comparison page | shop discovery; 43 IronWolf offers from 210.30 on 2026-11-25 |
| Amazon.de, Amazon.it | Playwright, see "Amazon" below | 2026-11-25 hand read: shows "Delivers to Croatia"; no Amazon-sold 4 TB CMR drive was found, third-party listings are excluded; .fr, .es were not read |
| tehnomedia.hr | no DNS from this machine on 2026-11-30 | report as unread, never as "no deal" |

## Amazon (Amazon.de and Amazon.it only, rule from Joe 2026-11-30)

- Allowed: a Playwright browser that Claude launches itself (fresh isolated profile, throwaway port), honest user agent (the
  default Playwright UA names HeadlessChrome: set it to `shop-search/1.0 (personal price comparison)`, never a Chrome string),
  no login, no cart, no ordering, one search page plus the product pages of the top few hits, at least 3 s between page loads.
- Stop on the first CAPTCHA, robots challenge or "automated access" notice: mark the shop unread with that reason, do not solve it,
  do not retry in that run. Same rule zero as every other shop.
- Only "Dispatched from and sold by Amazon" counts. Third-party marketplace sellers and "More buying choices" are excluded.
  Read the price, the stock line, "Delivers to Croatia" and the delivery cost; Amazon.de prices are gross at 19 percent DE VAT,
  Amazon.it at 22 percent: strip with `vat.py` and say whether a business-account net price could differ (not verified).
- The browser snapshot is huge: save it to a file and parse it with a python script instead of reading it whole.
- 2026-11-30: the first attempt to drive Amazon with the Conductor browser tools was denied by the permission classifier before the
  rule above existed. UNVERIFIED: whether the isolated Playwright path reads Amazon cleanly. The first run that tries it records
  the outcome here (page loaded, captcha, price found) in the same turn.

## Dropped, bot-walled or unreachable (rule zero: stays dropped)

| Host | Why |
|---|---|
| mall.hr | robots allows us, the WAF returns 403 plus a bot challenge to an honest UA. Out permanently. |
| idealo, geizhals | blocked automated reads: no price-history lows from them |
| camelcamelcamel, Keepa | 403 or script-only: no Amazon history from them |
| gigatron, enter, tehnomedia, bigbang campaign pages | 403 or no DNS from the build machine on 2026-11-25: UNVERIFIED, not "no deal" |
| emmezeta.hr | no bot protection, but it had no live phone category when checked (out for now) |
| sd.hr | does not resolve (it is bigbang.hr) |
| Njuskalo, eBay | classifieds and marketplaces: no dependable warranty or R1 invoice, bot-walled. Hand only. |
| Amazon (other than .de and .it) | not covered by Joe's 2026-11-30 permission |
| a1.hr | tariff-only listings, never quotes an outright cash price |
| mi.com | the app's own Xiaomi spec fetcher spoofed a UA there (a narrow carve-out in that repo, Akamai 403s every path). Not carried over: this skill never spoofs. |
| GSMArena, DXOMARK, notebookcheck | bot-walled or licence-restricted: no camera or spec scores scraped from them |

## Shops seen only on campaign pages, no 4 TB drive visible

ekupi, elipso, mikronis, instar (campaign pages read, some truncated). bigbang, gigatron, enter, tehnomedia, emmezeta were not readable.
Not read at all (UNVERIFIED): Bazzar, Telebit, Protis.

## What the app had that this skill dropped

- The Scrapy project, the control panel web page, the CSV exporters and the Wikipedia/manufacturer phone-camera enrichment: the
  skill compares prices, it does not rank cameras.
- The instar POST pager and the refurbed sitemap walk: documented above, not bundled.
- Per-run HTTP cache: the history store records changes only, pages are re-read when needed.
- Any spoofed User-Agent path.

## Cyber Monday re-check (2026-11-30, 4 TB NAS drives)

- Result: no real cut. Tech24 2x IronWolf 341.00 net landed (5.60 less than 11-27), geniuz 356.67, Senetic 364.35 (safest two-brand pair).
- Gap this exposed: the re-check read only 4 shops and the answer read as complete. Now a hard rule:
  a re-check reads the same roster as the first check and lists every unread shop (`scripts/coverage.py --baseline`).
- Not read on the day: Tehnomedia (no DNS), Supernet, alternate.de, Amazon. Tech24 delivery and card price were not re-read.
- Senetic and Tech24 robots.txt block their search pages: go straight to the product page by part number or slug.

## Black Friday day read (2026-11-27, 4 TB NAS drives)

- Result: no 4 TB NAS drive was cut. Listing scans after hgspot's 00:30 start showed no `sale_price` on any HDD, links IronWolf 249.99 and
  hgspot WD40EFZZ 230.00 unchanged, Senetic IronWolf 211.09 to 210.46 (WD40EFPX 233.60 same), Tech24 IronWolf 213.50 same, geniuzcom same
  (its price-history line shows 188.50 on 2026-10-09 as the low), iPon IronWolf UP 210.30 to 230.31 (its page shows only "Minimalno/Maksimalno
  30 dana" with no dates).
- Senetic product pages show net AND gross (168.37 / 210.46) and a stock-count plus delivery date; no history line. Shipping differs per
  item (IronWolf 10.50, WD 10.83 gross): note which one a pair total used.
- Tech24: the Black Friday category (`/kategorija-proizvoda/black-friday/`) and the `?s=` search render their product grid empty to a
  plain fetch, so a drive's presence cannot be read there. Its page carries the 11 percent bank-transfer / cash price (213.50) and a card
  price (217.86): say which.
- hgspot's `/akcija/black-friday-2026/ponuda/` grid is client-templated (empty `{{...}}` tags): read the normal listing instead.
- alternate.de has a Black November page `/BlackNovember/Festplatte-NAS` (to 2026-11-30 23:59): IronWolf 4 TB 209.90 incl 19 percent DE VAT, no
  was-price, max 2 per household; Croatia delivery is still quote-only, net invoicing is on alternate-b2b.de (not read).
- Dropped on the day: bigbang.hr/black-friday and bazzar.hr 403, gigatron.hr, enter.hr and tehnomedia.hr no DNS from this machine.
- Amazon.de search for the IronWolf 4 TB lists mostly marketplace-style offers (218.49 plus 10.29 delivery, "More buying choices"): excluded;
  a business-login read is needed for an Amazon-sold net price. The browser snapshot is huge: parse the saved .yml with a python script
  instead of browser_find.
- Workflow trap: the shell hook blocks `>` redirects, so run the per-host listing scans from a small python runner
  (subprocess.Popen per host, stdout to a log file opened in python); one process per host keeps the 3 s per-host delay.

## Smart home (SwitchBot Bot, Hub Mini), first run 2026-12-01

- No roster category exists yet for smart home. eu.switch-bot.com answered HTTP 429 (Retry-After 60 s) to the web fetch tool and to
  the honest-UA `.js` product endpoints, so its price was unread. Amazon.de and .it gave 503, Galaxus timed out, Alza.hr redirects to
  alzashop.com/see-you-soon, mall.hr and idealo stay dropped. A sub-agent fan-out of 17 calls produced no shop-page price: read the
  EU store by hand in a browser, or retry later with one request per minute.

## Black Friday facts (2026-11-25 read, for the next campaign)

- Croatian campaigns announced for 2026-11-27 (hgspot opens 00:30) to Cyber Monday 2026-11-30 23:59.
- A campaign page without a drive on it is ANNOUNCED or "no HDD", never a price. Only a price read on the product page is CURRENT.
- Every claim of "lowest price" is checked against the shop's own price-history line (links, geniuzcom) or `scripts/history.py`.
- Drive prices had risen since September 2026 (links IronWolf 179.99 on 2026-09-10 vs 249.99 on 2026-11-25).
