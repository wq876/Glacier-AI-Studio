# -*- coding: utf-8 -*-
"""专题分析图版的空间计算。

集中处理 DEM/坡度对齐、地形分布和同区域多期交集统计。
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.transform import from_bounds as transform_from_bounds
from rasterio.warp import reproject, transform_bounds
from rasterio.windows import bounds as window_bounds
from rasterio.windows import from_bounds
from .ml import config as C
from .stats.area import row_pixel_area_m2


def _terrain_band_index(src_count: int, kind: str) -> int:
    """返回地形波段在源影像中的 1-based 索引。"""
    if kind == "elevation":
        zero_idx = C.IDX_DEM
    elif kind == "slope":
        zero_idx = C.IDX_SLOPE
    else:
        raise ValueError("kind 只支持 elevation / slope")
    if src_count == C.IN_CHANNELS:
        return zero_idx + 1
    if src_count >= 16:
        return C.SRC_IDX16[zero_idx] + 1
    raise ValueError(f"源影像波段数 {src_count} 无法定位 {kind}")


def terrain_grid(class_tif, imagery_path, kind="elevation", out_shape=None):
    """把 DEM 或坡度重采样到分类栅格网格。

    out_shape=(h,w) 时输出低分辨率网格，专供 Web 覆盖图使用；
    None 时保持原分类栅格尺寸。
    """
    with rasterio.open(str(class_tif)) as cs:
        if cs.crs is None:
            raise ValueError("分类栅格缺少坐标系")
        dst_h, dst_w = out_shape or (cs.height, cs.width)
        dst_transform = transform_from_bounds(*cs.bounds, dst_w, dst_h)
        with rasterio.open(str(imagery_path)) as src:
            idx = _terrain_band_index(src.count, kind)
            b = transform_bounds(str(cs.crs), str(src.crs), *cs.bounds)
            win = from_bounds(*b, transform=src.transform)
            win_b = window_bounds(win, src.transform)
            src_arr = src.read(
                idx, window=win, out_shape=(dst_h, dst_w), boundless=True,
                fill_value=np.nan,
            ).astype(np.float32)
            src_t = transform_from_bounds(*win_b, dst_w, dst_h)

        dst = np.full((dst_h, dst_w), np.nan, dtype=np.float32)
        reproject(
            source=src_arr,
            destination=dst,
            src_transform=src_t,
            src_crs=src.crs,
            dst_transform=dst_transform,
            dst_crs=cs.crs,
            resampling=Resampling.bilinear,
        )
        return dst


def brief_summary(stats, elevation_zones):
    """生成 2–3 句确定性摘要，不使用生成式文本。"""
    debris_ratio = stats.get("debris_ratio")
    debris_area = stats.get("debris_area_km2")
    facts = []
    if debris_area is not None and debris_ratio is not None:
        facts.append(
            f"表碛面积 {float(debris_area):.3f} km²，占冰川面积 "
            f"{float(debris_ratio) * 100:.2f}%"
        )

    zones = [
        z for z in (elevation_zones or [])
        if float(z.get("debris_km2") or 0) > 0
    ]
    if zones:
        top = max(zones, key=lambda z: float(z.get("debris_km2") or 0))
        total = sum(float(z.get("debris_km2") or 0) for z in zones)
        share = float(top.get("debris_km2") or 0) / total if total else 0.0
        facts.append(
            f"表碛主要集中在 {top['lower']}–{top['upper']} m，"
            f"占表碛面积 {share * 100:.1f}%"
        )
        headline = f"表碛主要分布在 {top['lower']}–{top['upper']} m"
    elif debris_area is not None:
        headline = f"当前冰川表碛面积 {float(debris_area):.3f} km²"
    else:
        headline = "当前成果已完成分类与地形统计"
    return {
        "headline": headline,
        "facts": facts,
        "caveat": "单时相结果，反映当前影像条件下的分类快照，不能直接解释为变化趋势。",
    }


def _timestamp(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except Exception:
        return datetime(1970, 1, 1, tzinfo=timezone.utc)


def _aligned_class(seed_shape, seed_transform, seed_crs, class_path):
    """把候选分类栅格对齐到序列基准网格，范围外保持 255。"""
    with rasterio.open(str(class_path)) as src:
        same_geom = (
            (src.width, src.height) == (seed_shape[1], seed_shape[0])
            and src.transform == seed_transform
            and str(src.crs) == str(seed_crs)
        )
        if same_geom:
            arr = src.read(1)
        else:
            arr = np.full(seed_shape, 255, dtype=np.uint8)
            reproject(
                source=rasterio.band(src, 1),
                destination=arr,
                src_transform=src.transform,
                src_crs=src.crs,
                dst_transform=seed_transform,
                dst_crs=seed_crs,
                resampling=Resampling.nearest,
                dst_nodata=255,
            )
    return arr


def series_payload(seed, candidates, max_points=5):
    """在统一网格和共同有效掩膜上计算多期面积序列。"""
    max_points = max(2, min(int(max_points), 8))
    points = [dict(seed)] + [dict(item) for item in candidates
                             if int(item["result_id"]) != int(seed["result_id"])]
    points = [item for item in points
              if item.get("class_tif") and Path(item["class_tif"]).exists()]
    points.sort(key=lambda item: _timestamp(item.get("timestamp")))
    if len(points) > max_points:
        seed_point = next(
            item for item in points
            if int(item["result_id"]) == int(seed["result_id"]))
        target = _timestamp(seed_point.get("timestamp"))
        others = [item for item in points if item is not seed_point]
        others.sort(key=lambda item: abs(
            (_timestamp(item.get("timestamp")) - target).total_seconds()))
        points = [seed_point] + others[:max_points - 1]
        points.sort(key=lambda item: _timestamp(item.get("timestamp")))

    with rasterio.open(str(points[0]["class_tif"])) as src:
        seed_arr = src.read(1)
        seed_shape = (src.height, src.width)
        seed_transform = src.transform
        seed_crs = src.crs
        row_area = row_pixel_area_m2(src) / 1e6
    common = (seed_arr <= 2)
    aligned = {int(points[0]["result_id"]): seed_arr}
    for item in points[1:]:
        arr = _aligned_class(
            seed_shape, seed_transform, seed_crs, item["class_tif"])
        aligned[int(item["result_id"])] = arr
        common &= (arr <= 2)

    common_area = float((row_area[:, None] * common).sum())
    rows = []
    first_area = None
    first_time = _timestamp(points[0].get("timestamp"))
    for item in points:
        arr = aligned[int(item["result_id"])]
        ice = (arr == 1) & common
        debris = (arr == 2) & common
        ice_area = float((row_area[:, None] * ice).sum())
        debris_area = float((row_area[:, None] * debris).sum())
        glacier_area = ice_area + debris_area
        if first_area is None:
            first_area = glacier_area
        years = (_timestamp(item.get("timestamp")) - first_time).total_seconds() / (
            365.25 * 24 * 3600)
        rows.append({
            "result_id": int(item["result_id"]),
            "label": item.get("label") or str(item.get("timestamp") or "")[:7],
            "timestamp": item.get("timestamp"),
            "glacier_area_km2": round(glacier_area, 6),
            "bare_ice_area_km2": round(ice_area, 6),
            "debris_area_km2": round(debris_area, 6),
            "debris_ratio": round(debris_area / glacier_area, 6) if glacier_area else None,
            "net_change_km2": round(glacier_area - first_area, 6),
            "annualized_change_km2_per_year": (
                round((glacier_area - first_area) / years, 6) if years > 0 else None
            ),
        })
    return {
        "seed_result_id": int(seed["result_id"]),
        "series": rows,
        "common_valid_pixels": int(common.sum()),
        "common_area_km2": round(common_area, 6),
        "method": "common_valid_intersection_on_seed_grid",
    }


def _bounds_4326(tif_path):
    with rasterio.open(str(tif_path)) as src:
        west, south, east, north = src.bounds
        if src.crs is not None and str(src.crs) != "EPSG:4326":
            west, south, east, north = transform_bounds(
                str(src.crs), "EPSG:4326", west, south, east, north)
        return [float(west), float(south), float(east), float(north)]


def _bounds_iou(a, b):
    left, right = max(a[0], b[0]), min(a[2], b[2])
    bottom, top = max(a[1], b[1]), min(a[3], b[3])
    if right <= left or top <= bottom:
        return 0.0
    inter = (right - left) * (top - bottom)
    area_a = max(0.0, (a[2] - a[0]) * (a[3] - a[1]))
    area_b = max(0.0, (b[2] - b[0]) * (b[3] - b[1]))
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def _result_acquired_time(imagery, meta):
    """只接受真实影像获取时间；任务完成时间不能冒充观测时间。"""
    input_meta = meta.get("input") or {}
    gee_meta = meta.get("gee") or {}
    for value in (
        input_meta.get("capture_date"),
        gee_meta.get("capture_date"),
        gee_meta.get("actual_date"),
        imagery.get("capture_date") if imagery else None,
    ):
        if value is None or value == "":
            continue
        text = str(value).strip()
        if text.isdigit() and len(text) == 4:
            return f"{text}-01-01", "year"
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            precision = "month" if len(text) <= 7 else "day"
            return parsed.isoformat(), precision
        except Exception:
            continue
    return None, None


def _same_acquisition_period(ts_a, precision_a, ts_b, precision_b):
    """不同精度混用时按较粗精度去重，避免同一年被当成两期。"""
    if not ts_a or not ts_b:
        return False
    if precision_a == "year" or precision_b == "year":
        return str(ts_a)[:4] == str(ts_b)[:4]
    if precision_a == "month" or precision_b == "month":
        return str(ts_a)[:7] == str(ts_b)[:7]
    return str(ts_a)[:10] == str(ts_b)[:10]


def find_result_series(seed_rid, min_overlap=0.8, max_points=5):
    """查找同模型、同区域、时间可排序的单期成果。"""
    from . import db

    min_overlap = max(0.5, min(float(min_overlap), 1.0))
    rows = db.list_results(500)
    seed = next((row for row in rows if int(row["id"]) == int(seed_rid)), None)
    if not seed or not seed.get("class_tif") or not Path(seed["class_tif"]).exists():
        raise ValueError("基准成果不存在或分类栅格缺失")
    seed_bounds = _bounds_4326(seed["class_tif"])
    seed_profile = seed.get("model_profile")
    seed_task = db.get_task(seed["task_id"])
    seed_img = db.get_imagery(seed_task["imagery_id"]) if (
        seed_task and seed_task.get("imagery_id")) else None
    seed_meta = db.get_result_meta(seed["id"])
    seed_ts, seed_precision = _result_acquired_time(seed_img, seed_meta)
    if not seed_ts:
        return {
            "seed_result_id": int(seed_rid), "series": [],
            "common_valid_pixels": 0, "common_area_km2": 0,
            "method": "common_valid_intersection_on_seed_grid",
            "candidate_count": 1, "min_overlap": min_overlap,
            "reason": "基准成果没有真实影像获取时间，不能建立时间序列",
        }
    candidates = []
    for row in rows:
        rid = int(row["id"])
        task = db.get_task(row["task_id"])
        if rid == int(seed_rid) or not task or task.get("status") != "succeeded":
            continue
        if task.get("type") not in ("local", "gee") or row.get("change_tif"):
            continue
        if row.get("model_profile") != seed_profile:
            continue
        if not row.get("class_tif") or not Path(row["class_tif"]).exists():
            continue
        try:
            overlap = _bounds_iou(seed_bounds, _bounds_4326(row["class_tif"]))
        except Exception:
            continue
        if overlap < min_overlap:
            continue
        imagery = db.get_imagery(task["imagery_id"]) if task.get("imagery_id") else None
        meta = db.get_result_meta(rid)
        ts, precision = _result_acquired_time(imagery, meta)
        if not ts or _same_acquisition_period(
                ts, precision, seed_ts, seed_precision):
            continue
        candidates.append({
            "result_id": rid,
            "class_tif": row["class_tif"],
            "timestamp": ts,
            "precision": precision,
            "label": str(ts)[:7] + f" · #{rid}",
        })
    # 同一获取日期只保留一个成果，优先保留最新结果，避免重复推理形成“伪多期”。
    unique = []
    for item in sorted(candidates, key=lambda x: x["result_id"], reverse=True):
        if any(_same_acquisition_period(
                item["timestamp"], item.get("precision"),
                seen["timestamp"], seen.get("precision"))
               for seen in unique):
            continue
        unique.append(item)
    candidates = unique
    payload = series_payload({
        "result_id": int(seed_rid),
        "class_tif": seed["class_tif"],
        "timestamp": seed_ts,
        "precision": seed_precision,
        "label": str(seed_ts)[:7] + f" · #{seed_rid}",
    }, candidates, max_points=max_points)
    payload["candidate_count"] = len(candidates) + 1
    payload["min_overlap"] = min_overlap
    return payload


def terrain_context_from_arrays(cls, dem, x_res_m, y_res_m, row_area_km2=None):
    """根据区域面积和地形起伏决定是否启用坡向图版。"""
    region_valid = np.isin(cls, [0, 1, 2]) & np.isfinite(dem)
    valid = np.isin(cls, [1, 2]) & region_valid
    pixel_km2 = abs(float(x_res_m) * float(y_res_m)) / 1e6
    if row_area_km2 is None:
        row_area_km2 = np.full(cls.shape[0], pixel_km2, dtype=np.float64)
    area_km2 = float((region_valid.sum(axis=1) * row_area_km2).sum())
    glacier_area_km2 = float((valid.sum(axis=1) * row_area_km2).sum())
    vals = dem[valid]
    relief = float(vals.max() - vals.min()) if vals.size else 0.0
    enabled = area_km2 >= 100.0 and relief >= 300.0
    zones = []
    if enabled:
        dz_dn = -np.gradient(dem, axis=0) / max(abs(float(y_res_m)), 1e-9)
        dz_de = np.gradient(dem, axis=1) / max(abs(float(x_res_m)), 1e-9)
        aspect = (np.degrees(np.arctan2(-dz_de, -dz_dn)) + 360.0) % 360.0
        sector = np.floor(((aspect + 22.5) % 360.0) / 45.0).astype(np.int16)
        labels = ["北", "东北", "东", "东南", "南", "西南", "西", "西北"]
        for i, label in enumerate(labels):
            m = valid & (sector == i)
            ice = float((((cls == 1) & m).sum(axis=1) * row_area_km2).sum())
            debris = float((((cls == 2) & m).sum(axis=1) * row_area_km2).sum())
            zones.append({
                "sector": label,
                "lower": i * 45,
                "upper": (i + 1) * 45,
                "bare_ice_km2": round(ice, 6),
                "debris_km2": round(debris, 6),
                "glacier_km2": round(ice + debris, 6),
                "debris_ratio": round(debris / (ice + debris), 6)
                if (ice + debris) else None,
            })
    return {
        "area_km2": round(area_km2, 4),
        "glacier_area_km2": round(glacier_area_km2, 4),
        "relief_m": round(relief, 1),
        "aspect_enabled": enabled,
        "thresholds": {"min_area_km2": 100.0, "min_relief_m": 300.0},
        "aspect_zones": zones,
    }


def terrain_context(class_tif, imagery_path):
    with rasterio.open(str(class_tif)) as src:
        cls = src.read(1)
        row_area_km2 = row_pixel_area_m2(src) / 1e6
        x_res = abs(float(src.transform.a)) * 111320.0 * np.cos(
            np.deg2rad((src.bounds.top + src.bounds.bottom) / 2.0))
        y_res = abs(float(src.transform.e)) * 110540.0
    dem = terrain_grid(class_tif, imagery_path, "elevation")
    return terrain_context_from_arrays(cls, dem, x_res, y_res, row_area_km2)
