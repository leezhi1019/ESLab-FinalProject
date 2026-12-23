"""Render every <name>.tikz in a folder to <name>.png with the deck fonts (標楷體 + Times New Roman).
usage: python render_tikz.py tikz_dir"""
import glob
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tex2docx import render_tikz  # noqa: E402

for f in sorted(glob.glob(os.path.join(sys.argv[1], '*.tikz'))):
    render_tikz(open(f, encoding='utf-8').read(), f[:-5] + '.png')
