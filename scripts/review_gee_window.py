# -*- coding: utf-8 -*-
"""验证 GEE 查询：跨年时间窗（2023-2026 年 6-8 月）能否返回影像。"""
import json
import urllib.request

BASE = "http://127.0.0.1:8011"
payload = {
    "start": "2023-06-01", "end": "2026-08-31",
    "bbox": [80.05, 42.13, 80.10, 42.18], "cloud_max": 30, "limit": 10,
}
req = urllib.request.Request(BASE + "/api/gee/search",
                             data=json.dumps(payload).encode("utf-8"),
                             headers={"Content-Type": "application/json"})
try:
    r = json.loads(urllib.request.urlopen(req, timeout=300).read())
    print("ok:", r.get("ok"), "total:", r.get("total"), "returned:", r.get("returned"),
          "period:", r.get("period"))
    for it in (r.get("items") or [])[:5]:
        print("  ", it.get("date"), it.get("cloud"), it.get("system_index"))
except Exception as e:
    print("查询失败:", type(e).__name__, str(e)[:200])
