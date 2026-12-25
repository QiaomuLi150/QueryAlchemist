"""Render an SVG to a high-resolution PNG and a vector PDF with cairosvg (no browser). Usage: render.py in.svg out.png [scale]
The figure generators already write PNG and PDF beside each SVG; this script is for re-rendering one file by hand."""
import sys
from pathlib import Path

import cairosvg

svg, png = sys.argv[1], sys.argv[2]
scale = float(sys.argv[3]) if len(sys.argv) > 3 else 2.5
cairosvg.svg2png(url=svg, write_to=png, scale=scale)
cairosvg.svg2pdf(url=svg, write_to=str(Path(png).with_suffix(".pdf")))
print("rendered", png)
