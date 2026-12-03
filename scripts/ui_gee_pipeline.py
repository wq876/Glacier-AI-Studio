import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_test import CDP, wait_val

c = CDP()
try:
    c.launch()
    c.goto("http://127.0.0.1:8011/workbench.html")
    wait_val(c, "!!window.state && !!state.current", lambda v: v, timeout=40)
    time.sleep(9)
    print("当前影像:", c.eval("state.current?.name"))
    print("GEE 状态:", c.eval("document.getElementById('geeBadge').textContent"))
    print("一键按钮可用:", not c.eval("document.getElementById('btnGeeRun').disabled"))
    old = c.eval("state.taskId")
    c.eval("document.getElementById('btnGeeRun').click()")
    tid = wait_val(c, "state.taskId", lambda v: v and v != old, timeout=30, interval=0.5)
    print("新任务:", tid)
    st = wait_val(c, "document.getElementById('taskBadge').textContent",
                  lambda v: v in ("已完成", "失败"), timeout=300, interval=2)
    print("状态:", st)
    print("冰川:", c.eval("document.getElementById('stGlacier').textContent"))
    print("当前影像:", c.eval("state.current?.name"))
    print("errors:", c.eval("JSON.stringify(window.__errs||[])"))
    time.sleep(2)
    c.shot(Path(__file__).resolve().parents[1] / "data" / "_ui_gee_pipeline.png")
    print("截图 data/_ui_gee_pipeline.png")
finally:
    c.close()
