"""Drives the SERVED page with a headless browser (playwright, in its own interpreter): waits for the title and the identity caption, checks there is no exception
banner, records timings and console errors, saves a screenshot and the visible text. usage: browser_probe.py URL OUTDIR LABEL"""
import json, os, sys, time
from pathlib import Path
from playwright.sync_api import sync_playwright

url, out, label = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
TIMEOUT = int(os.environ.get("PROBE_TIMEOUT_MS", "300000"))
out.mkdir(parents=True, exist_ok=True)
res = {"url": url, "label": label, "console_errors": [], "page_errors": []}
with sync_playwright() as p:
    exe = os.environ.get("PW_CHROMIUM_EXE")
    b = p.chromium.launch(executable_path=exe) if exe else p.chromium.launch()
    pg = b.new_page(viewport={"width": 1280, "height": 800})
    pg.on("console", lambda m: res["console_errors"].append(m.text[:300]) if m.type == "error" else None)
    pg.on("pageerror", lambda e: res["page_errors"].append(str(e)[:300]))
    t0 = time.monotonic(); pg.goto(url, wait_until="domcontentloaded"); res["goto_s"] = round(time.monotonic() - t0, 3)
    try:
        pg.wait_for_selector("text=AI Data Consultant", timeout=TIMEOUT); res["title_visible_s"] = round(time.monotonic() - t0, 3)
        pg.wait_for_selector("text=Original synthetic consumer-credit database", timeout=TIMEOUT); res["caption_visible_s"] = round(time.monotonic() - t0, 3)
        pg.wait_for_timeout(1500)
        res["ok"] = True
    except Exception as e:
        res["ok"] = False; res["error"] = str(e)[:400]
    res["exception_banners"] = pg.locator('[data-testid="stException"]').count()
    if res["exception_banners"]:
        res["exception_text"] = pg.locator('[data-testid="stException"]').first.inner_text()[:1500]
    body = pg.inner_text("body")
    res["caption_text"] = next((l for l in body.splitlines() if "Original synthetic consumer-credit database" in l), "")
    res["mentions_scripted_model"] = "scripted demo model" in body
    res["mentions_live_model"] = "model: live" in body
    res["sidebar_pack_line"] = next((l for l in body.splitlines() if "entries (" in l), "")
    (out / f"{label}_visible_text.txt").write_text(body)
    pg.screenshot(path=str(out / f"{label}.png"), full_page=True)
    b.close()
(out / f"{label}_browser.json").write_text(json.dumps(res, indent=1))
print(json.dumps({k: v for k, v in res.items() if k not in ("console_errors",)}, indent=1))
print("console errors:", len(res["console_errors"]))
