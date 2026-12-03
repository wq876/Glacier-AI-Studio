# -*- coding: utf-8 -*-
"""交付接口实测 v2：变化矩阵、斑块、下载、抽样、成果列表字段。"""
import json
import urllib.request
import urllib.error

BASE = "http://127.0.0.1:8011"


def get(path, raw=False):
    try:
        r = urllib.request.urlopen(BASE + path, timeout=120)
        data = r.read()
        ct = r.headers.get("content-type", "")
        code = r.status
    except urllib.error.HTTPError as e:
        return e.code, "HTTPError: " + e.read().decode("utf-8", "ignore")[:200]
    except Exception as e:
        return -1, f"ERR {e}"
    if raw:
        return code, (len(data), ct)
    try:
        return code, json.loads(data)
    except Exception:
        return code, f"non-json {len(data)}B {ct}"


def show(p, raw=False, n=300):
    code, body = get(p, raw)
    s = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
    print(f"[{code}] {p}\n    {s[:n]}")
    return body


print("### 变化矩阵（task 991906）")
b = show("/api/tasks/991906/change", n=800)
if isinstance(b, dict):
    m = b.get("matrix") or b.get("change_matrix")
    if m:
        try:
            s = sum(sum(row) for row in m)
            print("    矩阵总和像元:", s, "行和:", [sum(r) for r in m],
                  "列和:", [sum(m[i][j] for i in range(len(m))) for j in range(len(m))])
        except Exception as e:
            print("    矩阵解析:", e)

print("\n### 变化斑块（990017）")
b = show("/api/results/990017/patches", n=400)
show("/api/results/990017/patches.geojson", raw=True, n=200)

print("\n### 下载 / 抽样")
show("/api/results/993031/download", raw=True, n=200)
show("/api/results/993031/accuracy/samples?n=20", n=300)

print("\n### 成果列表首行字段")
lst = show("/api/results", n=0)
if isinstance(lst, list) and lst:
    print("    共", len(lst), "条；首条 keys:", list(lst[0].keys()))
    print("    首条:", json.dumps(lst[0], ensure_ascii=False)[:400])
    # 找变化成果那条
    for it in lst:
        if it.get("change_tif") or it.get("is_change"):
            print("    变化条:", json.dumps(it, ensure_ascii=False)[:400])
            break
