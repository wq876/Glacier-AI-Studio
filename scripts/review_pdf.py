# -*- coding: utf-8 -*-
"""报告 PDF 文本可读性 + 大屏净变化来源。"""
import io
import json
import urllib.request
import pypdf

BASE = "http://127.0.0.1:8011"
raw = urllib.request.urlopen(BASE + "/api/results/993031/report.pdf", timeout=120).read()
rd = pypdf.PdfReader(io.BytesIO(raw))
print("PDF 页数:", len(rd.pages))
for i, pg in enumerate(rd.pages[:3]):
    t = pg.extract_text() or ""
    print(f"--- 第 {i+1} 页前 200 字 ---")
    print(t[:200].replace("\n", " / "))
