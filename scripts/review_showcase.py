# -*- coding: utf-8 -*-
"""桌面与手机端项目展示页巡检。"""
from __future__ import annotations

import base64
import json
import subprocess
import time
import urllib.request
from pathlib import Path

from websocket import create_connection


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "_review" / "showcase"
URL = "http://127.0.0.1:8020/"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PORT = 9226


class CDP:
    def __init__(self):
        self._id = 0
        self.ws = None
        self.proc = None

    def launch(self):
        self.proc = subprocess.Popen([
            CHROME, "--headless=new", f"--remote-debugging-port={PORT}",
            "--window-size=1440,1000", "--disable-gpu", "--no-sandbox",
            "--hide-scrollbars", "--disable-extensions", "about:blank",
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(50):
            time.sleep(0.4)
            try:
                targets = json.load(urllib.request.urlopen(
                    f"http://127.0.0.1:{PORT}/json", timeout=3))
                pages = [item for item in targets if item.get("type") == "page"]
                if pages:
                    self.ws = create_connection(
                        pages[0]["webSocketDebuggerUrl"], timeout=30)
                    break
            except Exception:
                continue
        if not self.ws:
            raise RuntimeError("Chrome CDP 连接失败")
        self.cmd("Page.enable")
        self.cmd("Runtime.enable")

    def cmd(self, method, params=None):
        self._id += 1
        current = self._id
        self.ws.send(json.dumps({
            "id": current, "method": method, "params": params or {},
        }))
        while True:
            message = json.loads(self.ws.recv())
            if message.get("id") == current:
                return message.get("result", {})

    def goto(self, url):
        self.cmd("Page.navigate", {"url": url})

    def eval(self, expression):
        result = self.cmd("Runtime.evaluate", {
            "expression": expression,
            "returnByValue": True,
            "awaitPromise": True,
        })
        return result.get("result", {}).get("value")

    def shot(self, path):
        metrics = self.cmd("Page.getLayoutMetrics")
        size = metrics.get("cssContentSize", {})
        width = size.get("width", 390)
        height = min(size.get("height", 3000), 8000)
        data = self.cmd("Page.captureScreenshot", {
            "format": "png", "captureBeyondViewport": True,
            "clip": {"x": 0, "y": 0, "width": width, "height": height, "scale": 1},
        })["data"]
        Path(path).write_bytes(base64.b64decode(data))
        return {"path": str(path), "width": round(width), "height": round(height)}

    def shot_viewport(self, path):
        data = self.cmd("Page.captureScreenshot", {
            "format": "png", "captureBeyondViewport": False,
        })["data"]
        Path(path).write_bytes(base64.b64decode(data))
        return {"path": str(path)}

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except Exception:
                self.proc.kill()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    report = {"errors": [], "screens": [], "states": {}}
    cdp = CDP()
    try:
        cdp.launch()
        cdp.cmd("Page.addScriptToEvaluateOnNewDocument", {
            "source": """window.__errs=[];
              addEventListener('error',e=>__errs.push('ERR:'+e.message));
              addEventListener('unhandledrejection',e=>__errs.push('REJ:'+String(e.reason)));""",
        })
        for width, height, mobile, name in (
            (360, 800, True, "showcase_360.png"),
            (390, 844, True, "showcase_390.png"),
            (1440, 1000, False, "showcase_1440.png"),
        ):
            cdp.cmd("Emulation.setDeviceMetricsOverride", {
                "width": width, "height": height,
                "deviceScaleFactor": 1, "mobile": mobile,
            })
            cdp.goto(URL)
            time.sleep(2)
            cdp.eval("window.scrollTo(0, document.body.scrollHeight)")
            time.sleep(2)
            cdp.eval("window.scrollTo(0, 0)")
            state = json.loads(cdp.eval("""JSON.stringify({
              title: document.querySelector('h1')?.innerText,
              compareVisible: !!document.getElementById('compare')?.getBoundingClientRect().width,
              primaryVisible: !!document.querySelector('.hero .button.primary')?.getBoundingClientRect().width,
              overflowX: document.documentElement.scrollWidth > innerWidth + 1,
              imagesReady: [...document.images].every(img => img.complete && img.naturalWidth > 0),
              videoReady: document.getElementById('projectVideo')?.readyState >= 0
            })"""))
            report["states"][str(width)] = state
            if not state["title"] or not state["compareVisible"]:
                raise RuntimeError(f"{width}px 首屏缺少主标题或对比图")
            if state["overflowX"]:
                raise RuntimeError(f"{width}px 出现横向溢出")
            if not state["imagesReady"]:
                raise RuntimeError(f"{width}px 存在未加载图片")
            report["screens"].append(cdp.shot(OUT / name))
            report["screens"].append(cdp.shot_viewport(
                OUT / f"showcase_{width}_viewport.png"))

        cdp.cmd("Emulation.setDeviceMetricsOverride", {
            "width": 390, "height": 844, "deviceScaleFactor": 1, "mobile": True,
        })
        cdp.goto(URL)
        time.sleep(1.5)
        compare_before = cdp.eval(
            "getComputedStyle(document.getElementById('compare')).getPropertyValue('--position')")
        cdp.eval("""(()=>{
          const r=document.getElementById('compareRange');
          r.value='72'; r.dispatchEvent(new Event('input',{bubbles:true}));
        })()""")
        compare_after = cdp.eval(
            "getComputedStyle(document.getElementById('compare')).getPropertyValue('--position')")
        report["compare"] = {"before": compare_before, "after": compare_after}
        if compare_after.strip() != "72%":
            raise RuntimeError(f"对比滑块未更新: {compare_after}")

        cdp.eval("document.getElementById('videoTrigger').click()")
        time.sleep(1.2)
        video_state = json.loads(cdp.eval("""JSON.stringify({
          paused: document.getElementById('projectVideo').paused,
          triggerHidden: document.getElementById('videoTrigger').hidden,
          duration: document.getElementById('projectVideo').duration
        })"""))
        report["video"] = video_state
        if video_state["triggerHidden"] is not True:
            raise RuntimeError(f"视频未进入播放状态: {video_state}")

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
