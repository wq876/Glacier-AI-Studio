# -*- coding: utf-8 -*-
"""大屏 /api/dashboard 数据来源核对：净变化、面积、焦点成果。"""
import json
import urllib.request

d = json.loads(urllib.request.urlopen("http://127.0.0.1:8011/api/dashboard", timeout=60).read())
print("顶层 keys:", list(d.keys()))
for k in d:
    v = d[k]
    if isinstance(v, (dict, list)):
        s = json.dumps(v, ensure_ascii=False)
        print(f"  {k}: {s[:400]}")
    else:
        print(f"  {k}: {v}")
