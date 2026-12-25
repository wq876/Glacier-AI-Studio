# -*- coding: utf-8 -*-
"""生成 README 静态截图与旧版 GIF 帧序列。

README 演示 GIF 请优先运行 scripts/make_demo_gif.py；本脚本保留用于静态截图和
兼容旧的 1440x900 帧序列工作流。

输出：
  docs/images/*.png            各页截图（1440x900）
  data/_gif_frames/f%04d.png   GIF 帧（1440x900，后续 ffmpeg 合成）
"""
import base64
import json
import math
import subprocess
import time
import urllib.request
from pathlib import Path

from websocket import create_connection

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8011"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PORT = 9223
W, H = 1440, 900

IMAGES = ROOT / "docs" / "images"
FRAMES = ROOT / "data" / "_gif_frames"

# 目标成果（近方形研究区，8band）
RID = 993004
B = {"w": 80.053456, "s": 42.133233, "e": 80.09972, "n": 42.179406}
CLNG, CLAT = (B["w"] + B["e"]) / 2, (B["s"] + B["n"]) / 2


class C:
    def __init__(self):
        self._id = 0
        self.ws = None
        self.proc = None

    def launch(self):
        self.proc = subprocess.Popen([
            CHROME, "--headless=new", f"--remote-debugging-port={PORT}",
            f"--window-size={W},{H}", "--force-device-scale-factor=1",
            "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
            "--disable-extensions", "about:blank",
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(60):
            time.sleep(0.5)
            try:
                ts = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json"))
                pages = [t for t in ts if t["type"] == "page"]
                if pages:
                    self.ws = create_connection(pages[0]["webSocketDebuggerUrl"], timeout=30)
                    break
            except Exception:
                continue
        if not self.ws:
            raise RuntimeError("CDP 连接失败")
        self.cmd("Page.enable")
        self.cmd("Runtime.enable")

    def cmd(self, method, params=None):
        self._id += 1
        mid = self._id
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        while True:
            m = json.loads(self.ws.recv())
            if m.get("id") == mid:
                return m.get("result", {})

    def goto(self, url):
        self.cmd("Page.navigate", {"url": url})

    def ev(self, expr):
        r = self.cmd("Runtime.evaluate",
                     {"expression": expr, "returnByValue": True, "awaitPromise": True})
        return r.get("result", {}).get("value")

    def mouse(self, typ, x, y, button="left"):
        self.cmd("Input.dispatchMouseEvent", {
            "type": typ, "x": x, "y": y, "button": button,
            "clickCount": 1 if typ == "mousePressed" else 0})

    def shot(self, path):
        r = self.cmd("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False})
        Path(path).write_bytes(base64.b64decode(r["data"]))

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass
        if self.proc:
            self.proc.terminate()


def wait_ready(c, timeout=30):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if c.ev("typeof map==='object' && typeof state==='object' && map.loaded()"):
            return True
        time.sleep(0.5)
    return False


def map_idle(c, timeout=9000):
    c.ev("new Promise(r=>{if(map.loaded())return r(true);"
         f"map.once('idle',()=>r(true));setTimeout(()=>r(false),{timeout});}})")


def ease(t):
    return t * t * (3 - 2 * t)


def project_box(c):
    js = ("(()=>{const a=map.project([" + str(B["w"]) + "," + str(B["n"]) + "]),"
          "b=map.project([" + str(B["e"]) + "," + str(B["s"]) + "]);"
          "const r=document.getElementById('map').getBoundingClientRect();"
          "return {x0:a.x+r.left,y0:a.y+r.top,x1:b.x+r.left,y1:b.y+r.top,"
          "dx:Math.abs(b.x-a.x),dy:Math.abs(b.y-a.y),"
          "top:r.top,h:r.height,left:r.left,w:r.width};})()")
    return c.ev(js)


def main():
    IMAGES.mkdir(parents=True, exist_ok=True)
    FRAMES.mkdir(parents=True, exist_ok=True)
    for p in FRAMES.glob("*.png"):
        p.unlink()

    c = C()
    c.launch()
    try:
        # ---------- 静态截图 ----------
        print("[1] 静态截图")
        c.goto(BASE + "/workbench.html"); wait_ready(c); map_idle(c); time.sleep(0.8)
        c.shot(IMAGES / "workbench.png")
        for name, url, extra in [("dashboard", "/dashboard.html", 1.0),
                                 ("analysis", "/analysis.html", 3.0),
                                 ("results", "/results.html", 1.0),
                                 ("tasks", "/tasks.html", 1.0),
                                 ("change", "/change.html", 1.0)]:
            c.goto(BASE + url); time.sleep(3.0 + extra)
            c.shot(IMAGES / f"{name}.png")
            print("   ", name)
        c.goto(BASE + "/check.html"); time.sleep(3.0)
        c.ev("(()=>{const s=document.getElementById('resSel');if(s){s.value='993004';s.dispatchEvent(new Event('change'));}})()")
        time.sleep(2.5)
        c.shot(IMAGES / "check.png")
        print("    check")

        # ---------- GIF 录制 ----------
        print("[2] GIF 录制")
        c.goto(BASE + "/workbench.html"); wait_ready(c)

        # 自适应缩放：保证结果范围在可视区内且留边
        z = 12.2
        c.ev(f"map.jumpTo({{center:[{CLNG},{CLAT}],zoom:{z}}});")
        map_idle(c); time.sleep(0.8)
        bx = project_box(c)
        while bx["dy"] > bx["h"] * 0.62 and z > 9:
            z -= 0.4
            c.ev(f"map.jumpTo({{center:[{CLNG},{CLAT}],zoom:{z}}});")
            map_idle(c); time.sleep(0.5)
            bx = project_box(c)
        print(f"   目标缩放 {z:.1f}，框 {bx['dx']:.0f}x{bx['dy']:.0f}px，可视区 {bx['w']:.0f}x{bx['h']:.0f}")

        # 回全球起点（终点已预热瓦片）
        c.ev("map.jumpTo({center:[87.6,43.2],zoom:3.2});")
        map_idle(c); time.sleep(0.5)

        idx = 0
        def frame():
            nonlocal idx
            c.shot(FRAMES / f"f{idx:04d}.png"); idx += 1

        N = 26
        sx, sy, sz = 87.6, 43.2, 3.2
        for i in range(N):
            t = ease(i / (N - 1))
            c.ev(f"map.jumpTo({{center:[{sx + (CLNG - sx) * t},{sy + (CLAT - sy) * t}],"
                 f"zoom:{sz + (z - sz) * t}}});")
            time.sleep(0.09)
            frame()
        # 精确定位到终点并等瓦片
        c.ev(f"map.jumpTo({{center:[{CLNG},{CLAT}],zoom:{z}}});")
        map_idle(c); time.sleep(0.3)

        bx = project_box(c)
        x0 = max(bx["left"] + 12, min(bx["x0"], bx["left"] + bx["w"] - 12))
        x1 = max(bx["left"] + 12, min(bx["x1"], bx["left"] + bx["w"] - 12))
        y0 = max(bx["top"] + 58, min(bx["y0"], bx["top"] + bx["h"] - 12))
        y1 = max(bx["top"] + 58, min(bx["y1"], bx["top"] + bx["h"] - 12))
        print(f"   框选坐标: ({x0:.0f},{y0:.0f})-({x1:.0f},{y1:.0f})")

        c.ev("document.getElementById('btnDraw').click()")
        time.sleep(0.35)
        c.mouse("mousePressed", x0, y0)
        M = 12
        for i in range(1, M + 1):
            c.mouse("mouseMoved", x0 + (x1 - x0) * i / M, y0 + (y1 - y0) * i / M)
            time.sleep(0.06)
            frame()
        c.mouse("mouseReleased", x1, y1)
        time.sleep(0.45)
        for _ in range(4):
            frame(); time.sleep(0.1)

        # 分类结果淡入
        c.ev("(async()=>{const s=await fetch('/api/results/" + str(RID) + "/stats').then(r=>r.json());"
             "applyResult(" + str(RID) + ", s, '8band');"
             "map.setPaintProperty('cls-layer','raster-opacity',0);})()")
        time.sleep(0.8)
        K = 14
        for i in range(K):
            v = 0.85 * (i / (K - 1))
            c.ev(f"map.setPaintProperty('cls-layer','raster-opacity',{v});")
            time.sleep(0.07)
            frame()
        time.sleep(0.5)
        for _ in range(8):
            frame(); time.sleep(0.1)

        last_workbench = FRAMES / f"f{idx-1:04d}.png"
        print("   工作台帧数:", idx)

        # 大屏（用于交叉淡化）
        c.goto(BASE + "/dashboard.html"); time.sleep(4.5)
        dash = FRAMES / "_dashboard.png"
        c.shot(dash)
        print("   录制完成")
    finally:
        c.close()

    # 交叉淡化 + 尾帧
    from PIL import Image
    base = Image.open(last_workbench).convert("RGB")
    dashimg = Image.open(FRAMES / "_dashboard.png").convert("RGB").resize(base.size, Image.LANCZOS)
    idx = len(list(FRAMES.glob("f*.png")))
    for i in range(1, 11):
        Image.blend(base, dashimg, i / 10).save(FRAMES / f"f{idx:04d}.png"); idx += 1
    for _ in range(14):
        dashimg.save(FRAMES / f"f{idx:04d}.png"); idx += 1
    print("   总帧数:", idx)


if __name__ == "__main__":
    main()
