"""Build one HTML contact sheet per deck folder for show_preview (images inlined as base64 JPEG thumbnails).

Usage: python contact-sheet.py <slides-root> <out.html>
<slides-root> holds one folder per project, each with NN-*.png slides.
"""
import base64
import io
import os
import sys
from PIL import Image

root, out = sys.argv[1], sys.argv[2]
parts = ['<style>body{font-family:Segoe UI,sans-serif;background:#111;color:#eee;margin:0;padding:12px}',
         'h2{margin:22px 0 8px}.g{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}',
         '.g div{background:#1b1b1b;border-radius:8px;overflow:hidden}.g img{width:100%;display:block}',
         '.g small{display:block;padding:4px 8px;color:#aaa}</style>']
for proj in sorted(os.listdir(root)):
    d = os.path.join(root, proj)
    if not os.path.isdir(d) or proj.startswith('_'):
        continue
    files = [f for f in sorted(os.listdir(d)) if f.lower().endswith('.png')]
    parts.append(f'<h2>{proj} ({len(files)} slides)</h2><div class="g">')
    for f in files:
        im = Image.open(os.path.join(d, f)).convert('RGB')
        im.thumbnail((640, 400))
        buf = io.BytesIO()
        im.save(buf, 'JPEG', quality=78)
        kb = os.path.getsize(os.path.join(d, f)) // 1024
        parts.append(f'<div><img src="data:image/jpeg;base64,{base64.b64encode(buf.getvalue()).decode()}"><small>{f} ({kb} KB)</small></div>')
    parts.append('</div>')
with open(out, 'w', encoding='utf-8') as fh:
    fh.write(''.join(parts))
print('wrote', out, os.path.getsize(out) // 1024, 'KB')
