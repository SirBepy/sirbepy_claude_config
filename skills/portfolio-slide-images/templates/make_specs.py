"""Starting point for a project's deck specs. Copy next to the project's work files, replace the
invented "Acme Eats" content with real facts and shots, run it, then build each JSON.

usage: python make_specs.py <shots-dir> <out-dir>
<shots-dir> holds icon.png, desktop.png (16:9), phone-1.png, phone-2.png, phone-3.png (bare captures).
Writes <out-dir>/acme.json; slides are rendered into <out-dir>/acme/.
"""

import json
import sys
from pathlib import Path

from PIL import Image

SHOTS = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2]).resolve()


def s(name):
    return (SHOTS / name).as_posix()


def P(name):
    """A phone capture without a status bar: pad it with its own header colour."""
    r, g, b = Image.open(SHOTS / name).convert("RGB").getpixel((4, 4))
    return {"src": s(name), "status": f"#{r:02x}{g:02x}{b:02x}"}


def G(name, *items):
    return {"name": name, "items": [{"tool": t, "use": u} for t, u in items]}


# One colour scheme per project, taken from the product's own theme or icon.
THEME = dict(
    bg="#0e1730", ink="#eef2ff", muted="#a7b2d6", accent="#6ea0ff",
    glow="rgba(110,160,255,.26)", glow2="rgba(110,160,255,.12)", scrim="#0e1730",
    line="rgba(255,255,255,.14)", chip="rgba(255,255,255,.05)",
    frame="#17203d", frameEdge="rgba(255,255,255,.14)", bar="#202a4a", dots="#4a557c",
    font="'Segoe UI Variable Text','Segoe UI',sans-serif",
    display="'Segoe UI Variable Display','Segoe UI',sans-serif",
)

SLIDES = [
    # Title: what kind of product it is; platforms and selling points go into the tagline.
    {"type": "title", "slug": "title", "icon": s("icon.png"), "kicker": "Food delivery", "title": "Acme Eats",
     "tagline": "Order from local kitchens, on the web, iOS and Android.",
     "desktop": {"src": s("desktop.png"), "crop": [0, 0, 1]}, "phone": P("phone-1.png")},
    {"type": "desktop", "slug": "menu", "kicker": "Menu", "caption": "Every dish on one screen",
     "desktop": {"src": s("desktop.png"), "crop": [0, 0, 1]}},
    {"type": "combo", "slug": "basket", "kicker": "Basket", "caption": "Start on the laptop, finish on the phone",
     "desktop": {"src": s("desktop.png"), "crop": [0, 0, 1]}, "phone": P("phone-2.png")},
    {"type": "phones", "slug": "app", "kicker": "On mobile", "caption": "Order in three taps",
     "phones": [P("phone-1.png"), P("phone-2.png"), P("phone-3.png")]},
    # Stack: grouped by part of the product, every tool with a plain "used for" line.
    {"type": "stack", "slug": "stack", "kicker": "Stack", "caption": "What each part does", "groups": [
        G("Web", ("React", "Every screen of the website"), ("TypeScript", "Catches mistakes before they ship")),
        G("Mobile", ("Flutter", "One codebase for iOS and Android")),
        G("Backend", ("Node.js", "Takes orders and payments"), ("PostgreSQL", "Stores menus and orders")),
    ]},
    {"type": "stats", "slug": "my-part", "kicker": "My part", "caption": "What I built",
     "tiles": [{"big": "3", "label": "platforms: web, iOS, Android"}],
     "bullets": ["Ordering flow", "Payment screen"]},
]

OUT.mkdir(parents=True, exist_ok=True)
spec = {"name": "Acme Eats", "out": (OUT / "acme").as_posix(), "theme": THEME, "slides": SLIDES}
(OUT / "acme.json").write_text(json.dumps(spec, indent=1), encoding="utf-8")
print(OUT / "acme.json")
