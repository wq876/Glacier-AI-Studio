# -*- coding: utf-8 -*-
"""确认报告 PDF 是否整页位图（不可选文字）。"""
import io
import urllib.request
import pypdf

raw = urllib.request.urlopen("http://127.0.0.1:8011/api/results/993031/report.pdf", timeout=120).read()
rd = pypdf.PdfReader(io.BytesIO(raw))
for i, pg in enumerate(rd.pages):
    imgs = list(pg.images)
    txt = (pg.extract_text() or "").strip()
    print(f"第{i+1}页: 图像数={len(imgs)} 文本长度={len(txt)} "
          + (f"图像尺寸={imgs[0].image.size}" if imgs else ""))
