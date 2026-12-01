"""Report slide PNG sizes and shrink any file over the limit (default 1.9 MB) in place.

Usage: python check-sizes.py <deck-folder> [limit_kb]
Shrinks by quantizing to 256 colors (still a PNG, no resize). Exit code 1 if a file is still too big.
"""
import os
import sys
from PIL import Image

folder = sys.argv[1]
limit = int(sys.argv[2]) * 1024 if len(sys.argv) > 2 else 1900 * 1024
bad = 0
for name in sorted(os.listdir(folder)):
    if not name.lower().endswith('.png'):
        continue
    p = os.path.join(folder, name)
    size = os.path.getsize(p)
    note = ''
    if size > limit:
        im = Image.open(p).convert('RGB').quantize(256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.FLOYDSTEINBERG)
        im.save(p, optimize=True)
        size = os.path.getsize(p)
        note = ' (quantized)'
    if size > limit:
        bad += 1
        note += ' STILL OVER'
    print(f'{name}: {size / 1024:.0f} KB{note}')
sys.exit(1 if bad else 0)
