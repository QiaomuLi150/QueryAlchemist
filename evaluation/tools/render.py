"""Render SVG -> PNG with the locally installed headless Chromium (software rendering; no GPU compute, no network). Usage: render.py in.svg out.png [scale]"""
import subprocess, sys, re, glob, os
svg, png = sys.argv[1], sys.argv[2]
scale = sys.argv[3] if len(sys.argv) > 3 else "2"
m = re.search(r'width="(\d+)" height="(\d+)"', open(svg).read())
w, h = int(m.group(1)), int(m.group(2))
bin_ = glob.glob(os.path.expanduser("~/.cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell"))[0]
r = subprocess.run([bin_, "--no-sandbox", "--disable-gpu", "--hide-scrollbars", f"--force-device-scale-factor={scale}", f"--screenshot={png}", f"--window-size={w},{h}", "file://" + os.path.abspath(svg)], capture_output=True, text=True, timeout=90)
print("rendered", png, os.path.getsize(png) if os.path.exists(png) else "FAILED")
