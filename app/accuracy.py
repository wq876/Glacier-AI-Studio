# -*- coding: utf-8 -*-
"""精度核验：分层随机抽样 + 目视判读 + 精度指标。

为什么需要：平台此前只能引用论文 mIoU，无法回答"这一景成果准不准"。
这里用最轻的做法补上：
1. 从分类图按**预测类别分层**随机抽样（表碛面积小，等比例抽样会抽不到，必须分层）
2. 每个样本生成"影像真彩色 | 预测分类"并排小图，人工判读真值
3. 累计算总体精度 OA、各类生产者/用户精度、Kappa

抽样可复现：固定 seed 记录在结果里；样本点索引可回溯到 (row, col)。
"""
from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path

import numpy as np
import rasterio

from .ml import config as C

CLASS_CN = {0: "背景", 1: "裸冰", 2: "表碛"}
PATCH = 128          # 样本窗口边长（原图像素）
ZOOM = 2.5           # 显示放大倍数
IMG_BANDS = (3, 2, 1)  # 真彩色 B4/B3/B2（8 波段源；16 波段走 SRC_IDX16 映射）


def _real_color_bands(src):
    """真彩色三个波段的 1-based 索引（兼容 8 波段 profile 与 16 波段源）。"""
    if src.count == C.IN_CHANNELS:
        return IMG_BANDS
    idx16 = [i + 1 for i in C.SRC_IDX16]
    # SRC_IDX16 前三位即 B2/B3/B4 → 真彩色取反序
    return (idx16[2], idx16[1], idx16[0])


def _stretch(arr):
    """逐波段 2/98 分位拉伸到 0-255。"""
    out = np.zeros(arr.shape, dtype=np.uint8)
    for i in range(arr.shape[0]):
        v = arr[i]
        valid = v[np.isfinite(v) & (v > 0)]
        if valid.size < 20:
            continue
        lo, hi = np.percentile(valid, [2, 98])
        if hi <= lo:
            hi = lo + 1
        out[i] = np.clip((v - lo) / (hi - lo) * 255, 0, 255).astype(np.uint8)
    return out


def sample_points(class_tif, n_per_class=20, seed=42):
    """分层随机抽样。

    返回 [{idx, row, col, pred}]，只取有效像元（非 255 的 0/1/2）。
    表碛通常只占很小面积，等比例抽样几乎抽不到 → 按预测类别分层。
    """
    with rasterio.open(str(class_tif)) as src:
        arr = src.read(1)
    H, W = arr.shape
    half = PATCH // 2
    rng = np.random.default_rng(int(seed))
    out = []
    for cls in (1, 2, 0):          # 冰川两类为主，背景少量（判"误检"用）
        n = n_per_class if cls != 0 else max(3, n_per_class // 3)
        rows, cols = np.nonzero(arr == cls)
        if rows.size == 0:
            continue
        # 排除距影像边缘不足半个窗口的点：否则样本图一半是黑色填充，
        # 人工判读时无法看清上下文（边缘像素本身也不是核验重点）
        inner = (rows >= half) & (rows < H - half) & (cols >= half) & (cols < W - half)
        rows, cols = rows[inner], cols[inner]
        if rows.size == 0:
            continue
        k = min(n, rows.size)
        pick = rng.choice(rows.size, size=k, replace=False)
        for pi in pick:
            out.append({"row": int(rows[pi]), "col": int(cols[pi]), "pred": int(cls)})
    # 打乱顺序，避免连续标同类（人工判读容易形成惯性）
    rng.shuffle(out)
    for i, s in enumerate(out):
        s["idx"] = i
    return out


def render_sample(class_tif, imagery_path, row, col, patch=PATCH, zoom=ZOOM):
    """生成并排小图：左=影像真彩色，右=预测分类色块。返回 PNG bytes。"""
    from PIL import Image, ImageDraw

    half = patch // 2
    with rasterio.open(str(class_tif)) as cs:
        r0 = max(0, row - half); c0 = max(0, col - half)
        win = rasterio.windows.Window(c0, r0, patch, patch)
        pred = cs.read(1, window=win, boundless=True, fill_value=255)
        crs = cs.crs
        t = rasterio.windows.transform(win, cs.transform)

    # 影像真彩色（同一地理窗口）
    rgb = np.zeros((3, patch, patch), dtype=np.float32)
    try:
        with rasterio.open(str(imagery_path)) as isrc:
            from rasterio.warp import reproject, Resampling
            bands = _real_color_bands(isrc)
            dst = np.zeros((3, patch, patch), dtype=np.float32)
            for i, b in enumerate(bands):
                reproject(source=rasterio.band(isrc, b), destination=dst[i],
                          src_transform=isrc.transform, src_crs=isrc.crs,
                          dst_transform=t, dst_crs=crs,
                          resampling=Resampling.bilinear)
            rgb = dst
    except Exception:
        pass
    rgb8 = _stretch(rgb) if rgb.any() else np.zeros((3, patch, patch), dtype=np.uint8)

    # 预测着色（背景透明→灰底；无效→暗灰）
    palette = {0: (110, 110, 115), 1: tuple(C.CLASS_COLORS[1][:3]),
               2: tuple(C.CLASS_COLORS[2][:3]), 255: (40, 40, 44)}
    pred_rgb = np.zeros((patch, patch, 3), dtype=np.uint8)
    for k, color in palette.items():
        pred_rgb[pred == k] = color

    left = Image.fromarray(np.transpose(rgb8, (1, 2, 0)), "RGB")
    right = Image.fromarray(pred_rgb, "RGB")
    size = (int(patch * zoom), int(patch * zoom))
    left = left.resize(size, Image.NEAREST)
    right = right.resize(size, Image.NEAREST)

    # 中心十字（标出被判定像素）
    for im in (left, right):
        d = ImageDraw.Draw(im)
        cx, cy = size[0] // 2, size[1] // 2
        d.line([(cx - 10, cy), (cx + 10, cy)], fill=(255, 255, 255), width=1)
        d.line([(cx, cy - 10), (cx, cy + 10)], fill=(255, 255, 255), width=1)

    gap = 6
    canvas = Image.new("RGB", (size[0] * 2 + gap, size[1]), (20, 24, 32))
    canvas.paste(left, (0, 0))
    canvas.paste(right, (size[0] + gap, 0))
    buf = BytesIO()
    canvas.save(buf, format="PNG")
    return buf.getvalue()


def metrics(labels, class_areas=None):
    """按人工标注计算精度指标。

    labels: [{pred, truth}]，truth ∈ {0,1,2}；truth=-1 表示"无法判断"，剔除。
    class_areas: 可选，各类别的图幅面积/像元数（按预测类别 0/1/2 索引），
                 用于计算**面积加权总体精度**（按地图类别分层的估计量）。
    返回 OA（样本口径）、面积加权 OA、Kappa、逐类 PA/UA/样本数 + 混淆矩阵。
    """
    pairs = [(int(x["pred"]), int(x["truth"])) for x in labels if int(x.get("truth", -1)) >= 0]
    if not pairs:
        return {"n": 0, "oa": None, "kappa": None, "oa_weighted": None,
                "class_weights": None, "per_class": {}, "matrix": []}
    classes = [0, 1, 2]
    mat = np.zeros((3, 3), dtype=int)       # [truth][pred]
    for p, t in pairs:
        if t in classes and p in classes:
            mat[t, p] += 1
    n = int(mat.sum())
    oa = float(np.trace(mat) / n) if n else None
    # Kappa
    row = mat.sum(axis=1) / n if n else np.zeros(3)
    colm = mat.sum(axis=0) / n if n else np.zeros(3)
    pe = float((row * colm).sum())
    kappa = float((oa - pe) / (1 - pe)) if n and (1 - pe) > 1e-9 else None
    per = {}
    for k in classes:
        tp = int(mat[k, k])
        truth_n = int(mat[k, :].sum())      # 该类真实样本数
        pred_n = int(mat[:, k].sum())       # 该类预测样本数
        per[CLASS_CN[k]] = {
            "n_truth": truth_n,
            "n_pred": pred_n,
            "pa": round(tp / truth_n, 4) if truth_n else None,   # 生产者精度（召回）
            "ua": round(tp / pred_n, 4) if pred_n else None,      # 用户精度（精确率）
        }
    # 面积加权 OA：按"预测类别（地图类别）"分层的估计量：
    #   OA_w = Σ_i W_i · (该类判对数 / 该类样本数)，W_i = A_i / ΣA（仅对有样本的类别归一）
    oa_w, weights = None, None
    if class_areas is not None:
        try:
            areas = np.array([float(class_areas.get(c, class_areas.get(str(c), 0)))
                              for c in classes], dtype=float)
            col_sum = mat.sum(axis=0).astype(float)      # 各类被抽中并已判读的样本数
            idx = [i for i in classes if col_sum[i] > 0 and areas[i] > 0]
            if idx:
                w = np.array([areas[i] for i in idx])
                w = w / w.sum()
                acc_i = np.array([mat[i, i] / col_sum[i] for i in idx])
                oa_w = float((w * acc_i).sum())
                weights = {CLASS_CN[c]: round(float(wj), 4) for c, wj in zip(idx, w)}
        except Exception:
            oa_w, weights = None, None
    return {"n": n, "oa": round(oa, 4) if oa is not None else None,
            "oa_weighted": round(oa_w, 4) if oa_w is not None else None,
            "class_weights": weights,
            "kappa": round(kappa, 4) if kappa is not None else None,
            "per_class": per, "matrix": mat.tolist()}


def save_accuracy(conn, result_id, payload):
    """写入核验结果（同一成果只保留最新一次）。

    不依赖 SQLite 的 JSON 函数（版本差异），meta 用 Python 读改写。
    """
    body = json.dumps(payload, ensure_ascii=False)
    conn.execute("DELETE FROM stat WHERE result_id=? AND metric='accuracy_json'", (result_id,))
    conn.execute(
        "INSERT INTO stat(result_id,metric,value,unit,extra_json) VALUES(?,?,?,?,?)",
        (result_id, "accuracy_json", payload.get("oa") or 0, "ratio", body))
    row = conn.execute("SELECT meta_json FROM result WHERE id=?", (result_id,)).fetchone()
    try:
        meta = json.loads(row["meta_json"]) if row and row["meta_json"] else {}
    except Exception:
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    meta["accuracy"] = payload
    conn.execute("UPDATE result SET meta_json=? WHERE id=?",
                 (json.dumps(meta, ensure_ascii=False), result_id))
    return True
