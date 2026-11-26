"""Spec classifiers for listing names: hdd (with the CMR/SMR rule), monitor, phone, generic.

Croatian shops write the whole spec sheet into the listing name, so parsing the name costs
zero extra requests. Every field absent from the name stays None: never guessed.

    from classify import parse_specs, match_key, is_excluded
    specs = parse_specs('Tvrdi disk 4TB SEAGATE IronWolf NAS ST4000VN006, 3.5"', "hdd")
    is_excluded("hdd", name)   # True for SSDs, externals, enclosures, bundles, SAS drives

Categories: "hdd", "monitor", "phone", "dock", "generic" (dock and generic = brand first token).
See ../categories.md for the reasoning behind every rule here.
"""

from __future__ import annotations

import re

# ---------------------------------------------------------------- shared helpers

_KEY_NOISE_TOKENS = {"5g", "4g", "lte", "ds", "dual", "sim"}


def _clean(text: str) -> str | None:
    text = " ".join(text.replace(",", " ").split())
    return text or None


def normalize_for_key(text: str) -> str:
    """Collapse a model name to a cross-shop identity ("X6c", "X6-c", "X6 c" all collide).

    "+" is a model designator ("S26+" is not "S26"), so it becomes the word "plus" first.
    Radio tokens (5G, LTE, DS) are dropped because one shop appends them and another does not.
    """
    words = re.sub(r"[^a-z0-9]+", " ", text.lower().replace("+", " plus ")).split()
    return "".join(w for w in words if w not in _KEY_NOISE_TOKENS)


# ---------------------------------------------------------------- hdd

_CAPACITY = re.compile(r"(?<![\d.])(\d{1,5}(?:[.,]\d{1,2})?)\s*(TB|GB)\b", re.IGNORECASE)
_FORM_FACTOR = re.compile(r'\b(3[.,]5|2[.,]5)\s*-?\s*(?:"|″|”|in\w*|col\b|\')', re.IGNORECASE)
_RPM = re.compile(r"(\d{4,5})\s*(?:okr|rpm|o/min|rot)", re.IGNORECASE)
_CACHE = re.compile(r"(\d{2,4})\s*MB\b", re.IGNORECASE)
# Seagate ST4000VN006, WD40EFPX, Toshiba MG10ACA20TE / HDWG440, HGST/WD Ultrastar HUH721212ALE604.
_MODEL_CODE = re.compile(
    r"\b(ST\d{3,5}[A-Z]{2}\d{3,4}|WD\d{2,3}[A-Z]{3,5}|HDW[A-Z]\d{2,3}[A-Z0-9]*|"
    r"MG\d{2}[A-Z]{3}\d+[A-Z]*|MN\d{2}[A-Z]{3}\d+[A-Z]*|HU[SH]\d{6,7}[A-Z0-9]+)\b"
)
_HDD_BRANDS = (
    ("WESTERN DIGITAL", r"WESTERN\s+DIGITAL"), ("WESTERN DIGITAL", r"WD"), ("SEAGATE", r"SEAGATE"),
    ("TOSHIBA", r"TOSHIBA"), ("HGST", r"HGST"), ("SAMSUNG", r"SAMSUNG"), ("INTENSO", r"INTENSO"),
    ("VERBATIM", r"VERBATIM"),
)
_HDD_BRAND_RE = [(c, re.compile(rf"\b{p}\b", re.IGNORECASE)) for c, p in _HDD_BRANDS]
# Longest first so "IronWolf Pro" is not read as plain "IronWolf".
_PRODUCT_LINES = (
    "IronWolf Pro", "IronWolf", "Red Plus", "Red Pro", "Red", "Purple Pro", "Purple", "Blue", "Black",
    "Gold", "BarraCuda Pro", "BarraCuda Guardian", "BarraCuda", "SkyHawk AI", "SkyHawk", "FireCuda",
    "Exos", "Ultrastar", "N300", "P300", "X300", "S300", "MG",
)
_LINE_RE = [(ln, re.compile(r"\b" + re.escape(ln).replace(r"\ ", r"\s+") + r"\b", re.IGNORECASE))
            for ln in _PRODUCT_LINES]

# Lines the vendor documents as CMR across the whole line (WD's 2020 CMR/SMR clarification: Red Plus,
# Red Pro, Gold, Ultrastar; Seagate IronWolf, IronWolf Pro, Exos; Toshiba N300). Checked 2026-11-25
# against westerndigital.com, nascompares' CMR/SMR table and truenas.com's known-SMR list.
# A line NOT in this set is never assumed CMR.
CMR_LINES = frozenset({"ironwolf", "ironwolf pro", "red plus", "red pro", "gold", "ultrastar", "exos", "n300"})
# Exact part numbers documented as SMR (WD Red 2-6 TB "EFAX", Seagate desktop BarraCuda).
# Deliberately short: absence here means UNKNOWN, not CMR.
SMR_CODES = frozenset({
    "WD20EFAX", "WD30EFAX", "WD40EFAX", "WD60EFAX", "ST2000DM008", "ST2000DM005", "ST3000DM007",
    "ST4000DM004", "ST5000DM003", "ST6000DM003", "ST8000DM004", "ST1000DM014",
})
# Lines sold in both technologies under one name: warn, never treat as CMR.
MIXED_LINES = frozenset({"blue", "barracuda", "barracuda guardian", "p300"})
# Members of otherwise-CMR lines that are SMR (Seagate Exos 5E8, Ultrastar DC HC620/HC650), or a name that says SMR.
_SMR_NAME = re.compile(r"\b(5E8|HC6[2-9]0|SMR)\b", re.IGNORECASE)

_NOT_INTERNAL_HDD = re.compile(
    r"\b(ssd|nvme|m\.2|sshd|vanjski\w*|eksterni\w*|external|portable|prijenosni\w*|usb|"
    r"kuciste|kućište|dock\w*|enclosure|adapter\w*|ladica|expansion|elements|my\s+passport|my\s+book|"
    r"canvio|one\s+touch|"
    # One price for several disks is never a per-drive offer.
    r"bundle|\d+\s*x\s*\d+\s*(?:tb|gb)|[2-9]\s*x\s+[a-z]+|x[2-9]|[2-9]\s*-?\s*pack|paket|twin|dual\s+pack|"
    # SAS drives need a SAS controller: no SATA dock or home NAS can use them.
    r"sas)\b",
    re.IGNORECASE,
)


def is_not_internal_hdd(name: str | None) -> bool:
    """SSD, external, enclosure, adapter, bundle or SAS: shops file these on the hard-disk page."""
    return bool(name and _NOT_INTERNAL_HDD.search(name))


def _find_lines(name: str) -> list[str]:
    hits = [(ln, m.span()) for ln, rx in _LINE_RE if (m := rx.search(name))]
    # drop a line whose text sits inside a longer matched line ("Red" inside "Red Plus")
    return [ln for ln, (s, e) in hits
            if not any(o != ln and os <= s and e <= oe for o, (os, oe) in hits)]


def classify_recording(line: str | None, code: str | None, name: str = "", ambiguous: bool = False) -> str:
    """"CMR", "SMR" or "UNKNOWN". UNKNOWN is the safe default and is never counted as safe,
    including when the name mentions two product lines ("BarraCuda ... Gold")."""
    if code and code in SMR_CODES:
        return "SMR"
    if name and _SMR_NAME.search(name):
        return "SMR"
    if ambiguous:
        return "UNKNOWN"
    return "CMR" if (line or "").lower() in CMR_LINES else "UNKNOWN"


def _pick_capacity(text: str):
    """First TB figure, else first GB figure, skipping link speeds ("6Gb/s") written before the capacity."""
    gb_hit = None
    for m in _CAPACITY.finditer(text):
        if m.group(2).upper() == "TB":
            return m
        if text[m.end():m.end() + 2].lower() == "/s":
            continue
        gb_hit = gb_hit or m
    return gb_hit


def _parse_hdd(name: str | None) -> dict:
    empty = {"brand": None, "model": None, "capacity_gb": None, "capacity_tb": None, "form_factor": None,
             "rpm": None, "cache_mb": None, "product_line": None, "model_code": None,
             "recording": "UNKNOWN", "mixed_line": False}
    if not name:
        return empty
    working = " ".join(name.split())
    brand = next((c for c, rx in _HDD_BRAND_RE if rx.search(working)), None)
    capacity_gb = capacity_tb = None
    cap = _pick_capacity(working)
    if cap:
        value = float(cap.group(1).replace(",", "."))
        capacity_gb = round(value * 1000) if cap.group(2).upper() == "TB" else round(value)
        capacity_tb = round(capacity_gb / 1000, 3)
    form = _FORM_FACTOR.search(working)
    rpm, cache = _RPM.search(working), _CACHE.search(working)
    code_match = _MODEL_CODE.search(working.upper())
    code = code_match.group(1) if code_match else None
    lines = _find_lines(working)
    line = lines[0] if lines else None
    return {
        "brand": brand,
        "model": re.sub(r"^(tvrdi\s+disk|hard\s+disk|hdd)\s+", "", working, flags=re.IGNORECASE),
        "capacity_gb": capacity_gb, "capacity_tb": capacity_tb,
        "form_factor": form.group(1).replace(",", ".") if form else None,
        "rpm": int(rpm.group(1)) if rpm else None, "cache_mb": int(cache.group(1)) if cache else None,
        "product_line": line, "model_code": code,
        "recording": classify_recording(line, code, working, ambiguous=len(lines) > 1),
        "mixed_line": (line or "").lower() in MIXED_LINES,
    }


def _hdd_key(specs: dict) -> str | None:
    """Brand + part number when present (same drive = same part number in every shop), else brand + line + capacity."""
    brand = specs.get("brand")
    if not brand:
        return None
    if specs.get("model_code"):
        return "|".join((normalize_for_key(brand), specs["model_code"].lower()))
    if specs.get("product_line") and specs.get("capacity_gb"):
        return "|".join((normalize_for_key(brand), normalize_for_key(specs["product_line"]), str(specs["capacity_gb"])))
    return None


# ---------------------------------------------------------------- monitor

_MON_SIZE = re.compile(r'(\d{1,2}(?:[.,]\d{1,2})?)\s*"')
_MON_RES_PX = re.compile(r"(\d{3,4})\s*[x×X]\s*(\d{3,4})")
_MON_REFRESH = re.compile(r"(\d{2,3})\s*Hz", re.IGNORECASE)
_MON_PANEL = re.compile(r"\b(QD-OLED|OLED|IPS|VA|TN)\b", re.IGNORECASE)
# Most specific label first, wherever it sits: a Samsung Odyssey G65B is "2K DQHD" (5120x1440) and "2K" comes first.
_RES_LABEL_PRIORITY = ("UWQHD", "DQHD", "WQXGA", "WQHD", "UHD", "4K", "QHD", "FHD", "2K")
_RES_LABEL_TO_PX = {"FHD": (1920, 1080), "QHD": (2560, 1440), "WQHD": (2560, 1440), "2K": (2560, 1440),
                    "UWQHD": (3440, 1440), "DQHD": (5120, 1440), "WQXGA": (2560, 1600),
                    "UHD": (3840, 2160), "4K": (3840, 2160)}
# Brand by known-vendor list, not position: links puts it after the size, elipso first.
_MON_BRANDS = ("SAMSUNG", "ACER", "MSI", "BENQ", "GIGABYTE", "DELL", "XIAOMI", "LG", "AOC", "LENOVO", "ASUS",
               "PHILIPS", "VIEWSONIC", "HP", "IIYAMA", "EIZO", "HANNSPREE", "NEC", "TESLA", "ASROCK", "ARZOPA",
               "ALIENWARE", "APPLE", "RICOH", "BLACKVIEW", "LC[ -]?POWER")
_MON_BRAND = re.compile(r"\b(" + "|".join(_MON_BRANDS) + r")\b", re.IGNORECASE)
_MON_MODEL_CUT = re.compile(r"[,;/]")  # comma (links, mikronis), semicolon (elipso), slash (futura)
# Mounts, stands, VESA adapters, a screen cleaner and once a paper shredder sit on the "Monitori" pages.
# Word-anchored so "s nosačem" (an included mount) on a real Dell/Asus monitor does not trip it.
_MON_ACCESSORY = re.compile(
    r"\b(nosa[cč]|stalak|ru[cč]?ka za|vesa mount|mounting kit|desk mount|monitor stand|magic cleaner|uni[sš]tava[cč])\b",
    re.IGNORECASE)
_MON_ACCESSORY_EXEMPT = ("apple studio display", "apple pro display xdr")  # real monitors that mention VESA
_MON_ACCESSORY_KNOWN = frozenset({"+class fdm612"})  # bare brand+SKU stand, verified by hand 2026-07-29


def is_monitor_accessory(name: str | None) -> bool:
    if not name:
        return False
    low = name.lower().strip()
    if low in _MON_ACCESSORY_KNOWN:
        return True
    if any(x in low for x in _MON_ACCESSORY_EXEMPT):
        return False
    return bool(_MON_ACCESSORY.search(name))


def _find_resolution(name: str):
    px = _MON_RES_PX.search(name)
    if px:
        w, h = int(px.group(1)), int(px.group(2))
        return f"{w}x{h}", round(w * h / 1_000_000, 2)
    for label in _RES_LABEL_PRIORITY:
        if re.search(rf"\b{label}\b", name, re.IGNORECASE):
            w, h = _RES_LABEL_TO_PX[label]
            return label, round(w * h / 1_000_000, 2)
    return None, None


def _parse_monitor(name: str | None) -> dict:
    empty = {"brand": None, "model": None, "size_inches": None, "resolution": None, "resolution_mp": None,
             "refresh_hz": None, "panel_type": None}
    if not name:
        return empty
    working = " ".join(name.split())
    bm = _MON_BRAND.search(working)
    size = _MON_SIZE.search(working)
    resolution, mp = _find_resolution(working)
    refresh, panel = _MON_REFRESH.search(working), _MON_PANEL.search(working)
    model = None
    if bm:
        rest = working[bm.end():].lstrip(" ,:-")
        cut = _MON_MODEL_CUT.search(rest)
        model = _clean(rest[:cut.start()] if cut else rest)
    return {"brand": bm.group(1).upper() if bm else None, "model": model,
            "size_inches": float(size.group(1).replace(",", ".")) if size else None,
            "resolution": resolution, "resolution_mp": mp,
            "refresh_hz": int(refresh.group(1)) if refresh else None,
            "panel_type": panel.group(1).upper() if panel else None}


def _monitor_key(specs: dict) -> str | None:
    if not specs.get("brand") or not specs.get("model"):
        return None
    return "|".join((normalize_for_key(specs["brand"]), normalize_for_key(specs["model"]), str(specs.get("size_inches"))))


# ---------------------------------------------------------------- phone

_COND_PREFIX = re.compile(r"^(?:rabljeni?|izlo[zž]beni?|open[\s-]?box|demo(?:\s+bez\s+garancije)?)\s*[-–:]?\s*", re.I)
# Category noun differs per shop: links "Mobitel", hgspot "Mobilni telefon", bigbang "Pametni telefon".
# Anchored to the START: an unanchored cut ate the brand of "DENVER MOBITEL BAS-18500".
_LEADING_NOISE = re.compile(
    r"^(?:gsm\s+)?(?:mobilni\s+telefon|pametni\s+telefon|mobilni\s+uređaj|mobitel|smartphone)\b\s*", re.I)
# '6.8"', '6,61"', bare '8"', and hgspot's doubled apostrophe '6.55'' (a shop-wide quirk).
_SCREEN = re.compile(r'(\d{1,2}(?:[.,]\d{1,2})?)\s*(?:"|\'\')')
_GB_OR_TB = re.compile(r"(\d+)\s*(GB|TB)", re.I)
_GB_PAIR = re.compile(r"(\d+)\s*(?:GB)?\s*/\s*(\d+)\s*(GB|TB)", re.I)  # bigbang "12/512GB"
_GB_PAIR_PLUS = re.compile(r"(\d+)\+(\d+)\s*(GB|TB)", re.I)  # mikronis "12+512GB"; no spaces so "S24+ 256GB" never matches
_MAX_RAM_GB, _MIN_STORAGE_GB, _TB_TO_GB = 24, 32, 1000
_OS = re.compile(r"(Android\s*\d+(?:[.,]\d+)?|iOS)", re.I)


def _to_gb(m) -> int:
    return int(m.group(1)) * (_TB_TO_GB if m.group(2).upper() == "TB" else 1)


def _parse_phone(name: str | None) -> dict:
    empty = {"brand": None, "model": None, "screen_inches": None, "ram_gb": None, "storage_gb": None,
             "os": None, "colour": None}
    if not name:
        return empty
    rest = _LEADING_NOISE.sub("", _COND_PREFIX.sub("", " ".join(name.split()), count=1), count=1)
    parts = rest.split(maxsplit=1)
    brand = parts[0] if parts else None
    remainder = parts[1] if len(parts) > 1 else ""
    if not remainder:
        return {**empty, "brand": brand}

    gb = list(_GB_OR_TB.finditer(remainder))
    screen = _SCREEN.search(remainder)
    pair = _GB_PAIR.search(remainder)
    if pair is None:
        plus = _GB_PAIR_PLUS.search(remainder)
        if plus is not None:
            st = int(plus.group(2)) * (_TB_TO_GB if plus.group(3).upper() == "TB" else 1)
            if int(plus.group(1)) <= _MAX_RAM_GB and st >= _MIN_STORAGE_GB:
                pair = plus
    starts = [m.start() for m in (pair, *gb[:1]) if m]
    if screen:
        screen_inches, model_end = float(screen.group(1).replace(",", ".")), screen.start()
    else:
        screen_inches, model_end = None, (min(starts) if starts else len(remainder))
    model = _clean(remainder[:model_end])

    # RAM is the smaller figure and comes first. A lone figure is storage (Apple never lists RAM):
    # getting that wrong once merged a 128 GB iPhone (669 EUR) with a 512 GB one (1169 EUR).
    if pair:
        ram = int(pair.group(1))
        storage = int(pair.group(2)) * (_TB_TO_GB if pair.group(3).upper() == "TB" else 1)
    elif len(gb) >= 2:
        ram, storage = _to_gb(gb[0]), _to_gb(gb[1])
    elif len(gb) == 1:
        only = _to_gb(gb[0])
        ram = only if only <= _MAX_RAM_GB else None
        storage = only if only >= _MIN_STORAGE_GB else None
    else:
        ram = storage = None

    os_m = _OS.search(remainder)
    os_value = None
    if os_m:
        t = os_m.group(1)
        if t.lower().startswith("ios"):
            os_value = "iOS"
        else:
            v = re.search(r"\d+(?:[.,]\d+)?", t)
            os_value = f"Android {v.group(0).replace(',', '.')}".strip() if v else "Android"
    # Colour sits after the OS (or the storage) and before a "+ maskica" style bundle add-on.
    tail_start = os_m.end() if os_m else gb[1].end() if len(gb) >= 2 else gb[0].end() if gb else model_end
    colour = re.split(r"[,+]", remainder[tail_start:].lstrip(" ,"), maxsplit=1)[0].strip() or None
    return {"brand": brand, "model": model, "screen_inches": screen_inches, "ram_gb": ram,
            "storage_gb": storage, "os": os_value, "colour": colour}


def _phone_key(specs: dict) -> str | None:
    """brand + model + RAM + storage: a 256 GB and a 512 GB row never collide."""
    if not specs.get("brand") or not specs.get("model"):
        return None
    return "|".join((normalize_for_key(specs["brand"]), normalize_for_key(specs["model"]),
                     str(specs.get("ram_gb")), str(specs.get("storage_gb"))))


def _phone_device_key(specs: dict) -> str | None:
    """Coarser: drops RAM (8/256 and 12/256 of one handset become one device). None without storage."""
    if not specs.get("brand") or not specs.get("model") or not specs.get("storage_gb"):
        return None
    return "|".join((normalize_for_key(specs["brand"]), normalize_for_key(specs["model"]), str(specs["storage_gb"])))


# ---------------------------------------------------------------- generic + dispatch

def _parse_generic(name: str | None) -> dict:
    if not name:
        return {"brand": None, "model": None}
    parts = " ".join(name.split()).split(maxsplit=1)
    return {"brand": parts[0], "model": parts[1].strip() if len(parts) > 1 else None}


def _generic_key(specs: dict) -> str | None:
    return f"{specs['brand']}|{specs['model']}" if specs.get("brand") and specs.get("model") else None


# category -> (parse(name), key(specs), device_key(specs))
PARSERS = {
    "phone": (_parse_phone, _phone_key, _phone_device_key),
    "monitor": (_parse_monitor, _monitor_key, _monitor_key),
    "hdd": (_parse_hdd, _hdd_key, _hdd_key),
    "dock": (_parse_generic, _generic_key, _generic_key),
    "generic": (_parse_generic, _generic_key, _generic_key),
}


def _parser(category: str):
    try:
        return PARSERS[category]
    except KeyError:
        # Loud on purpose: a laptop parsed as a phone is confident nonsense.
        raise KeyError(f"unknown category {category!r}; known: {sorted(PARSERS)}") from None


def parse_specs(name: str | None, category: str) -> dict:
    return _parser(category)[0](name)


def match_key(specs: dict, category: str) -> str | None:
    return _parser(category)[1](specs)


def device_key(specs: dict, category: str) -> str | None:
    return _parser(category)[2](specs)


def is_excluded(category: str, name: str | None) -> bool:
    """True for listings that must never reach a comparison: monitor accessories, non-internal drives."""
    if category == "monitor":
        return is_monitor_accessory(name)
    if category == "hdd":
        return is_not_internal_hdd(name)
    return False
