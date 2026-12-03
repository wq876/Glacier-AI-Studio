# -*- coding: utf-8 -*-
"""两期分类栅格的变化检测：像元转移矩阵 + 真实面积 + 变化图。

类别：0=背景 1=裸冰 2=表碛
转移编码（变化图值） = t1 * 3 + t2：
  0=背景→背景 1=背景→裸冰 2=背景→表碛
  3=裸冰→背景 4=裸冰→裸冰(稳定裸冰) 5=裸冰→表碛
  6=表碛→背景 7=表碛→裸冰 8=表碛→表碛(稳定表碛)
面积用纬度带球面积分（与 area_stats 同口径），保证与成果统计自洽。
"""
import os
from pathlib import Path

import numpy as np
import rasterio

CLS_NAME = {0: "背景", 1: "裸冰", 2: "表碛"}

# 编码 → 语义
CHANGE_LABEL = {
    0: "背景→背景", 1: "背景→裸冰", 2: "背景→表碛",
    3: "裸冰→背景", 4: "裸冰稳定", 5: "裸冰→表碛",
    6: "表碛→背景", 7: "表碛→裸冰", 8: "表碛稳定",
}


def detect_change(t1_tif, t2_tif, out_tif=None):
    """两期变化检测。几何不一致时以 T1 为基准用最近邻对齐 T2（保证分块下载
    差 1–2 像素时仍能逐像元对比）。

    返回 dict：matrix(3×3 面积), pixel_counts(3×3), areas, change_map 路径。
    """
    from rasterio.warp import reproject, Resampling
    from .stats.area import row_pixel_area_m2
    with rasterio.open(t1_tif) as s1, rasterio.open(t2_tif) as s2:
        a1 = s1.read(1)
        profile = s1.profile.copy()
        row_area_km2 = row_pixel_area_m2(s1) / 1e6   # (H,) 每行像元面积，统一口径
        geom_same = ((s1.width, s1.height) == (s2.width, s2.height)
                     and s1.transform == s2.transform)
        if geom_same:
            a2 = s2.read(1)
        else:
            # 以 T1 网格为基准重采样 T2（分类图必须最近邻，避免产生中间类别）
            # T2 覆盖范围外显式置 255（无效），防止被误当"背景"产生假转移
            a2 = np.full_like(a1, 255)
            reproject(
                source=rasterio.band(s2, 1), destination=a2,
                src_transform=s2.transform, src_crs=s2.crs,
                dst_transform=s1.transform, dst_crs=s1.crs,
                resampling=Resampling.nearest, dst_nodata=255,
            )

    # 只统计两期都有效的像元：值域 0/1/2 合法，255 与任何异常值均排除
    valid = (a1 <= 2) & (a2 <= 2)
    a1c = np.clip(a1, 0, 2)
    a2c = np.clip(a2, 0, 2)

    # 3×3 转移矩阵：bincount 一次算完（避免 9 次全图布尔掩膜）
    bucket = np.where(valid, a1c.astype(np.int16) * 3 + a2c.astype(np.int16), 9)
    counts = np.bincount(bucket.ravel(), minlength=10)[:9].reshape(3, 3).astype(int)
    area_rows = np.repeat(row_area_km2, a1.shape[1])
    matrix = np.bincount(bucket.ravel(), weights=area_rows,
                         minlength=10)[:9].reshape(3, 3)

    # 变化图：t1*3+t2，无效区 255
    code = np.full(a1.shape, 255, dtype=np.uint8)
    code[valid] = (a1c[valid] * 3 + a2c[valid]).astype(np.uint8)
    if out_tif:
        profile.update(dtype="uint8", count=1, nodata=255, compress="lzw")
        # 原子写：避免变化瓦片端读到半写文件
        tmp = Path(str(out_tif) + ".part")
        try:
            with rasterio.open(tmp, "w", **profile) as dst:
                dst.write(code, 1)
            os.replace(tmp, out_tif)
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass
            raise

    # 关键指标
    glacier_t1 = matrix[1:3, :].sum()
    glacier_t2 = matrix[:, 1:3].sum()
    debris_t1 = matrix[2, :].sum()
    debris_t2 = matrix[:, 2].sum()
    ice_t1 = matrix[1, :].sum()
    ice_t2 = matrix[:, 1].sum()

    # 面积守恒校验：行和 == t1 各类面积；列和 == t2 各类面积
    row_sum = matrix.sum(axis=1)
    col_sum = matrix.sum(axis=0)
    result = {
        "matrix": matrix.round(5).tolist(),
        "matrix_labels": [[f"{CLS_NAME[i]}→{CLS_NAME[j]}" for j in range(3)] for i in range(3)],
        "pixel_counts": counts.tolist(),
        "change_labels": CHANGE_LABEL,
        "areas": {
            "glacier_t1_km2": round(glacier_t1, 5),
            "glacier_t2_km2": round(glacier_t2, 5),
            "glacier_net_km2": round(matrix[:, 1:3].sum() - matrix[1:3, :].sum(), 5),
            "ice_t1_km2": round(ice_t1, 5),
            "ice_t2_km2": round(ice_t2, 5),
            "debris_t1_km2": round(debris_t1, 5),
            "debris_t2_km2": round(debris_t2, 5),
            "debris_net_km2": round(debris_t2 - debris_t1, 5),
            "ice_to_debris_km2": round(matrix[1, 2], 5),
            "debris_to_ice_km2": round(matrix[2, 1], 5),
            "stable_ice_km2": round(matrix[1, 1], 5),
            "stable_debris_km2": round(matrix[2, 2], 5),
        },
        "valid_pixels": int(valid.sum()),
        "geometry_aligned": bool(not geom_same),
        "row_sum_km2": row_sum.round(5).tolist(),
        "col_sum_km2": col_sum.round(5).tolist(),
        "change_map": str(out_tif) if out_tif else None,
    }
    return result
