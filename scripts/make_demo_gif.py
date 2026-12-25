# -*- coding: utf-8 -*-
"""重制 README 演示 GIF/MP4。

保留旧版演示动线：真实地图连续放大 -> 真实鼠标框选 -> 分类淡入 -> 总览大屏。
改进点：
1. 每一帧缩放都等待地图瓦片加载完成，不截半加载画面；
2. 分类结果只显示在用户框选的矩形内部，矩形外保留原始影像。
"""
import base64
import json
import math
import shutil
import sqlite3
import subprocess
import time
import urllib.request
from pathlib import Path

import numpy as np
import rasterio
from PIL import Image, ImageDraw
from rasterio.warp import transform_bounds
from websocket import create_connection

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8011"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PORT = 9225
W, H = 1440, 900
OUT_GIF = ROOT / "docs" / "images" / "demo.gif"
OUT_MP4 = ROOT / "docs" / "images" / "demo.mp4"
RUN_DIR = ROOT / "data" / "_gif_frames" / "reliable"
STAGE_DIR = RUN_DIR / "stages"
FRAME_DIR = RUN_DIR / "frames"
CONTACT = ROOT / "data" / "_review" / "demo_gif_reliable_contact.png"
DB = ROOT / "data" / "glacier.db"
RID = 993004
B = {"w": 80.053456, "s": 42.133233, "e": 80.099720, "n": 42.179406}
CENTER = [(B["w"] + B["e"]) / 2, (B["s"] + B["n"]) / 2]


class CDP:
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
                targets = json.load(
                    urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=3)
                )
                pages = [x for x in targets if x.get("type") == "page"]
                if pages:
                    self.ws = create_connection(pages[0]["webSocketDebuggerUrl"], timeout=30)
                    break
            except Exception:
                continue
        if not self.ws:
            raise RuntimeError("Chrome CDP 连接失败")
        self.cmd("Page.enable")
        self.cmd("Runtime.enable")
        self.cmd("Network.enable")
        self.cmd("Network.setCacheDisabled", {"cacheDisabled": True})
        self.cmd("Emulation.setDeviceMetricsOverride", {
            "width": W,
            "height": H,
            "deviceScaleFactor": 1,
            "mobile": False,
        })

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

    def ev(self, expr):
        result = self.cmd("Runtime.evaluate", {
            "expression": expr,
            "returnByValue": True,
            "awaitPromise": True,
        })
        return result.get("result", {}).get("value")

    def mouse(self, typ, x, y, button="left"):
        self.cmd("Input.dispatchMouseEvent", {
            "type": typ,
            "x": x,
            "y": y,
            "button": button,
            "clickCount": 1 if typ == "mousePressed" else 0,
        })

    def shot(self, path):
        data = self.cmd(
            "Page.captureScreenshot",
            {"format": "png", "captureBeyondViewport": False},
        )["data"]
        Path(path).write_bytes(base64.b64decode(data))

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


def wait_expr(c, expr, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if c.ev(expr):
            return True
        time.sleep(0.3)
    return False


def wait_workbench(c):
    if not wait_expr(
        c,
        "typeof map==='object' && typeof state==='object' && !!document.getElementById('sideDock')",
        45,
    ):
        raise RuntimeError("工作台未初始化")


def wait_map(c, timeout=45, settle=0.12):
    ok = wait_expr(c, """(async()=>{
      for(let i=0;i<180;i++){
        const overlay=document.getElementById('mapLoading');
        const overlayHidden=!overlay || getComputedStyle(overlay).display==='none' ||
                            getComputedStyle(overlay).opacity==='0' || overlay.hidden;
        if(map.loaded() && (!map.areTilesLoaded || map.areTilesLoaded()) &&
           !map.isMoving() && overlayHidden) return true;
        await new Promise(r=>setTimeout(r,200));
      }
      return false;
    })()""", timeout)
    if not ok:
        raise RuntimeError("地图瓦片未在超时内加载完成")
    if settle:
        time.sleep(settle)


def set_map(c, center, zoom):
    c.ev(f"map.jumpTo({{center:[{center[0]},{center[1]}],zoom:{zoom}}});true")
    wait_map(c)


def project_box(c):
    return c.ev("""(()=>{
      const a=map.project([80.053456,42.179406]);
      const b=map.project([80.099720,42.133233]);
      const r=document.getElementById('map').getBoundingClientRect();
      return {
        x0:a.x+r.left,y0:a.y+r.top,x1:b.x+r.left,y1:b.y+r.top,
        left:r.left,top:r.top,right:r.right,bottom:r.bottom,w:r.width,h:r.height
      };
    })()""")


def ease(t):
    return t * t * (3.0 - 2.0 * t)


def run_ffmpeg(args):
    exe = shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("PATH 中找不到 ffmpeg")
    subprocess.run([exe, "-y", *args], check=True)


def clear_generated_files():
    STAGE_DIR.mkdir(parents=True, exist_ok=True)
    FRAME_DIR.mkdir(parents=True, exist_ok=True)
    for folder in (STAGE_DIR, FRAME_DIR):
        for p in folder.iterdir():
            if p.is_file():
                p.unlink()


def rgba_to_data_url(img):
    import io
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def make_imagery_preview(imagery_id):
    with sqlite3.connect(DB) as conn:
        row = conn.execute(
            "SELECT path FROM imagery WHERE id=?", (imagery_id,)
        ).fetchone()
    if not row:
        raise RuntimeError(f"找不到影像 #{imagery_id}")
    with rasterio.open(row[0]) as src:
        if src.count < 4:
            raise RuntimeError("影像波段不足，无法生成真彩色预览")
        r = src.read(3).astype(np.float32)
        g = src.read(2).astype(np.float32)
        b = src.read(1).astype(np.float32)
        bounds = list(src.bounds)
        if str(src.crs) != "EPSG:4326":
            bounds = list(transform_bounds(str(src.crs), "EPSG:4326", *bounds))

    def stretch(a):
        valid = a[np.isfinite(a) & (a != 0)]
        if valid.size:
            lo, hi = np.percentile(valid, [2, 98])
        else:
            lo, hi = 0.0, 1.0
        if hi <= lo:
            hi = lo + 1.0
        v = np.clip((a - lo) / (hi - lo), 0, 1)
        return (np.power(v, 0.95) * 255).astype(np.uint8)

    rgb = np.dstack([stretch(r), stretch(g), stretch(b)])
    alpha = np.where((r != 0) | (g != 0) | (b != 0), 255, 0).astype(np.uint8)
    return rgba_to_data_url(Image.fromarray(np.dstack([rgb, alpha]), "RGBA")), bounds


def make_class_preview(result_id):
    with sqlite3.connect(DB) as conn:
        row = conn.execute(
            "SELECT class_tif FROM result WHERE id=?", (result_id,)
        ).fetchone()
    if not row:
        raise RuntimeError(f"找不到成果 #{result_id}")
    with rasterio.open(row[0]) as src:
        cls = src.read(1)
        bounds = list(src.bounds)
        if str(src.crs) != "EPSG:4326":
            bounds = list(transform_bounds(str(src.crs), "EPSG:4326", *bounds))
    rgba = np.zeros((*cls.shape, 4), dtype=np.uint8)
    bare = cls == 1
    debris = cls == 2
    rgba[bare] = [56, 189, 248, 178]
    rgba[debris] = [251, 146, 60, 178]
    return rgba_to_data_url(Image.fromarray(rgba, "RGBA")), bounds


def add_image_overlay(c, source_id, layer_id, data_url, bounds):
    coords = [
        [bounds[0], bounds[3]], [bounds[2], bounds[3]],
        [bounds[2], bounds[1]], [bounds[0], bounds[1]],
    ]
    c.ev(f"""(()=>{{
      if(map.getLayer('{layer_id}')) map.removeLayer('{layer_id}');
      if(map.getSource('{source_id}')) map.removeSource('{source_id}');
      map.addSource('{source_id}', {{
        type:'image', url:{json.dumps(data_url)},
        coordinates:{json.dumps(coords)}
      }});
      map.addLayer({{
        id:'{layer_id}', type:'raster', source:'{source_id}',
        paint:{{'raster-opacity':1,'raster-fade-duration':0}}
      }});
      return true;
    }})()""")


def save_frame(c, index):
    c.shot(FRAME_DIR / f"f{index:04d}.png")
    return index + 1


def contact_sheet(keys, path):
    frames = sorted(FRAME_DIR.glob("f*.png"))
    tw, th = 360, 225
    sheet = Image.new("RGB", (tw * 3, th * math.ceil(len(keys) / 3)), (10, 15, 25))
    draw = ImageDraw.Draw(sheet)
    for n, i in enumerate(keys):
        im = Image.open(frames[min(i, len(frames) - 1)]).convert("RGB")
        im = im.resize((tw, th), Image.LANCZOS)
        x, y = (n % 3) * tw, (n // 3) * th
        sheet.paste(im, (x, y))
        draw.rectangle((x, y, x + 70, y + 20), fill=(0, 0, 0))
        draw.text((x + 5, y + 4), f"F{i}", fill=(255, 255, 255))
    sheet.save(path)


def choose_rect(c):
    box = project_box(c)
    pad = 10
    x0 = max(int(box["left"] + pad), int(round(box["x0"])))
    x1 = min(int(box["right"] - pad), int(round(box["x1"])))
    y0 = max(int(box["top"] + 55), int(round(box["y0"])))
    y1 = min(int(box["bottom"] - pad), int(round(box["y1"])))
    # 在影像内部再内缩，形成明确的矩形研究区，而不是框住整幅影像。
    inset_x = int((x1 - x0) * 0.14)
    inset_y = int((y1 - y0) * 0.12)
    x0 += inset_x
    x1 -= inset_x
    y0 += inset_y
    y1 -= inset_y
    return x0, y0, x1, y1, box


def classification_display(base_img, full_img, map_box, selected_box):
    """分类只保留在框选矩形内，矩形外恢复原始影像。"""
    out = full_img.copy()
    mx0, my0 = int(map_box["left"]), int(map_box["top"])
    mx1, my1 = int(map_box["right"]), int(map_box["bottom"])
    out.paste(base_img.crop((mx0, my0, mx1, my1)), (mx0, my0))
    sx0, sy0, sx1, sy1 = selected_box
    out.paste(full_img.crop((sx0, sy0, sx1, sy1)), (sx0, sy0))
    return out


def main():
    clear_generated_files()
    imagery_url, imagery_bounds = make_imagery_preview(9)
    class_url, class_bounds = make_class_preview(RID)
    c = CDP()
    c.launch()
    idx = 0
    try:
        print("[1/5] 预热全球、区域和研究区瓦片")
        c.goto(BASE + "/workbench.html")
        wait_workbench(c)
        wait_map(c)
        for zoom in (5.5, 7.5, 9.5, 11.2, 12.25):
            set_map(c, CENTER, zoom)
        set_map(c, [87.6, 43.2], 3.2)

        print("[2/5] 真实地图连续放大")
        for _ in range(4):
            idx = save_frame(c, idx)
        steps = 24
        start_center = [87.6, 43.2]
        start_zoom = 3.2
        end_zoom = 12.25
        for i in range(steps):
            t = ease(i / (steps - 1))
            center = [
                start_center[0] + (CENTER[0] - start_center[0]) * t,
                start_center[1] + (CENTER[1] - start_center[1]) * t,
            ]
            zoom = start_zoom + (end_zoom - start_zoom) * t
            c.ev(f"map.jumpTo({{center:[{center[0]},{center[1]}],zoom:{zoom}}});true")
            wait_map(c, timeout=25, settle=0.08)
            idx = save_frame(c, idx)
        # 全球底图在这个区域的高级别本身分辨率有限，切入本地 Sentinel-2 高清影像。
        c.ev("(async()=>{await selectImagery(9);return true;})()")
        wait_map(c, settle=0.5)
        add_image_overlay(c, "demo-imagery", "demo-imagery-layer", imagery_url, imagery_bounds)
        if c.ev("!!map.getLayer('img-layer')"):
            c.ev("map.setLayoutProperty('img-layer','visibility','none');true")
        time.sleep(0.8)
        for _ in range(4):
            idx = save_frame(c, idx)

        print("[3/5] 真实矩形框选")
        x0, y0, x1, y1, map_box = choose_rect(c)
        c.ev("document.getElementById('btnDraw').click()")
        time.sleep(0.3)
        c.mouse("mousePressed", x0, y0)
        drag_steps = 12
        for i in range(1, drag_steps + 1):
            c.mouse("mouseMoved", x0 + (x1 - x0) * i / drag_steps,
                    y0 + (y1 - y0) * i / drag_steps)
            time.sleep(0.055)
            idx = save_frame(c, idx)
        c.mouse("mouseReleased", x1, y1)
        wait_map(c, settle=0.2)
        base_selected = STAGE_DIR / "selected_base.png"
        c.shot(base_selected)
        for _ in range(4):
            idx = save_frame(c, idx)

        print("[4/5] 分类淡入，仅限框选矩形")
        c.ev(f"""(async()=>{{
          const s=await fetch('/api/results/{RID}/stats').then(r=>r.json());
          applyResult({RID},s,'8band');
          if(map.getLayer('cls-layer')) map.setLayoutProperty('cls-layer','visibility','none');
          return true;
        }})()""")
        add_image_overlay(c, "demo-class", "demo-class-layer", class_url, class_bounds)
        time.sleep(1.0)
        classified_full = STAGE_DIR / "classified_full.png"
        c.shot(classified_full)

        print("[5/5] 总览大屏")
        c.goto(BASE + "/dashboard.html")
        if not wait_expr(
            c,
            "document.body.innerText.includes('分类构成') && document.querySelectorAll('canvas').length>=4",
            60,
        ):
            raise RuntimeError("总览大屏未加载完成")
        if c.ev("typeof map==='object'"):
            try:
                wait_map(c, timeout=45, settle=0.5)
            except Exception:
                pass
        time.sleep(0.8)
        dashboard_path = STAGE_DIR / "dashboard.png"
        c.shot(dashboard_path)
    finally:
        c.close()

    base_img = Image.open(base_selected).convert("RGB")
    full_img = Image.open(classified_full).convert("RGB")
    masked = classification_display(base_img, full_img, map_box, (x0, y0, x1, y1))

    # 分类和侧栏数据一起淡入；地图矩形外由 classification_display 保持原图。
    for i in range(1, 11):
        Image.blend(base_img, masked, i / 10).save(FRAME_DIR / f"f{idx:04d}.png")
        idx += 1
    for _ in range(8):
        masked.save(FRAME_DIR / f"f{idx:04d}.png")
        idx += 1

    dash_img = Image.open(dashboard_path).convert("RGB")
    for i in range(1, 9):
        Image.blend(masked, dash_img, i / 8).save(FRAME_DIR / f"f{idx:04d}.png")
        idx += 1
    for _ in range(10):
        dash_img.save(FRAME_DIR / f"f{idx:04d}.png")
        idx += 1

    keys = [0, 8, 16, 24, 32, 40, 48, 56, 64, 72, 80, idx - 1]
    contact_sheet(keys, CONTACT)

    pattern = str(FRAME_DIR / "f%04d.png")
    gif_filter = (
        "scale=900:563:flags=lanczos,split[s0][s1];"
        "[s0]palettegen=max_colors=160:stats_mode=diff[p];"
        "[s1][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle"
    )
    run_ffmpeg([
        "-framerate", "10", "-i", pattern,
        "-vf", gif_filter, "-gifflags", "+transdiff", "-loop", "0",
        str(OUT_GIF),
    ])
    run_ffmpeg([
        "-framerate", "10", "-i", pattern,
        "-c:v", "libx264", "-preset", "slow", "-crf", "20",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        str(OUT_MP4),
    ])
    print(f"GIF: {OUT_GIF} {OUT_GIF.stat().st_size / 1024 / 1024:.2f} MB")
    print(f"MP4: {OUT_MP4} {OUT_MP4.stat().st_size / 1024 / 1024:.2f} MB")
    print(f"FRAMES={idx} CONTACT={CONTACT}")


if __name__ == "__main__":
    main()
