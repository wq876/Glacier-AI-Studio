# -*- coding: utf-8 -*-
"""用户视角交互测试：矩形框选 + 多边形框选 + 按钮解锁 + 初始态干净。"""
import sys
import time
import base64
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_test import CDP, BASE

OUT = Path(__file__).resolve().parents[1] / "data" / "_review"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    c = CDP()
    c.launch("about:blank")
    try:
        c.goto(BASE + "/workbench.html")
        # 等 state 初始化
        for _ in range(40):
            ok = c.eval("!!(window.state && state.current!==undefined)")
            if ok:
                break
            time.sleep(0.5)
        time.sleep(2.0)

        print("[初始态]")
        print("  imagerySelect 值:", c.eval("document.getElementById('imagerySelect').value"))
        print("  选项数:", c.eval("document.querySelectorAll('#imagerySelect option').length"))
        print("  btnRun 禁用:", c.eval("document.getElementById('btnRun').disabled"))
        print("  state.bbox:", c.eval("JSON.stringify(state.bbox)"))

        # 矩形框选
        print("[矩形框选]")
        c.eval("document.getElementById('btnDraw').click()")
        time.sleep(0.4)
        x0, y0, x1, y1 = 380, 320, 760, 640
        c.mouse("mousePressed", x0, y0)
        for i in range(1, 9):
            c.mouse("mouseMoved", x0 + (x1 - x0) * i / 8, y0 + (y1 - y0) * i / 8)
            time.sleep(0.04)
        c.mouse("mouseReleased", x1, y1)
        time.sleep(0.8)
        print("  state.bbox:", c.eval("JSON.stringify(state.bbox)"))
        print("  bboxInfo 可见:", c.eval("document.getElementById('bboxInfo').style.display"))
        print("  btnBboxGee 文案:", c.eval("document.getElementById('btnBboxGee').innerText.trim()"))
        print("  btnBboxGee 禁用:", c.eval("document.getElementById('btnBboxGee').disabled"))
        c.shot(str(OUT / "ui_rect.png"))

        # 多边形
        print("[多边形框选]")
        c.eval("document.getElementById('btnPoly').click()")
        time.sleep(0.4)
        pts = [(500, 360), (760, 380), (720, 640), (520, 600)]
        for (px, py) in pts:
            c.mouse("mousePressed", px, py)
            c.mouse("mouseReleased", px, py)
            time.sleep(0.25)
        print("  顶点数显示:", c.eval("document.getElementById('polyCount').innerText"))
        print("  完成按钮禁用:", c.eval("document.getElementById('btnPolyDone').disabled"))
        c.mouse("mousePressed", pts[0][0], pts[0][1])
        c.mouse("mouseReleased", pts[0][0], pts[0][1])
        time.sleep(0.6)
        print("  polyCtl 可见:", c.eval("document.getElementById('polyCtl').style.display"))
        print("  state.polygon 顶点:", c.eval("state.polygon?state.polygon.coordinates[0].length:null"))
        c.shot(str(OUT / "ui_poly.png"))
    finally:
        c.close()


if __name__ == "__main__":
    main()
