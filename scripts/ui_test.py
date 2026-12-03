# -*- coding: utf-8 -*-
"""通过 Chrome DevTools Protocol 做真实交互测试 + 截图。

验证工作台的：框选拖拽、建任务点击、进度轮询、结果叠加。
运行：D:/Miniconda_3/envs/gee/python.exe scripts/ui_test.py [scenario]
"""
import base64
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from websocket import create_connection

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PORT = 9222
BASE = "http://127.0.0.1:8011"


class CDP:
    def __init__(self):
        self._id = 0
        self.ws = None
        self.proc = None

    def launch(self, url="about:blank"):
        self.proc = subprocess.Popen([
            CHROME, "--headless=new", f"--remote-debugging-port={PORT}",
            "--window-size=1680,950", "--disable-gpu", "--no-sandbox",
            "--hide-scrollbars", "--disable-extensions", url,
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(40):
            time.sleep(0.5)
            try:
                targets = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json"))
                pages = [t for t in targets if t["type"] == "page"]
                if pages:
                    self.ws = create_connection(pages[0]["webSocketDebuggerUrl"], timeout=30)
                    break
            except Exception:
                continue
        if not self.ws:
            raise RuntimeError("Chrome CDP 连接失败")
        self.cmd("Page.enable")
        self.cmd("Runtime.enable")

    def cmd(self, method, params=None):
        self._id += 1
        mid = self._id
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == mid:
                return msg.get("result", {})

    def goto(self, url):
        self.cmd("Page.navigate", {"url": url})

    def eval(self, expr):
        r = self.cmd("Runtime.evaluate", {
            "expression": expr, "returnByValue": True, "awaitPromise": True})
        return r.get("result", {}).get("value")

    def mouse(self, typ, x, y, button="left"):
        self.cmd("Input.dispatchMouseEvent", {
            "type": typ, "x": x, "y": y, "button": button,
            "clickCount": 1 if typ == "mousePressed" else 0,
        })

    def shot(self, path):
        r = self.cmd("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False})
        Path(path).write_bytes(base64.b64decode(r["data"]))
        return path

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


def wait_val(cdp, expr, pred, timeout=180, interval=2):
    t0 = time.time()
    last = None
    while time.time() - t0 < timeout:
        last = cdp.eval(expr)
        if pred(last):
            return last
        time.sleep(interval)
    return last


def main():
    scenario = sys.argv[1] if len(sys.argv) > 1 else "full"
    c = CDP()
    out = {}
    try:
        c.launch()
        print("→ 打开工作台")
        c.goto(f"{BASE}/workbench.html")
        wait_val(c, "!!window.state && !!state.current", lambda v: v, timeout=40)
        time.sleep(2)

        if scenario in ("full", "draw"):
            print("→ 框选区域")
            c.eval("document.getElementById('btnDraw').click()")
            time.sleep(0.4)
            # 在地图中央拖一个矩形（视口坐标，顶栏 52px）
            x0, y0 = 360, 300
            x1, y1 = 700, 620
            c.mouse("mousePressed", x0, y0)
            for i in range(1, 8):
                c.mouse("mouseMoved", x0 + (x1 - x0) * i / 8, y0 + (y1 - y0) * i / 8)
                time.sleep(0.05)
            c.mouse("mouseReleased", x1, y1)
            time.sleep(0.8)
            bbox = c.eval("state.bbox")
            print("  bbox =", bbox)
            out["bbox"] = bbox
            c.shot(DATA / "_ui_draw.png")
            print("  截图 data/_ui_draw.png")

        if scenario == "region":
            print("→ 行政区搜索")
            c.eval("const i=document.getElementById('regionInput'); i.value='阿克苏'; i.dispatchEvent(new Event('input'))")
            time.sleep(2.0)
            n = c.eval("document.querySelectorAll('#regionSuggest .sg-item').length")
            print("  建议条数:", n)
            first = c.eval("document.querySelector('#regionSuggest .sg-item')?.querySelector('span')?.textContent")
            print("  首条:", first)
            out["suggest_count"] = n
            out["first"] = first
            c.eval("document.querySelector('#regionSuggest .sg-item').click()")
            time.sleep(2.5)
            picked = c.eval("document.getElementById('regionPicked').innerText")
            print("  已选:", picked)
            out["picked"] = picked
            c.shot(DATA / "_ui_region.png")
            print("  截图 data/_ui_region.png")

        if scenario == "region_full":
            print("→ 切到境内影像 #2")
            c.eval("const s=document.getElementById('imagerySelect'); s.value='2'; s.dispatchEvent(new Event('change'))")
            time.sleep(8)  # 等地图瓦片加载完（避免瓦片占用连接池导致 API 排队）
            print("  当前影像:", c.eval("state.current?.name"))
            print("→ 搜索并选波密县")
            c.eval("const i=document.getElementById('regionInput'); i.value='波密'; i.dispatchEvent(new Event('input'))")
            time.sleep(2.5)
            c.eval("document.querySelector('#regionSuggest .sg-item').click()")
            time.sleep(2.5)
            print("  已选:", c.eval("document.getElementById('regionPicked').innerText"))
            print("  state.bbox:", c.eval("JSON.stringify(state.bbox)"))
            print("  regionCode:", c.eval("state.regionCode"))
            c.shot(DATA / "_ui_region2.png")
            print("→ 按行政区解译")
            old = c.eval("state.taskId")
            c.eval("document.getElementById('btnRun').click()")
            new_tid = wait_val(c, "state.taskId", lambda v: v and v != old, timeout=40, interval=0.6)
            print("  新任务:", new_tid)
            st = wait_val(c, "document.getElementById('taskBadge').textContent",
                          lambda v: v in ("已完成", "失败"), timeout=400, interval=2)
            print("  状态:", st, "| 冰川:", c.eval("document.getElementById('stGlacier').textContent"))
            out.update({"scenario": "region_full", "task_id": new_tid, "status": st,
                        "glacier": c.eval("document.getElementById('stGlacier').textContent")})
            time.sleep(1.5)
            c.shot(DATA / "_ui_region_result.png")
            print("  截图 data/_ui_region_result.png")

        if scenario == "full":
            print("→ 创建解译任务（框选区域）")
            old_tid = c.eval("state.taskId")
            c.eval("document.getElementById('btnRun').click()")
            # 等新任务 ID 出现（避免被"历史结果已完成"误判）
            new_tid = wait_val(c, "state.taskId", lambda v: v and v != old_tid, timeout=40, interval=0.6)
            print("  新任务:", new_tid)
            st = wait_val(c, "document.getElementById('taskBadge').textContent",
                          lambda v: v in ("已完成", "失败"), timeout=300, interval=2)
            print("  最终状态:", st)
            prog = c.eval("document.getElementById('progPct').textContent")
            stats = c.eval("document.getElementById('stGlacier').textContent")
            note = c.eval("document.getElementById('statNote').textContent")
            print("  进度:", prog, "| 冰川面积:", stats)
            print("  统计说明:", note)
            out.update({"task_id": new_tid, "status": st, "progress": prog, "glacier": stats})
            time.sleep(1.2)
            c.shot(DATA / "_ui_result.png")
            print("  截图 data/_ui_result.png")

        # 捕获控制台错误
        errs = c.eval("JSON.stringify(window.__errs||[])")
        out["console_errors"] = errs
        print("→ 完成:", json.dumps(out, ensure_ascii=False))
    finally:
        c.close()


if __name__ == "__main__":
    main()
