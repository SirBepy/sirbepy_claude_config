"""Build one single-column preview page per deck, every slide full width, plus a small index page.

Usage: python deck-preview.py <slides-root> <out-dir> [--decks a,b,c] [--budget-kb 1450]
Writes <out-dir>/portfolio-slides-<deck>.html for each deck folder (NN-*.png inside) and <out-dir>/portfolio-slides.html (the index).
Slides are inlined as WebP at the best quality that keeps the page under the preview endpoint's ~2 MB cap
(raw bytes under --budget-kb, base64 adds a third). Push each page with preview/push_html.py using slug
portfolio-slides-<deck> and the index with slug portfolio-slides. The PNGs on disk stay the deliverable.
"""
import argparse
import base64
import io
import os
from PIL import Image

ap = argparse.ArgumentParser()
ap.add_argument('root')
ap.add_argument('out')
ap.add_argument('--decks', default='')
ap.add_argument('--budget-kb', type=int, default=1450)
a = ap.parse_args()
os.makedirs(a.out, exist_ok=True)
decks = [d for d in (a.decks.split(',') if a.decks else sorted(os.listdir(a.root))) if d and not d.startswith('_') and os.path.isdir(os.path.join(a.root, d))]

CSS = ('<meta name="preview-template" content="bare"><style>body{margin:0;background:#101114;color:#e9e9ee;font:16px system-ui,sans-serif}'
       'main{max-width:1600px;margin:0 auto;padding:16px}h1{font-size:20px;margin:6px 0 14px}'
       'figure{margin:0 0 22px}figure img{width:100%;display:block;border-radius:10px;box-shadow:0 8px 30px rgba(0,0,0,.5)}'
       'figcaption{color:#9a9aa6;font-size:13px;padding:6px 2px}a{color:#8fb0ff}li{margin:8px 0;font-size:18px}</style>')


def encode(files, q):
    out = []
    for f in files:
        buf = io.BytesIO()
        Image.open(f).convert('RGB').save(buf, 'WEBP', quality=q, method=6)
        out.append(buf.getvalue())
    return out


for d in decks:
    folder = os.path.join(a.root, d)
    files = [os.path.join(folder, f) for f in sorted(os.listdir(folder)) if f.lower().endswith('.png')]
    q = 92
    blobs = encode(files, q)
    while sum(map(len, blobs)) > a.budget_kb * 1024 and q > 40:
        q -= 6
        blobs = encode(files, q)
    figs = ''.join(f'<figure><img src="data:image/webp;base64,{base64.b64encode(b).decode()}"><figcaption>{os.path.basename(f)}</figcaption></figure>'
                   for f, b in zip(files, blobs))
    html = f'<!doctype html><meta charset="utf-8">{CSS}<main><h1>{d} ({len(files)} slides, full width)</h1>{figs}</main>'
    p = os.path.join(a.out, f'portfolio-slides-{d}.html')
    with open(p, 'w', encoding='utf-8') as fh:
        fh.write(html)
    print(p, len(html) // 1024, 'KB, webp q', q)

items = ''.join(f'<li>portfolio-slides-{d}</li>' for d in decks)
idx = f'<!doctype html><meta charset="utf-8">{CSS}<main><h1>Portfolio slide decks</h1><p>One preview per deck, open it from the preview picker:</p><ul>{items}</ul></main>'
with open(os.path.join(a.out, 'portfolio-slides.html'), 'w', encoding='utf-8') as fh:
    fh.write(idx)
