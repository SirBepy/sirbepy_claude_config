"""One page holding every deck's slides, click a slide to enlarge.

usage: python all-slides.py <slides-root> <out.html> --decks slug=Name,slug2=Name2
Each deck is the folder <slides-root>/<slug> holding the builder's PNGs.
"""

import argparse
import base64
import io
from pathlib import Path

from PIL import Image


def data_uri(path):
    im = Image.open(path).convert("RGB")
    im.thumbnail((1400, 1400))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=80, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


ap = argparse.ArgumentParser()
ap.add_argument("root")
ap.add_argument("out")
ap.add_argument("--decks", required=True)
args = ap.parse_args()

nav, body = [], []
for entry in args.decks.split(","):
    slug, _, name = entry.partition("=")
    name = name or slug
    files = sorted((Path(args.root) / slug).glob("*.png"))
    if not files:
        raise SystemExit(f"no slides in {Path(args.root) / slug}")
    nav.append(f'<a data-to="{slug}">{name}</a>')
    body.append(f'<section id="{slug}"><h2>{name} <small>{len(files)} slides</small></h2>')
    for f in files:
        body.append(f'<figure><img src="{data_uri(f)}" alt="{f.stem}"><figcaption>{f.stem}</figcaption></figure>')
    body.append("</section>")

page = f"""<!doctype html><meta charset="utf-8"><meta name="preview-template" content="bare">
<style>
body{{margin:0;background:#0d0f14;color:#e8eaf0;font:14px system-ui,sans-serif}}
nav{{position:sticky;top:0;z-index:2;display:flex;flex-wrap:wrap;gap:12px;padding:10px 16px;background:#0d0f14ee;border-bottom:1px solid #262a35}}
nav a{{cursor:pointer;color:#9db4ff}}
section{{padding:0 16px}}small{{color:#8a90a0;font-weight:400}}
figure{{margin:0 0 18px}}img{{width:100%;display:block;border-radius:8px;cursor:zoom-in}}
figcaption{{color:#8a90a0;padding:4px 0}}
#lb{{position:fixed;inset:0;z-index:3;background:#000e;display:none;overflow:auto;cursor:zoom-out}}
#lb.on,#lb.big{{display:flex}}#lb img{{width:auto;max-width:100%;max-height:100%;margin:auto;cursor:zoom-out}}
#lb.big img{{max-width:none;max-height:none;width:1400px}}
</style>
<nav>{"".join(nav)}</nav>{"".join(body)}
<div id="lb"><img alt=""></div>
<script>
const lb=document.getElementById('lb'),big=lb.firstElementChild,imgs=[...document.querySelectorAll('figure img')];let i=0;
function show(n){{i=(n+imgs.length)%imgs.length;big.src=imgs[i].src;lb.className='on'}}
imgs.forEach((m,n)=>m.onclick=()=>show(n));
lb.onclick=()=>{{lb.className=lb.className==='on'?'big':''}};
addEventListener('keydown',e=>{{if(!lb.className)return;if(e.key==='ArrowRight')show(i+1);if(e.key==='ArrowLeft')show(i-1);if(e.key==='Escape')lb.className=''}});
document.querySelectorAll('nav a').forEach(a=>a.onclick=()=>document.getElementById(a.dataset.to).scrollIntoView({{behavior:'smooth'}}));
</script>"""

out = Path(args.out)
out.write_text(page, encoding="utf-8")
print(out, len(page) // 1024, "KB")
