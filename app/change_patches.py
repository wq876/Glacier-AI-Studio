# -*- coding: utf-8 -*-
"""变化斑块提取：把"类别转换"连通域化，输出可定位、可导出的斑块清单。

为什么需要：转移矩阵回答"多少面积变了"，斑块回答"具体哪一块变了、多大、在哪"。
面积口径与转移矩阵完全一致——都走 `stats.area.row_pixel_area_m2`，
因此两者必须能对账（测试里逐类型比到 1% 以内）。

局限（必须向使用者说明）：类别转换 ≠ 证实的物理变化。背景↔冰川尤其受
分类边界抖动、配准误差、季节积雪影响，不能直接解释为消融或前进。
"""
from __future__ import annotations

import numpy as np
import rasterio
from rasterio.features import shapes
from scipy import ndimage as ndi

from .stats.area import row_pixel_area_m2

CHANGE_LABEL = {
    1: "背景→裸冰", 2: "背景→表碛", 3: "裸冰→背景",
    5: "裸冰→表碛", 6: "表碛→背景", 7: "表碛→裸冰",
}
# 0/4/8 是"稳定类"（背景稳定/裸冰稳定/表碛稳定），不构成变化斑块
STABLE_CODES = (0, 4, 8)
CHANGE_CODES = tuple(CHANGE_LABEL.keys())

# 斑块类型的语义分组（用于列表分组与颜色）
GROUP = {
    1: "gain_ice", 5: "debris_gain", 2: "debris_gain",
    7: "debris_loss", 3: "ice_loss", 6: "ice_loss",
}


def pixel_area_m2(tif_path, row=0, col=0):
    """单像元面积（m²），供对账使用。"""
    with rasterio.open(str(tif_path)) as src:
        return float(row_pixel_area_m2(src)[row])


def extract_patches(change_tif, min_pixels=9, max_patches=2000):
    """提取变化斑块。

    min_pixels: 最小制图单元（像元数）。10m 下 9 像元 ≈ 0.01 km²；
                小于此的斑块作为噪声剔除，但其面积仍计入 all_type_area_km2，
                以便与转移矩阵对账。
    max_patches: 上限保护（避免超大影像产生数万个多边形拖慢接口）。

    返回:
      patches: [{code, label, group, area_km2, pixel_count, centroid:[lon,lat], bbox}]
      by_type: {label: 保留斑块面积合计}
      all_type_area_km2: {code: 全部面积（含剔除）}  ← 与矩阵对账用
      excluded_pixels: 被 MMU 剔除的像元总数
    """
    with rasterio.open(str(change_tif)) as src:
        arr = src.read(1)
        row_area = row_pixel_area_m2(src)      # m²/像元，逐行
        transform, crs = src.transform, src.crs
        nodata = src.nodata
    if nodata is not None:
        arr = np.where(arr == nodata, 255, arr)
    H, W = arr.shape
    unit_m2 = row_area[:, None]                # 广播用

    patches, by_type, all_type = [], {}, {}
    excluded = 0
    st = np.ones((3, 3), dtype=bool)           # 8 邻域

    # 面积汇总覆盖全部 9 个 code（含稳定类），否则无法与转移矩阵逐格对账；
    # 但只有变化类（1/2/3/5/6/7）才提取斑块
    for code in range(9):
        mask = arr == code
        if not mask.any():
            continue
        all_type[code] = round(float((unit_m2 * mask).sum() / 1e6), 6)
        if code in STABLE_CODES:
            continue
        lab, n = ndi.label(mask, structure=st)
        kept_area = 0.0
        for i in range(1, n + 1):
            comp = lab == i
            px = int(comp.sum())
            if px < min_pixels:
                excluded += px
                continue
            area = float((unit_m2 * comp).sum() / 1e6)
            kept_area += area
            rr, cc = np.nonzero(comp)
            r0, r1, c0, c1 = int(rr.min()), int(rr.max()), int(cc.min()), int(cc.max())
            cr, cc_ = float(rr.mean()), float(cc.mean())
            lon, lat = transform * (cc_ + 0.5, cr + 0.5)
            # 外接框（经纬度或投影坐标由 crs 决定，前端只用于飞行定位）
            x0, y0 = transform * (c0, r1 + 1)
            x1, y1 = transform * (c1 + 1, r0)
            patches.append({
                "code": code, "label": CHANGE_LABEL[code], "group": GROUP[code],
                "area_km2": round(area, 6), "pixel_count": px,
                "centroid": [round(float(lon), 6), round(float(lat), 6)],
                "bbox": [float(x0), float(y0), float(x1), float(y1)],
                "row": int(cr), "col": int(cc_),
            })
            if len(patches) >= max_patches:
                break
        by_type[CHANGE_LABEL[code]] = round(kept_area, 6)
        if len(patches) >= max_patches:
            break

    patches.sort(key=lambda p: p["area_km2"], reverse=True)
    for i, p in enumerate(patches):
        p["idx"] = i
    return {
        "patches": patches,
        "by_type": by_type,
        "all_type_area_km2": all_type,
        "excluded_pixels": excluded,
        "min_pixels": min_pixels,
        "truncated": len(patches) >= max_patches,
        "crs": str(crs),
    }


def patches_geojson(change_tif, min_pixels=9, codes=None, max_patches=500):
    """导出斑块 GeoJSON（仅保留 >= min_pixels 的斑块）。"""
    from shapely.geometry import shape, mapping
    from shapely.ops import unary_union

    with rasterio.open(str(change_tif)) as src:
        arr = src.read(1)
        transform, crs = src.transform, src.crs
    st = np.ones((3, 3), dtype=bool)
    feats = []
    for code in (codes or CHANGE_CODES):
        mask = arr == code
        if not mask.any():
            continue
        lab, n = ndi.label(mask, structure=st)
        sizes = np.bincount(lab.ravel())
        for i in range(1, n + 1):
            if sizes[i] < min_pixels:
                continue
            comp = (lab == i).astype(np.uint8)
            geoms = [shape(g) for g, _ in shapes(comp, mask=comp.astype(bool),
                                                 transform=transform)]
            if not geoms:
                continue
            geom = unary_union(geoms)
            feats.append({
                "type": "Feature",
                "properties": {"code": code, "label": CHANGE_LABEL[code],
                               "pixel_count": int(sizes[i])},
                "geometry": mapping(geom),
            })
            if len(feats) >= max_patches:
                break
    return {"type": "FeatureCollection",
            "crs": {"type": "name", "properties": {"name": str(crs)}},
            "features": feats}
