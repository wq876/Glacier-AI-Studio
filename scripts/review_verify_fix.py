# -*- coding: utf-8 -*-
"""验收修复：加权 OA 数学 + 报告 PDF 文本层。"""
import io
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# --- 1) 面积加权 OA 数学自检 ---
from app import accuracy as ACC

# 构造一个已知混淆：预测=类别，抽样不均（背景少）
labels = []
# 裸冰(1)：10 个，8 对 2 错成表碛
for _ in range(8):
    labels.append({"pred": 1, "truth": 1})
for _ in range(2):
    labels.append({"pred": 1, "truth": 2})
# 表碛(2)：9 个，7 对 2 错成裸冰
for _ in range(7):
    labels.append({"pred": 2, "truth": 2})
for _ in range(2):
    labels.append({"pred": 2, "truth": 1})
# 背景(0)：3 个，2 对 1 错成裸冰
for _ in range(2):
    labels.append({"pred": 0, "truth": 0})
for _ in range(1):
    labels.append({"pred": 0, "truth": 1})

m0 = ACC.metrics(labels)
m1 = ACC.metrics(labels, class_areas={0: 50000, 1: 70000, 2: 18000})
print("样本口径 OA:", m0["oa"], "加权 OA:", m1["oa_weighted"], "权重:", m1["class_weights"])
assert m0["oa_weighted"] is None, "无面积时不应有加权OA"
assert 0 <= m1["oa_weighted"] <= 1, "加权OA应在[0,1]"
w = m1["class_weights"]
assert abs(sum(w.values()) - 1.0) < 1e-3, f"权重和应≈1: {w}"
# 手算校验：各类判对率 * 权重
acc0 = 2 / 3; acc1 = 8 / 10; acc2 = 7 / 9
expect = w["背景"] * acc0 + w["裸冰"] * acc1 + w["表碛"] * acc2
print("手算加权:", round(expect, 4))
assert abs(expect - m1["oa_weighted"]) < 1e-3, "加权OA与手算不符"
print("✅ 加权 OA 数学自检通过")

# --- 2) 报告 PDF 文本层 ---
raw = urllib.request.urlopen("http://127.0.0.1:8011/api/results/993031/report.pdf", timeout=180).read()
import pypdf
rd = pypdf.PdfReader(io.BytesIO(raw))
t1 = (rd.pages[0].extract_text() or "").strip()
print(f"✅ 报告 PDF: {len(rd.pages)} 页, {len(raw)}B, 第1页文本 {len(t1)} 字")
assert len(t1) > 50, "第1页应有可选文本"
assert "冰川表碛" in t1, "第1页应含标题文本"
# 末页局限文案应提到熵
tl = (rd.pages[-1].extract_text() or "")
assert "熵" in tl, "末页局限应更新为提到不确定性熵"
print("✅ 报告文本层 + 局限文案验证通过")
