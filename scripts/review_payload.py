# -*- coding: utf-8 -*-
"""验证：小多边形任务 payload 是否含 polygon；面积显示格式。"""
import sys
import time
import json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_test import CDP, BASE

c = CDP(); c.launch("about:blank")
try:
    c.goto(BASE + "/workbench.html"); time.sleep(6)
    # 选影像 #9（约 5km 范围）
    c.eval("(()=>{const s=document.getElementById('imagerySelect');s.value='9';s.dispatchEvent(new Event('change'));})()")
    time.sleep(2.0)
    # 用影像范围内的小多边形
    c.eval("""(()=>{state.polygon={type:'Polygon',coordinates:[[
      [80.055,42.135],[80.095,42.136],[80.092,42.177],[80.057,42.175],[80.055,42.135]]]};
      state.bbox=[80.055,42.135,80.095,42.177];
      updateBboxInfo(state.bbox); renderPolyPreview(true);})()""")
    time.sleep(0.5)
    print("[面积]", c.eval("document.getElementById('bboxText').innerText").replace("\n", " / "))
    # 拦截任务 payload
    c.eval("""window.__p=null;
      window.fetch=function(u,o){
        if(u==='/api/tasks'&&o&&o.body){
          window.__p=JSON.parse(o.body);
          return new Promise(()=>{});
        }
        return Promise.reject(new Error('review_payload: 非任务请求已阻止'));
      };""")
    c.eval("document.getElementById('btnRun').click()")
    time.sleep(2.0)
    p = c.eval("window.__p")
    print("[任务payload]", json.dumps(p, ensure_ascii=False) if p else None)
    print("[含polygon]", bool(p and p.get('polygon')))
finally:
    c.close()
