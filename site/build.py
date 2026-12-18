#!/usr/bin/env python3
"""Assemble the dependency-free GitHub Pages artifact."""
from pathlib import Path
import shutil

root = Path(__file__).resolve().parent
output = root / 'dist'
if output.exists():
    shutil.rmtree(output)
output.mkdir()
for name in ('index.html', 'styles.css', 'site.js'):
    shutil.copy2(root / name, output / name)
print(f'Static site built in {output}')
