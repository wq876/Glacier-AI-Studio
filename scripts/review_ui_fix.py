# -*- coding: utf-8 -*-
"""UI 复核修复：框选首屏可见 + GEE 预检 + 成果中心变化行 + 熵图尺寸 + 加权OA KPI。"""
import sys
import time
import json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_test import CDP, BASE

OUT = Path(__file__).resolve().parents[1] / "data" / "_review"


def m(c, expr):
    return c.eval(expr)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    c = CDP()
    c.launch("about:blank")
    try:
        # 1) 工作台：框选按钮首屏可见 + GEE 预检
        c.goto(BASE + "/workbench.html")
        time.sleep(3.5)
        vis = m(c, """(()=>{const vh=window.innerHeight;
          const e=document.getElementById('btnDraw'); if(!e) return null;
          const b=e.getBoundingClientRect();
          return {vh, top:Math.round(b.top), bottom:Math.round(b.bottom),
                  visible: b.top>=0 && b.bottom<=vh};})()""")
        print("[框选按钮可见性]", vis)
        c.shot(str(OUT / "fix_workbench.png"))

        # 画大框（全球视图随手框 → 超大 bbox）
        m(c, "document.getElementById('btnDraw').click()")
        time.sleep(0.3)
        c.mouse("mousePressed", 380, 320)
        for i in range(1, 8):
            c.mouse("mouseMoved", 380 + (760 - 380) * i / 8, 320 + (640 - 320) * i / 8)
            time.sleep(0.04)
        c.mouse("mouseReleased", 760, 640)
        time.sleep(0.8)
        bbox = m(c, "JSON.stringify(state.bbox)")
        print("[bbox]", bbox)
        # 点“获取该区域影像并解译”
        m(c, "document.getElementById('btnBboxGee').click()")
        time.sleep(0.8)
        toast = m(c, "(document.querySelector('.toast')||{}).innerText || null")
        print("[toast]", toast)
        c.shot(str(OUT / "fix_gee_guard.png"))

        # 2) 成果中心：变化行 T1→T2
        c.goto(BASE + "/results.html")
        time.sleep(3.0)
        rows = m(c, "Array.from(document.querySelectorAll('tbody tr')).slice(0,4).map(r=>r.innerText.replace(/\\s+/g,' '))")
        print("[成果行]")
        for r in (rows or []):
            print("   ", r)
        c.shot(str(OUT / "fix_results.png"))

        # 3) 分析页：熵图尺寸
        c.goto(BASE + "/analysis.html")
        time.sleep(4.0)
        uimg = m(c, """(()=>{const i=document.getElementById('uImg');
          if(!i) return null; const b=i.getBoundingClientRect();
          return {cw:Math.round(b.width), ch:Math.round(b.height), complete:i.complete};})()""")
        print("[熵图]", uimg)
        c.shot(str(OUT / "fix_analysis.png"))

        # 4) 精度核验：加权OA KPI 存在
        c.goto(BASE + "/check.html")
        time.sleep(3.5)
        kpi = m(c, """(()=>({hasW: !!document.getElementById('rOaW'),
          wText: (document.getElementById('rOaW')||{}).textContent,
          oaText: (document.getElementById('rOa')||{}).textContent}))()""")
        print("[精度KPI]", kpi)
        c.shot(str(OUT / "fix_check.png"))
    finally:
        c.close()


if __name__ == "__main__":
    main()
