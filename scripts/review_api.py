# -*- coding: utf-8 -*-
"""关键交付接口实测：状态码 + 摘要（用户视角能否拿到东西）。"""
import json
import urllib.request
import urllib.error
import io

BASE = "http://127.0.0.1:8011"


def get(path, raw=False):
    url = BASE + path
    try:
        r = urllib.request.urlopen(url, timeout=120)
        data = r.read()
        ct = r.headers.get("content-type", "")
        code = r.status
    except urllib.error.HTTPError as e:
        return e.code, f"HTTPError {e.code}: {e.read()[:200]}"
    except Exception as e:
        return -1, f"ERR {e}"
    if raw:
        return code, (len(data), ct)
    try:
        return code, json.loads(data)
    except Exception:
        return code, f"non-json {len(data)}B {ct}"


def brief(obj, n=260):
    s = json.dumps(obj, ensure_ascii=False) if not isinstance(obj, str) else obj
    return s[:n]


tests = [
    ("/api/results/993031", False),
    ("/api/results/993031/uncertainty", False),
    ("/api/results/993031/distribution?kind=elevation&bins=20", False),
    ("/api/results/993031/zonal?kind=elevation&step=100", False),
    ("/api/results/993031/patches", False),
    ("/api/results/990017/change", False),
    ("/api/validate/accuracy?result_id=993031", False),
    ("/api/validate/inventory", False),
    ("/api/results/993031/report.pdf", True),
]
for p, raw in tests:
    code, body = get(p, raw)
    print(f"[{code}] {p}\n    {brief(body)}")

# PDF 页数
try:
    import pypdf
    r = urllib.request.urlopen(BASE + "/api/results/993031/report.pdf", timeout=120)
    data = r.read()
    rd = pypdf.PdfReader(io.BytesIO(data))
    print(f"\nPDF: {len(data)}B, {len(rd.pages)} 页")
except Exception as e:
    print("\nPDF 页数检查失败:", e)
