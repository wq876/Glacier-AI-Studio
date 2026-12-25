# -*- coding: utf-8 -*-
"""截图 GEE 卡片完整区域（年份/月份/查询按钮）。"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_test import CDP, BASE
OUT = Path(__file__).resolve().parents[1] / "data" / "_review"
c = CDP(); c.launch("about:blank")
try:
    c.goto(BASE + "/workbench.html"); time.sleep(8)
    c.eval("(()=>{const e=document.querySelector('#geeMonth');const sc=document.querySelector('.side-scroll');if(sc)sc.scrollTop=sc.scrollHeight;})()")
    time.sleep(1.0)
    c.shot(str(OUT / "v2_gee_card.png"))
    print("scrollTop:", c.eval("document.querySelector('.side-scroll').scrollTop"))
    print("months visible:", c.eval("""(()=>{const es=[...document.querySelectorAll('.gee-month')];
      return es.filter(e=>{const r=e.getBoundingClientRect();return r.top>50&&r.bottom<800}).length})()"""))
finally:
    c.close()
