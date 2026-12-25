# -*- coding: utf-8 -*-
"""验证5项改进：多边形保留/面积/字体/时间窗/影像勾选（UI层）。"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_test import CDP, BASE

OUT = Path(__file__).resolve().parents[1] / "data" / "_review"


def main():
    c = CDP()
    c.launch("about:blank")
    try:
        c.goto(BASE + "/workbench.html")
        time.sleep(6)
        # 初始字体
        print("[字体] body:", c.eval("getComputedStyle(document.body).fontSize"))
        print("[时间控件] geeYearEnd:", c.eval("!!document.getElementById('geeYearEnd')"),
              "月份框:", c.eval("document.querySelectorAll('.gee-month').length"))
        # 月份选择 → date_ranges
        c.eval("(()=>{const b=[...document.querySelectorAll('.gee-month')].find(x=>x.value==='6');b.checked=true;b.dispatchEvent(new Event('change'));"
               "const b2=[...document.querySelectorAll('.gee-month')].find(x=>x.value==='8');b2.checked=true;b2.dispatchEvent(new Event('change'));})()")
        print("[时间窗] cond:", c.eval("document.getElementById('geeCond').textContent"))
        print("[date_ranges]", c.eval("JSON.stringify(windowDateRanges(geeTimeWindow()))"))
        # 复位月份，测默认
        c.eval("(()=>{document.querySelectorAll('.gee-month').forEach(x=>x.checked=false);})()")
        print("[默认窗口]", c.eval("JSON.stringify(geeTimeWindow())"))

        # 多边形：使用影像 #9 内部的固定小区域，避免全球视图下的范围在选图后被正确清除
        c.eval("""(()=>{
          state.polygon={type:'Polygon',coordinates:[[
            [80.055,42.135],[80.095,42.136],[80.092,42.177],
            [80.057,42.175],[80.055,42.135]
          ]]};
          state.bbox=[80.055,42.135,80.095,42.177];
          state.polyPoints=state.polygon.coordinates[0].slice(0,-1);
          updateBboxInfo(state.bbox); renderPolyPreview(true);
        })()""")
        time.sleep(0.6)
        print("[多边形] 已建:", c.eval("!!state.polygon"), "顶点:", c.eval("state.polygon?state.polygon.coordinates[0].length:0"))
        print("[面积]", c.eval("document.getElementById('bboxText').innerText").replace("\n", " / "))

        # 选影像（imagery #9）→ 多边形应保留
        c.eval("(()=>{const s=document.getElementById('imagerySelect');s.value='9';s.dispatchEvent(new Event('change'));})()")
        time.sleep(3.0)
        print("[选影像后] polygon:", c.eval("!!state.polygon"), "current:", c.eval("state.current&&state.current.id"))
        print("[面积(选后)]", c.eval("document.getElementById('bboxText').innerText").replace("\n", " / "))

        # 提交 payload 检查（拦截 fetch 记录）
        c.eval("""window.__payload=null;
          window.fetch=function(u,o){
            if(u==='/api/tasks'&&o&&o.body){
              window.__payload=JSON.parse(o.body);
              return new Promise(()=>{});
            }
            return Promise.reject(new Error('review_v2: 非任务请求已阻止'));
          };""")
        c.eval("document.getElementById('btnRun').click()")
        time.sleep(1.5)
        p = c.eval("window.__payload")
        print("[任务payload]", json.dumps(p, ensure_ascii=False)[:300] if p else None)
        c.shot(str(OUT / "v2_workbench.png"))
    finally:
        c.close()


import json
if __name__ == "__main__":
    main()
