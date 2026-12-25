# -*- coding: utf-8 -*-
"""端到端验证：小多边形 → 本地任务 → 结果tif区外为255（不规则），面积只算区内。"""
import sys
import time
import json
import os
import urllib.request
import numpy as np
import rasterio
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_test import CDP, BASE

OUT = Path(__file__).resolve().parents[1] / "data"
if os.environ.get("GLACIER_ALLOW_DB_WRITE") != "1":
    print("该脚本会创建真实任务和成果。确认写入本地演示库后，"
          "设置 GLACIER_ALLOW_DB_WRITE=1 再运行。")
    raise SystemExit(0)
# 用影像 #9 范围内的小多边形（避开全背景）
POLY = [[80.055, 42.135], [80.095, 42.136], [80.092, 42.177], [80.057, 42.175], [80.055, 42.135]]

c = CDP(); c.launch("about:blank")
try:
    c.goto(BASE + "/workbench.html"); time.sleep(6)
    c.eval("(()=>{const s=document.getElementById('imagerySelect');s.value='9';s.dispatchEvent(new Event('change'));})()")
    time.sleep(2.0)
    c.eval("(()=>{state.polygon={type:'Polygon',coordinates:[[" +
           ",".join(f"[{x},{y}]" for x, y in POLY) + "]]};" +
           "state.bbox=[80.055,42.135,80.095,42.177];updateBboxInfo(state.bbox);renderPolyPreview(true);})()")
    time.sleep(0.5)
    # 提交任务
    c.eval("document.getElementById('btnRun').click()")
    time.sleep(2.0)
    tid = c.eval("state.taskId")
    print("task_id:", tid)
finally:
    c.close()

if not tid:
    print("任务未提交"); raise SystemExit(1)

# 等任务完成
for _ in range(90):
    t = json.loads(urllib.request.urlopen(f"{BASE}/api/tasks/{tid}", timeout=30).read())
    if t.get("status") in ("succeeded", "failed"):
        break
    time.sleep(1)
print("status:", t.get("status"), "stage:", t.get("stage"))
if t.get("status") != "succeeded":
    print("error:", t.get("error_msg")); raise SystemExit(1)

# 检查结果栅格：255 占比（区外），1/2 只在区内
res = json.loads(urllib.request.urlopen(f"{BASE}/api/tasks/{tid}/result", timeout=30).read())
path = OUT / "results" / f"task_{tid}_class.tif"
if not path.exists():
    # 从 result API 找路径
    path = Path(res.get("class_tif") or "")
print("result tif:", path, "exists:", path.exists())
if path.exists():
    with rasterio.open(path) as ds:
        arr = ds.read(1)
    vals, cnts = np.unique(arr, return_counts=True)
    dist = {int(v): int(n) for v, n in zip(vals, cnts)}
    total = arr.size
    print("像元分布:", dist, "总:", total)
    print("255(区外)占比: %.1f%%" % (dist.get(255, 0) / total * 100))
    # 检查所有非255像元是否落在多边形内（用 shapely）
    from shapely.geometry import shape, Point
    from shapely import vectorized
    poly = shape({"type": "Polygon", "coordinates": [POLY]})
    ys, xs = np.nonzero(arr != 255)
    lon = ds.bounds.left + (xs + 0.5) * ds.res[0]
    lat = ds.bounds.top - (ys + 0.5) * ds.res[1]
    inside = vectorized.contains(poly, lon, lat)
    print("区内有效像元:", int(inside.sum()), "区外漏出:", int((~inside).sum()))
