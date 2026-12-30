"""Manual/local browser smoke test. Start the API first, then run with Playwright installed."""
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE=os.getenv("CBIQ_BASE_URL","http://127.0.0.1:8000")
PASSWORD=os.getenv("CBIQ_ADMIN_PASSWORD")
if not PASSWORD: raise SystemExit("Set CBIQ_ADMIN_PASSWORD in the shell before running this test.")
OUT=Path("artifacts/browser-smoke"); OUT.mkdir(parents=True,exist_ok=True)
with sync_playwright() as p:
    browser=p.chromium.launch(headless=True)
    for name,viewport in [("desktop",{"width":1365,"height":900}),("mobile",{"width":390,"height":844})]:
        page=browser.new_page(viewport=viewport)
        page.goto(BASE,wait_until="domcontentloaded")
        page.get_by_placeholder("Administrator password").fill(PASSWORD)
        page.get_by_role("button",name="Sign in").click()
        page.get_by_role("button",name="Dashboard").wait_for()
        page.get_by_text("Market correlations & unusual USD/INR days").wait_for()
        page.screenshot(path=str(OUT/f"{name}.png"),full_page=True)
        assert page.locator("body").inner_text().find("CrossBorder IQ")>=0
        print(f"{name}: PASS; screenshot={OUT/f'{name}.png'}")
        page.close()
    browser.close()
