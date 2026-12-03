# -*- coding: utf-8 -*-
"""预测不确定性：三类概率的归一化熵。

U(x) = H(x) / log(3)，H(x) = -Σ p_i log p_i

必须守住的口径（界面与报告都要写）：
- 熵**不是**分类错误概率，也不是经过验证的精度；
- 高熵只表示"模型在三个类别间摇摆"，通常出现在类别边界、混合像元、薄雪覆盖处；
- 因此它适合用来定位需要人工复核的区域，不能用来宣称"模型可信度 90%"。

概率栅格由推理阶段写出（uint8，值 = round(p*255)，3 波段），
不做 TTA 三份预测的一致性——那是另一个未验证的代理指标，存储成本却是 3 倍。
"""
from __future__ import annotations

import numpy as np
import rasterio

LOG3 = float(np.log(3.0))
HIGH_THR = 0.7          # 高不确定阈值（探索性设定，界面注明）


def entropy_normalized(probs):
    """probs: (3,H,W) 概率（和为 1）。返回 (H,W) 的 U ∈ [0,1]。"""
    p = np.asarray(probs, dtype=np.float64)
    p = np.clip(p, 1e-12, 1.0)
    p = p / p.sum(axis=0, keepdims=True)
    h = -(p * np.log(p)).sum(axis=0)
    return (h / LOG3).astype(np.float32)


def high_uncertain_ratio(u, thr=HIGH_THR):
    """高不确定性像元占比（U >= thr）。"""
    a = np.asarray(u)
    if a.size == 0:
        return 0.0
    return float((a >= thr).mean())


def prob_path_for(task_id):
    from pathlib import Path
    return Path(__file__).resolve().parents[1] / "data" / "results" / f"task_{task_id}_prob.tif"


def load_u(prob_tif):
    """读取概率栅格并算 U（已按 255 归一化）。"""
    with rasterio.open(str(prob_tif)) as src:
        arr = src.read().astype(np.float32) / 255.0
    return entropy_normalized(arr)


def stats(prob_tif, class_tif=None, thr=HIGH_THR):
    """不确定性统计：整体均值、高分位、高不确定占比、分类别平均熵。

    分类别平均熵只统计该类的**预测像元**（pred == k），回答
    "模型在本类被判出的区域上有多犹豫"。
    """
    with rasterio.open(str(prob_tif)) as src:
        arr = src.read().astype(np.float32) / 255.0
    u = entropy_normalized(arr)
    out = {
        "mean_entropy": round(float(u.mean()), 4),
        "p95_entropy": round(float(np.percentile(u, 95)), 4),
        "max_entropy": round(float(u.max()), 4),
        "high_thr": thr,
        "high_ratio": round(high_uncertain_ratio(u, thr), 4),
        "pixels": int(u.size),
        "method": "normalized_shannon_entropy(H/log3)",
        "note": "熵高表示模型在类别间摇摆，不等于分类错误率；用于定位复核区。",
    }
    if class_tif:
        with rasterio.open(str(class_tif)) as cs:
            pred = cs.read(1)
        by = {}
        for k, name in ((0, "背景"), (1, "裸冰"), (2, "表碛")):
            m = pred == k
            if m.any():
                by[name] = {"mean_entropy": round(float(u[m].mean()), 4),
                            "pixels": int(m.sum())}
        out["by_class"] = by
    return out


def render_u_rgba(prob_tif, bounds_deg, shape=(256, 256)):
    """渲染熵瓦片（蓝→黄→红），供地图/缩略图使用。"""
    from rasterio.warp import transform_bounds
    from rasterio.windows import from_bounds

    with rasterio.open(str(prob_tif)) as src:
        w, s, e, n = bounds_deg
        b = transform_bounds("EPSG:4326", src.crs, w, s, e, n)
        win = from_bounds(*b, transform=src.transform)
        arr = src.read(window=win, out_shape=(3, shape[0], shape[1]),
                       boundless=True, fill_value=0).astype(np.float32) / 255.0
    u = entropy_normalized(arr)
    rgba = _colorize(u)
    return rgba


def _colorize(u):
    """把 U∈[0,1] 映射到 RGBA（低=青蓝，高=红）。"""
    u = np.clip(u, 0.0, 1.0)
    r = np.clip(1.5 * u, 0, 1) * 255
    g = np.clip(1.6 - 2.2 * u, 0, 1) * 255
    b = np.clip(1.0 - 1.6 * u, 0, 1) * 255
    a = np.full_like(u, 215.0)
    return np.stack([r, g, b, a], axis=-1).astype(np.uint8)


def thumb_png(prob_tif, max_side=520):
    """整幅熵缩略图（PNG bytes），供分析页展示而不必起瓦片。"""
    from io import BytesIO

    from PIL import Image
    with rasterio.open(str(prob_tif)) as src:
        H, W = src.height, src.width
        scale = min(1.0, max_side / max(H, W))
        out_h, out_w = max(16, int(H * scale)), max(16, int(W * scale))
        arr = src.read(out_shape=(3, out_h, out_w)).astype(np.float32) / 255.0
    u = entropy_normalized(arr)
    rgba = _colorize(u)
    buf = BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, format="PNG")
    return buf.getvalue()
