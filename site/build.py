#!/usr/bin/env python3
"""Assemble the dependency-free GitHub Pages artifact."""
from pathlib import Path
import shutil

root = Path(__file__).resolve().parent
output = root / 'dist'
if output.exists():
    shutil.rmtree(output)
output.mkdir()
html = (root / 'index.html').read_text()
css = (root / 'styles.css').read_text()
js = (root / 'site.js').read_text()
html = html.replace('<link rel="stylesheet" href="./styles.css">', f'<style>{css}</style>')
html = html.replace('<script src="./site.js" defer></script>', '')
(output / 'index.html').write_text(html.replace('</body>', f'<script>{js}</script></body>'))
