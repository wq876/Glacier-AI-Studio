# -*- coding: utf-8 -*-
"""CDP 实测多边形绘制 + 解译。"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_test import CDP, wait_val

c = CDP()
try:
    c.launch()
    c.goto("http://127.0.0.1:8011/workbench.html")
    wait_val(c, "!!window.state && !!state.current", lambda v: v, timeout=40)
    time.sleep(9)  # 等瓦片
    print("切到境内影像2")
    c.eval("const s=document.getElementById('imagerySelect'); s.value='2'; s.dispatchEvent(new Event('change'))")
    time.sleep(8)
    print("进入多边形模式")
    c.eval("document.getElementById('btnPoly').click()")
    time.sleep(0.6)
    # 在地图内点 4 个点（视口坐标，顶栏52px，地图区约 x<1300）
    pts = [(420, 260), (700, 300), (740, 560), (400, 520)]
    for (x, y) in pts:
        c.mouse("mousePressed", x, y)
        c.mouse("mouseReleased", x, y)
        time.sleep(0.35)
    time.sleep(0.6)
    print("顶点数:", c.eval("state.polyPoints.length"))
    print("完成按钮可用:", not c.eval("document.getElementById('btnPolyDone').disabled"))
    c.eval("document.getElementById('btnPolyDone').click()")
    time.sleep(0.8)
    print("polygon 已生成:", c.eval("!!state.polygon"))
    print("bbox:", c.eval("JSON.stringify(state.bbox)"))
    print("尺寸提示:", c.eval("document.getElementById('bboxText').innerText"))
    c.shot(Path(__file__).resolve().parents[1] / "data" / "_ui_poly.png")
    print("提交任务")
    old = c.eval("state.taskId")
    c.eval("document.getElementById('btnRun').click()")
    tid = wait_val(c, "state.taskId", lambda v: v and v != old, timeout=40, interval=0.6)
    print("新任务:", tid)
    st = wait_val(c, "document.getElementById('taskBadge').textContent",
                  lambda v: v in ("已完成", "失败"), timeout=400, interval=2)
    print("状态:", st, "| 冰川:", c.eval("document.getElementById('stGlacier').textContent"))
    print("errors:", c.eval("JSON.stringify(window.__errs||[])"))
    time.sleep(1)
    c.shot(Path(__file__).resolve().parents[1] / "data" / "_ui_poly_result.png")
finally:
    c.close()
