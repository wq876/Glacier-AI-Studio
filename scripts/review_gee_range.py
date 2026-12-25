# -*- coding: utf-8 -*-
"""验证 date_ranges 过滤：6-8月多段 + system_index 非空。"""
import json
import urllib.request
BASE = "http://127.0.0.1:8011"
p = {
    "start": "2023-06-01", "end": "2026-08-31",
    "bbox": [80.05, 42.13, 80.10, 42.18], "cloud_max": 30, "limit": 10,
    "date_ranges": [["YYYY-06-01", "YYYY-08-31"]],  # 模拟前端占位（查询侧用绝对年份）
}
p["date_ranges"] = [["2023-06-01", "2023-08-31"], ["2024-06-01", "2024-08-31"],
                    ["2025-06-01", "2025-08-31"], ["2026-06-01", "2026-08-31"]]
req = urllib.request.Request(BASE + "/api/gee/search", data=json.dumps(p).encode(),
                             headers={"Content-Type": "application/json"})
try:
    d = json.loads(urllib.request.urlopen(req, timeout=300).read())
    print("total:", d.get("total"), "returned:", d.get("returned"))
    for it in (d.get("items") or [])[:6]:
        print("  ", it.get("date"), "sysidx:", it.get("system_index"))
except Exception as e:
    print("失败:", type(e).__name__, str(e)[:200])
