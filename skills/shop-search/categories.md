# Categories: how a listing becomes a comparable row

Croatian shops write the whole spec sheet into the product name, so every field is parsed from the name with zero extra requests.
A field that is not in the name stays `None`: never guessed. Code: `scripts/classify.py` (parsers), `scripts/score.py` (scorers).
A new category is a new parser in `classify.PARSERS` plus a scorer in `score.SCORERS`; `generic` works with no new code.

## Cross-shop match key

`normalize_for_key` collapses a model to one identity ("X6c", "X6-c", "X6 c" collide). "+" becomes the word "plus" first, because
"S26+" is not "S26". Radio tokens (5G, 4G, LTE, DS, dual, SIM) are dropped because one shop appends them and another does not.
Phones key on brand + model + RAM + storage (256 and 512 GB never collide), and `device_key` drops RAM (8/256 and 12/256 of one
handset become one device). Drives key on brand + part number when present (the same drive has the same part number in every shop).

## hdd (internal hard drives)

Parsed: capacity (TB or GB, skipping link speeds like "6Gb/s"), form factor (3.5 or 2.5 inch), rpm, cache MB, part number, product line,
and the field that decides the purchase: **recording = CMR, SMR or UNKNOWN**.

### The CMR/SMR rule (a NAS or backup drive must be CMR)

- **CMR allow-list, by product line** (vendor documents the whole line as CMR): WD Red Plus, WD Red Pro, WD Gold, Ultrastar,
  Seagate IronWolf, IronWolf Pro, Exos, Toshiba N300. Checked 2026-11-25 against westerndigital.com, nascompares' CMR/SMR table
  and truenas.com's known-SMR list.
- **SMR deny-list, by exact part number**: WD Red 2/3/4/6 TB "EFAX" (WD20EFAX, WD30EFAX, WD40EFAX, WD60EFAX) and the desktop
  BarraCuda parts (ST2000DM008, ST2000DM005, ST3000DM007, ST4000DM004, ST5000DM003, ST6000DM003, ST8000DM004, ST1000DM014).
  Also SMR by name: Exos 5E8, Ultrastar HC620 to HC690, and any name that says "SMR".
- **Mixed lines never count as CMR**: WD Blue, Seagate BarraCuda (and Guardian), WD P300 are sold in both technologies under one name.
- **UNKNOWN is the safe default** and is never counted as safe. A name that mentions two lines ("BarraCuda ... Gold") is UNKNOWN.
  The deny-list is deliberately short: absence from it means UNKNOWN, never CMR.
- Plain **WD Red** (no Plus) is excluded in practice: the 2-6 TB models were silently switched to SMR in 2020, so a plain "Red" is
  UNKNOWN unless the part number proves otherwise. WD Purple and Seagate SkyHawk are surveillance drives: excluded from a NAS buy.
- WD40EFZZ is a Red Plus part number (128 MB cache, CMR line). The CMR fact came from the line and a third-party page, not a WD
  datasheet: say so when recommending it.

### Not an internal drive (dropped before scoring)

SSD, NVMe, M.2, SSHD, external or portable or USB drives, enclosures and docks, adapters, drive trays, "My Passport/Book/Elements/Canvio",
bundles and multi-packs ("2x4TB", "x2", "paket", "twin"), and SAS drives (need a SAS controller). Shops file all of these on the
"hard disk" page, so the HDD listing is always filtered.

### Scoring (`score.hdd_quality_score`, 0 to 1)

Recording method 0.60 (CMR 1.0, UNKNOWN 0.25, SMR 0), 3.5 inch 0.20, NAS or enterprise line 0.10, cache up to 256 MB 0.10.
Price is NOT in the score: EUR per TB breaks ties inside a tier. Buy list (`score.hdd_report`):

1. `safe_offers`: new, 3.5 inch (or unstated form factor from 3 TB up), exactly the asked capacity, CMR, cheapest first.
2. `best_pair`: cheapest two offers of **different brands** (one bad batch cannot take both copies of a backup).
   `same_shop=True` finds the cheapest pair at one shop (one parcel, one invoice, one shipping fee).
3. `unknown_offers`: listed for information, never in a pair. `larger_offers`: bigger CMR drives with a better EUR/TB.
4. `drop_stale`: a row last seen more than 3 hours before the shop's newest one was delisted or sold out. Drop it.

Lessons from the 4 TB buy (2026-11-25): the app's own best pair was hgspot WD Red Plus + futura IronWolf, but hand-reading Senetic,
Tech24, iPon and geniuzcom.at found cheaper totals. The app covers 8 shops, so a final answer always adds the web-only shops from
`shops.md`. Same-brand pairs are cheaper but give up the two-brand rule: say so on the card.

## dock (drive docks and enclosures)

Generic parser (brand = first token). `score.dock_candidates` wants the dock word (dock, docking, stanica) AND 3.5 inch AND USB AND
SATA/HDD, and rejects laptop docking stations (HDMI, LAN, RJ45, DisplayPort, "laptop"). `enclosure_candidates` are fixed single-drive
cases ("kuciste", not hot-swap) and exclude multi-bay and RAID. Report docks and enclosures as separate things. Docks seen
(2026-11-25, gross): ICY BOX IB-1124L-C3 33.05 (1 bay, USB A and C), Ugreen 50857 48.86, ICY BOX IB-1232CL-U3 55.00 (2 bay, cloning),
enclosure ICY BOX IB-377U3 35.00. Stock and shipping were not re-read.

## monitor

Parsed: size in inches, resolution (label or WxH), refresh Hz, panel type (QD-OLED, OLED, IPS, VA, TN), brand, model.
- Resolution labels, most specific first wherever they sit: UWQHD, DQHD, WQXGA, WQHD, UHD, 4K, QHD, FHD, 2K. A Samsung Odyssey
  G65B is "2K DQHD" (5120x1440) and "2K" comes first in the text: first-match would be wrong.
- Brand by known-vendor list, not position (links puts it after the size, elipso first). Model is cut at the first comma, semicolon or slash.
- Accessories on the "Monitori" pages (mounts, stands, VESA adapters, a screen cleaner, once a paper shredder) are dropped by a
  word-anchored regex. "s nosacem" (mount included) on a real Dell must not trip it, and real monitors that mention VESA stay
  (Apple Studio Display, Pro Display XDR exempt). A known bare brand+SKU stand is listed by name.
- Score `monitor_quality_score`: resolution 0.35, refresh 0.30, panel 0.20, size 0.15, each capped at a generous reference
  (4K, 240 Hz, OLED, 32 inch) so a 500 Hz esports panel cannot dominate. Rank = score then price.
- refurbed.hr monitors come from BuyAction ld+json (see shops.md).

## phone

Parsed: brand, model, screen inches, RAM, storage, OS (Android N or iOS), colour. No scorer on purpose: buyers decide on camera, size
and brand, so rank by price and show the specs.
- Leading condition prefix is stripped before parsing ("RABLJENI -", "IZLOZBENI", "Open box", "Demo bez garancije"): condition is
  `used` or `display`, never mixed into a "cheapest new" list. Markers are word-anchored: a bare "demo" substring marks a Demonic X.
- The category noun differs per shop and is cut only at the START ("Mobitel" at links, "Mobilni telefon" at hgspot, "Pametni telefon"
  at bigbang): an unanchored cut ate the brand of "DENVER MOBITEL BAS-18500".
- Screen: `6.8"`, `6,61"`, bare `8"`, and hgspot's doubled apostrophe `6.55''` (a shop-wide quirk).
- RAM/storage pairs: bigbang "12/512GB", mikronis "12+512GB" (no spaces, so "S24+ 256GB" never matches). A lone GB figure is storage,
  RAM stays None (iPhones never state it).
- Camera or chipset quality needs a data source; the app used Wikipedia infoboxes and the makers' own pages as a hardware proxy.
  GSMArena, DXOMARK and notebookcheck are off limits (bot wall, licensing). Not bundled: read camera facts from the maker's page by hand.

## Condition and price traps (all categories)

- Whole-euro prices ("99 EUR", "1.309 EUR") count only when a currency token follows: a bare "256GB" is never a price. Decimal "1.319"
  without a currency is a thousands figure, not 1.319.
- A struck-through price is a real was-price only when the shop marks it so. EU Omnibus "lowest price in the last 30 days" lines can be
  lower than the current price: never read them as the was-price (instar, mikronis). elipso's struck-through figure IS that Omnibus
  price and is the only was-price it shows.
- Futura's cash or bank-transfer price is 10 percent under the list price: label which one a total uses.
- A listing with no parseable price is dropped, never stored as 0 (it would sort first as "free").
- A sale is CURRENT only when its price was read on the product page; a campaign banner is ANNOUNCED.
