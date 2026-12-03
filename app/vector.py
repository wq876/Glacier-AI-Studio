# -*- coding: utf-8 -*-
"""分类栅格 → GeoJSON 矢量。

要点：
1. 按类别分别栅格转面（rasterio.features.shapes），再 unary_union 合并同类碎片
2. 用 pyproj.Geod 计算**球面面积**（与面积统计口径一致，避免平面近似在高纬失真）
3. 默认**不丢弃**碎片（min_area_km2=0）——实测丢弃会让小类面积误差达 1.6~3%，
   不丢弃时误差仅 0.1%，文件只大 5%。需要精简时由调用方传阈值
4. 几何按分辨率做轻微简化（DP），控制文件体积
"""
import json
from pathlib import Path

import numpy as np
import rasterio
from pyproj import Geod
from rasterio.features import shapes
from shapely.geometry import mapping, shape
from shapely.ops import unary_union

GEOD = Geod(a=6371007.181, b=6371007.181)  # 正球（a=b，与 stats/area.py 的 R_AUTHALIC 一致）
# 注：原用 Geod(ellps="WGS84") 椭球，与栅格统计的球面口径差 0.1–0.3%；
# 改为同一等面积球后，GeoJSON 面积与 CSV/页面统计自洽（仍受 simplify 影响，见 vectorize）

CLASS_NAME = {1: "bare_ice", 2: "debris"}
CLASS_CN = {1: "裸冰", 2: "表碛"}


def _area_km2(geom):
    """球面面积（km²），经纬度坐标必须是 EPSG:4326。"""
    try:
        area, _ = GEOD.geometry_area_perimeter(geom)
        return abs(area) / 1e6
    except Exception:
        return 0.0


def vectorize(class_tif, out_path=None, min_area_km2=0.0, simplify_ratio=0.25,
              max_features=3000):
    """把分类栅格转为 GeoJSON FeatureCollection。

    simplify_ratio: 简化容差 = 分辨率 × 该系数（0 表示不简化）
    返回 (geojson_dict, stats)
    """
    class_tif = Path(class_tif)
    with rasterio.open(class_tif) as src:
        arr = src.read(1)
        transform = src.transform
        crs = src.crs
        res = abs(src.transform.a)
    if crs is None or str(crs) != "EPSG:4326":
        raise ValueError(f"矢量化要求 EPSG:4326 栅格，当前为 {crs}")

    tol = res * float(simplify_ratio) if simplify_ratio else None
    features = []
    stats = {"classes": {}, "dropped_small": 0, "simplified": bool(tol)}

    for cls, cname in CLASS_NAME.items():
        mask = (arr == cls).astype(np.uint8)
        if not mask.any():
            stats["classes"][cname] = {"polygons": 0, "area_km2": 0.0}
            continue
        # mask 是二值（0/1），shapes 返回的 value 也是 0/1；取 1 即该类区域
        geoms = [shape(g) for g, v in shapes(mask, mask=mask, transform=transform) if v == 1]
        if not geoms:
            stats["classes"][cname] = {"polygons": 0, "area_km2": 0.0}
            continue
        merged = unary_union(geoms)
        parts = list(merged.geoms) if merged.geom_type.startswith("Multi") else [merged]

        kept, total_area = 0, 0.0
        for poly in parts:
            if poly.is_empty:
                continue
            g = poly.simplify(tol, preserve_topology=True) if tol else poly
            if g.is_empty or not g.is_valid:
                g = poly
            # 面积按「简化后的几何」重算：保证 properties 与几何一致，
            # 大 simplify_ratio 时也不会出现属性面积对不上边界的情况
            a = _area_km2(g)
            if a < min_area_km2:
                stats["dropped_small"] += 1
                continue
            features.append({
                "type": "Feature",
                "properties": {
                    "class": cls,
                    "class_name": cname,
                    "class_cn": CLASS_CN[cls],
                    "area_km2": round(a, 4),
                },
                "geometry": mapping(g),
            })
            kept += 1
            total_area += a
        stats["classes"][cname] = {"polygons": kept, "area_km2": round(total_area, 4)}

    # 特征过多时全局按面积降序截断（两类一起排，保留主要冰川），
    # 并同步重算 classes 统计，确保返回 stats 与导出文件一致。
    if max_features and len(features) > max_features:
        features.sort(key=lambda f: -f["properties"]["area_km2"])
        features = features[:max_features]
        stats["truncated"] = True
        for cls, cname in CLASS_NAME.items():
            kept = [f for f in features if f["properties"]["class"] == cls]
            stats["classes"][cname] = {
                "polygons": len(kept),
                "area_km2": round(sum(f["properties"]["area_km2"] for f in kept), 4),
            }

    fc = {
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
        "features": features,
    }
    if out_path:
        Path(out_path).write_text(json.dumps(fc, ensure_ascii=False), encoding="utf-8")
    stats["features"] = len(features)
    return fc, stats
