# -*- coding: utf-8 -*-
"""面积与分区统计——真实地理面积，处理投影/NoData/边缘。

核心原则（用户硬要求）：
- 数据多为 EPSG:4326（地理坐标），像元是度，不能像元数×100m²。
- 方法1（默认，精确）：按纬度带球面积分
    A = R² · Δλ(rad) · (sin φ2 − sin φ1)
  对每个像元行（纬度）算面积，再乘以该类别在该行的有效像元数。
  这对 WGS84 椭球用 authalic radius 6371007.181m，误差<0.1%。
- 方法2（交叉验证）：重投影到等积投影 EPSG:6933（World Cylindrical Equal Area），
  用 rasterio 计算每像元面积后求和。两方法差异应<0.5%。

函数：
  area_stats(class_tif, stats_tif=None)        总体面积 + 分类面积 + 覆盖率
  zonal_stats(class_tif, value_tif, zones)     按高程/坡度分区统计
"""
from pathlib import Path

import numpy as np
import rasterio
from rasterio.warp import transform_bounds

R_AUTHALIC = 6371007.181  # WGS84 等面积球半径 (m)

CLASS_NAMES = {0: "background", 1: "bare_ice", 2: "debris"}


def row_pixel_area_m2(src):
    """每行单像元面积（m²）——全项目统一面积口径的唯一入口。

    - 地理坐标（经纬度）：纬度带球面积分（R_AUTHALIC），高纬不失真
    - 投影坐标：|transform.a * transform.e|（米制直接相乘）

    change.py 的变化矩阵、zonal_stats 的分区面积都必须调用本函数，
    避免"变化面积用球面、单期面积用像元"的口径分裂。
    """
    H = src.height
    if src.crs is not None and src.crs.is_geographic:
        lat_edges = np.linspace(src.bounds.top, src.bounds.bottom, H + 1)
        lon_span = np.deg2rad(abs(src.bounds.right - src.bounds.left))
        return R_AUTHALIC ** 2 * (lon_span / float(src.width)) * (
            np.sin(np.deg2rad(lat_edges[:-1])) - np.sin(np.deg2rad(lat_edges[1:])))
    px = abs(float(src.transform.a) * float(src.transform.e))
    return np.full(H, px, dtype=float)


def _pixel_area_by_latitude(src, row_mask_counts):
    """方法1：纬度带球面积分。返回每个类别的总面积 m²。
    row_mask_counts: dict[class] -> np.array(len=height) 每行该类有效像元数。"""
    H, W = src.height, src.width
    bounds = src.bounds
    north, south = bounds.top, bounds.bottom
    # 每行的纬度的上下边界（北->南）
    lat_edges = np.linspace(north, south, H + 1)
    # 经度跨度（度->弧度）
    lon_span_rad = np.deg2rad(abs(bounds.right - bounds.left))
    result_m2 = {}
    for cls, counts_per_row in row_mask_counts.items():
        total = 0.0
        for i in range(H):
            if counts_per_row[i] == 0:
                continue
            phi1 = np.deg2rad(lat_edges[i + 1])
            phi2 = np.deg2rad(lat_edges[i])
            area_per_px = R_AUTHALIC ** 2 * (lon_span_rad / W) * (np.sin(phi2) - np.sin(phi1))
            total += area_per_px * counts_per_row[i]
        result_m2[cls] = total
    return result_m2


def _pixel_area_by_reprojection(src, class_arr):
    """方法2：重投影到 EPSG:6933 等积投影，计算每像元面积。用于交叉验证。"""
    from rasterio.warp import calculate_default_transform, reproject, Resampling
    src_crs = src.crs
    if src_crs is None:
        raise ValueError("缺少坐标系，无法计算面积")
    dst_crs = "EPSG:6933"
    transform, width, height = calculate_default_transform(
        src_crs, dst_crs, src.width, src.height, *src.bounds
    )
    # 面积权重栅格：在等积投影下每个像元面积相同
    dst = np.zeros((height, width), dtype=np.uint8)
    reproject(
        source=class_arr,
        destination=dst,
        src_transform=src.transform,
        src_crs=src_crs,
        dst_transform=transform,
        dst_crs=dst_crs,
        resampling=Resampling.nearest,
    )
    # 等积投影下每像元面积（m²）= transform.a * transform.e
    px_area = abs(transform.a * transform.e)
    out = {}
    for cls in [0, 1, 2]:
        out[cls] = float((dst == cls).sum() * px_area)
    return out


def area_stats(class_tif, check_reprojection=True):
    """计算分类 GeoTIFF 的真实面积统计。

    返回 dict：
      per_class_area_km2: {0:背景, 1:裸冰, 2:表碛}  面积 km²
      glacier_area_km2: 裸冰+表碛
      debris_ratio: 表碛/(裸冰+表碛)
      pixel_area_method: 使用的面积计算方法
      reprojection_check: 方法2交叉验证结果（可选）
      rel_diff_pct: 两方法相对差异 %
      nodata_pixels: 被排除的 NoData 像元数
    """
    class_tif = Path(class_tif)
    with rasterio.open(class_tif) as src:
        arr = src.read(1)
        nodata = src.nodata
        crs = src.crs
        if crs is None:
            raise ValueError(f"{class_tif.name} 缺少坐标系")
        valid = np.ones(arr.shape, dtype=bool)
        if nodata is not None:
            valid &= arr != nodata
        # 只统计 0/1/2 三类中的有效像元
        valid &= np.isin(arr, [0, 1, 2])

        is_geographic = crs.is_geographic
        if is_geographic:
            row_counts = {}
            for cls in [0, 1, 2]:
                row_counts[cls] = np.sum((arr == cls) & valid, axis=1)
            area_m2 = _pixel_area_by_latitude(src, row_counts)
            method = "latitude_band_integration"
        else:
            # 投影坐标系：像元面积 = |transform.a * transform.e|
            px_area = abs(src.transform.a * src.transform.e)
            area_m2 = {cls: float(np.sum((arr == cls) & valid) * px_area) for cls in [0, 1, 2]}
            method = "projected_pixel_area"

        check = None
        rel_diff = None
        if check_reprojection and is_geographic:
            try:
                clean = np.where(valid, arr, 0).astype(np.uint8)
                reproj_m2 = _pixel_area_by_reprojection(src, clean)
                ice1, deb1 = area_m2[1], area_m2[2]
                ice2, deb2 = reproj_m2[1], reproj_m2[2]
                denom = max(ice1 + deb1, 1)
                rel_diff = abs((ice2 + deb2) - (ice1 + deb1)) / denom * 100
                check = {k: v / 1e6 for k, v in reproj_m2.items()}
            except Exception as e:
                check = {"error": str(e)}

    area_km2 = {k: v / 1e6 for k, v in area_m2.items()}  # m² -> km²
    glacier = area_km2[1] + area_km2[2]
    return {
        "file": class_tif.name,
        "crs": str(crs),
        "per_class_area_km2": {CLASS_NAMES[k]: round(v, 4) for k, v in area_km2.items()},
        "glacier_area_km2": round(glacier, 4),
        "bare_ice_area_km2": round(area_km2[1], 4),
        "debris_area_km2": round(area_km2[2], 4),
        "debris_ratio": round(area_km2[2] / glacier, 6) if glacier else 0.0,
        "pixel_area_method": method,
        "reprojection_check_km2": check,
        "rel_diff_pct": round(rel_diff, 4) if rel_diff is not None else None,
        "nodata_pixels": int((~valid).sum()),
        "total_valid_pixels": int(valid.sum()),
    }


def zonal_stats(class_tif, value_tif, zones):
    """按高程/坡度分区统计。

    zones: list of (lower, upper)，如 [(0,3000),(3000,4000),...]
    返回每个区间的分类像元数、面积 km²（纬度带积分）、表碛覆盖率。
    """
    class_tif, value_tif = Path(class_tif), Path(value_tif)
    with rasterio.open(class_tif) as cs, rasterio.open(value_tif) as vs:
        cls = cs.read(1)
        val = vs.read(1)
        if cls.shape != val.shape:
            raise ValueError("分类图与分区值图尺寸不一致")
        # 统一口径的每行像元面积（地理→球面积分；投影→米制像元）
        per_row = row_pixel_area_m2(cs)
        area_grid = np.repeat(per_row[:, None], cs.width, axis=1) / 1e6  # km²

        results = []
        for lo, hi in zones:
            in_zone = (val >= lo) & (val < hi)
            ice = in_zone & (cls == 1)
            deb = in_zone & (cls == 2)
            glacier = ice | deb
            ice_km2 = float(area_grid[ice].sum())
            deb_km2 = float(area_grid[deb].sum())
            results.append({
                "zone": f"[{lo},{hi})",
                "lower": lo, "upper": hi,
                "bare_ice_km2": round(ice_km2, 4),
                "debris_km2": round(deb_km2, 4),
                "glacier_km2": round(ice_km2 + deb_km2, 4),
                "debris_ratio": round(deb_km2 / (ice_km2 + deb_km2), 6) if (ice_km2 + deb_km2) else 0.0,
                "pixel_count": int(glacier.sum()),
            })
        return results
