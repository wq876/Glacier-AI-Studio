# -*- coding: utf-8 -*-
"""CDP 实测 GEE 查询 UI。"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_test import CDP, wait_val

c = CDP()
try:
    c.launch()
    c.goto("http://127.0.0.1:8011/workbench.html")
    wait_val(c, "!!window.state && !!state.current", lambda v: v, timeout=40)
    time.sleep(2)
    # 选波密县（境内，有影像）
    c.eval("const i=document.getElementById('regionInput'); i.value='波密'; i.dispatchEvent(new Event('input'))")
    time.sleep(2.5)
    c.eval("document.querySelector('#regionSuggest .sg-item').click()")
    time.sleep(3)
    print("行政区:", c.eval("document.getElementById('regionPicked').innerText.split('\\n')[0]"))
    print("GEE 徽标:", c.eval("document.getElementById('geeBadge').textContent"))
    print("按钮禁用:", c.eval("document.getElementById('btnGeeSearch').disabled"))
    # 点查询
    c.eval("document.getElementById('btnGeeSearch').click()")
    print("→ 查询已发起，等待结果（最多 90 秒）")
    r = wait_val(c, "document.getElementById('geeList').innerText",
                 lambda v: v and ('共 ' in v or '无可用' in v or '错误' in v or '失败' in v or '异常' in v or 'ERROR' in v),
                 timeout=90, interval=2)
    print("结果文本:", (r or '')[:500])
    c.shot(Path(__file__).resolve().parents[1] / "data" / "_ui_gee.png")
    print("截图: data/_ui_gee.png")
finally:
    c.close()
