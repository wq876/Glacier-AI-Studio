# -*- coding: utf-8 -*-
"""逐页截图留证（供人工视觉检查），含 favicon 404 复检。"""
import base64
import time
from pathlib import Path

from ui_test import CDP, BASE

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
PAGES = [("index", "/"), ("workbench", "/workbench.html"),
         ("analysis", "/analysis.html"), ("tasks", "/tasks.html"),
         ("results", "/results.html")]


def main():
    cdp = CDP()
    cdp.launch("about:blank")
    try:
        for name, page in PAGES:
            cdp.goto(BASE + page)
            time.sleep(2.0)
            shot = DATA / f"_audit_{name}.png"
            png = cdp.cmd("Page.captureScreenshot", {"format": "png"})
            shot.write_bytes(base64.b64decode(png["data"]))
            failed = cdp.eval("""performance.getEntriesByType('resource')
                .filter(r => r.responseStatus >= 400).map(r => r.name)""") or []
            print(f"{name:10} {shot.name:24} 404资源={failed}")
    finally:
        if cdp.ws:
            cdp.ws.close()
        if cdp.proc:
            cdp.proc.terminate()


if __name__ == "__main__":
    main()
