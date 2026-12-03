# -*- coding: utf-8 -*-
"""M3a 验收：面积统计真实性与交叉验证。

用 M1 生成的预测 GeoTIFF（EPSG:4326）计算真实面积，
并用纬度带积分 vs EPSG:6933 等积重投影两种方法交叉核对。
"""
import sys
from pathlib import Path

import numpy as np
import rasterio

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.stats import area_stats, zonal_stats

DATA = ROOT / "data"


def main():
    print("=" * 64)
    print("M3a 验收：真实面积统计 + 双方法交叉验证")
    print("=" * 64)

    pred_files = sorted(DATA.glob("*_post.tif"))
    if not pred_files:
        print("未找到预测 tif，请先运行 test_m1.py")
        return

    for pf in pred_files:
        print(f"\n--- {pf.name} ---")
        r = area_stats(pf)
        print(f"  CRS: {r['crs']} | 方法: {r['pixel_area_method']}")
        print(f"  分类面积 km²: {r['per_class_area_km2']}")
        print(f"  冰川总面积: {r['glacier_area_km2']} km²")
        print(f"  表碛覆盖率: {r['debris_ratio']*100:.2f}%")
        if r["reprojection_check_km2"] and "error" not in r["reprojection_check_km2"]:
            print(f"  等积重投影交叉验证: {r['reprojection_check_km2']}")
            print(f"  两方法相对差异: {r['rel_diff_pct']}%")
            if r["rel_diff_pct"] is not None and r["rel_diff_pct"] < 0.5:
                print("  ✅ 面积真实可验证（两方法差异<0.5%）")
            else:
                print("  ⚠️ 差异偏大，需排查")
        else:
            print(f"  交叉验证: {r['reprojection_check_km2']}")

    # 分区统计验证：用训练 patch 的 DEM 波段做高程分区
    print("\n" + "=" * 64)
    print("高程分区统计验证（用真实 DEM 波段）")
    print("=" * 64)
    src_tif = Path(r"F:\16Bands\TRAIN\all_images\yaNong_9503.tif")
    pred_tif = DATA / "yaNong_9503_post.tif"
    if src_tif.exists() and pred_tif.exists():
        # 提取 DEM 波段（索引11 -> 波段12）为临时 tif
        # 预测图经 EC=32 裁剪后是 192x192，DEM 需按同样方式中心裁剪对齐
        dem_tmp = DATA / "_yaNong_dem.tif"
        with rasterio.open(pred_tif) as p:
            ph, pw = p.height, p.width
        with rasterio.open(src_tif) as s:
            dem = s.read(12)
            EC = (dem.shape[0] - ph) // 2  # 32
            dem_crop = dem[EC:EC + ph, EC:EC + pw]
            prof = s.profile.copy()
            from rasterio.transform import from_origin
            ot = s.transform
            new_t = from_origin(ot.c + EC * ot.a, ot.f + EC * ot.e, abs(ot.a), abs(ot.e))
            prof.update(count=1, dtype="float32", height=ph, width=pw, transform=new_t)
            with rasterio.open(dem_tmp, "w", **prof) as d:
                d.write(dem_crop, 1)
        zones = [(0, 4000), (4000, 4500), (4500, 5000), (5000, 6000)]
        zs = zonal_stats(pred_tif, dem_tmp, zones)
        for z in zs:
            print(f"  {z['zone']:>14s} m: 裸冰={z['bare_ice_km2']:.4f} 表碛={z['debris_km2']:.4f} "
                  f"覆盖率={z['debris_ratio']*100:.1f}% px={z['pixel_count']}")

        # 独立校验：各分区冰川面积之和应 ≈ 总面积
        total_from_zones = sum(z["glacier_km2"] for z in zs)
        with rasterio.open(pred_tif) as p:
            pass
        overall = area_stats(pred_tif)
        print(f"\n  分区冰川面积之和 = {total_from_zones:.4f} km²")
        print(f"  总体冰川面积     = {overall['glacier_area_km2']:.4f} km²")
        diff = abs(total_from_zones - overall["glacier_area_km2"])
        if diff < 0.01:
            print("  ✅ 分区统计与总体统计一致")
        else:
            print(f"  ⚠️ 分区与总体差异 {diff:.4f} km²（可能有冰川在分区范围外）")


if __name__ == "__main__":
    main()
