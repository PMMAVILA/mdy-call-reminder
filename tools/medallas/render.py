import os, sys
from playwright.sync_api import sync_playwright
D = os.path.dirname(os.path.abspath(__file__))
os.makedirs(f"{D}/png", exist_ok=True)
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/opt/pw-browsers/chromium-1194/chrome-linux/chrome")
    pg = b.new_page(viewport={"width":512,"height":512}, device_scale_factor=1)
    for f in sorted(os.listdir(f"{D}/svg")):
        svg = open(f"{D}/svg/{f}").read().replace('width="256" height="256"','width="512" height="512"')
        pg.set_content(f'<html><body style="margin:0;background:transparent">{svg}</body></html>')
        pg.locator("svg").screenshot(path=f"{D}/png/{f[:-4]}_512.png", omit_background=True)
    b.close()
print("ok")
