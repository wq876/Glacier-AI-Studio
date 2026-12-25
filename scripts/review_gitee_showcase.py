# -*- coding: utf-8 -*-
"""检查 Gitee 公共项目页在手机宽度下能正常展示。"""
from __future__ import annotations

import base64
import json
import time
from pathlib import Path

from review_showcase import CDP


OUT = Path(__file__).resolve().parents[1] / "data" / "_review" / "showcase"
URL = "https://gitee.com/wqi876/glacier-ai-studio"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    cdp = CDP()
    try:
        cdp.launch()
        cdp.cmd("Page.addScriptToEvaluateOnNewDocument", {
            "source": """window.__errs=[];
              addEventListener('error',e=>__errs.push('ERR:'+e.message));
              addEventListener('unhandledrejection',e=>__errs.push('REJ:'+String(e.reason)));""",
        })
        report = {"states": {}, "screens": []}
        for width, height in ((360, 800), (390, 844)):
            cdp.cmd("Emulation.setDeviceMetricsOverride", {
                "width": width, "height": height,
                "deviceScaleFactor": 1, "mobile": True,
            })
            cdp.goto(URL)
            time.sleep(8)
            state = json.loads(cdp.eval("""JSON.stringify({
              title: document.title,
              heading: document.querySelector('h1')?.innerText || '',
              hasReadme: document.body.innerText.includes('冰川表碛智能解译平台'),
              imageCount: document.images.length,
              imagesReady: [...document.images].every(img => img.complete && img.naturalWidth > 0),
              hasDemoGif: [...document.images].some(img => img.src.includes('demo-loop.gif') && img.naturalWidth > 0),
              overflowX: document.documentElement.scrollWidth > innerWidth + 1
            })"""))
            report["states"][str(width)] = state
            data = cdp.cmd("Page.captureScreenshot", {
                "format": "png", "captureBeyondViewport": False,
            })["data"]
            output = OUT / f"gitee_public_{width}.png"
            output.write_bytes(base64.b64decode(data))
            report["screens"].append(str(output))
            if (not state["hasReadme"] or not state["imagesReady"]
                    or not state["hasDemoGif"] or state["overflowX"]):
                raise RuntimeError(f"{width}px Gitee 页面检查失败: {state}")

        report["errors"] = json.loads(cdp.eval(
            "JSON.stringify(window.__errs || [])"))
        report["bad_resources"] = json.loads(cdp.eval("""JSON.stringify(
          performance.getEntriesByType('resource')
            .filter(r => r.responseStatus >= 400).map(r => r.name))"""))
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if report["errors"] or report["bad_resources"]:
            raise SystemExit(1)
    finally:
        cdp.close()


if __name__ == "__main__":
    main()
