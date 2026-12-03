# -*- coding: utf-8 -*-
"""P0-③ 核验：面积口径统一。

缺陷（修复前）：
- change 与 zonal 无条件把 bounds 当经纬度做球面积分 → 投影坐标（UTM）面积荒谬
- vector 用 WGS84 椭球、stats 用等面积球 → 同成果两套面积差 0.1~0.3%

运行：D:/Miniconda_3/envs/gee/python.exe scripts/test_area_consistency.py
"""
import math
import sys
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.stats.area import area_stats, row_pixel_area_m2, R_AUTHALIC
from app import change as CH
from app.vector import _area_km2
from shapely.geometry import Polygon

TMP = ROOT / "data" / "_test_area"
TMP.mkdir(exist_ok=True)
issues = []


def check(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + (("  → " + detail) if detail else ""))
    if not ok:
        issues.append(name)


def main():
    # ===== 1 地理坐标：球面积分与手算一致 =====
    h = w = 100
    res = 0.00090  # ≈100m
    lat0, lon0 = 42.0, 80.0
    arr = np.ones((h, w), dtype=np.uint8)  # 全裸冰
    p1 = TMP / "geo_area.tif"
    with rasterio.open(p1, "w", driver="GTiff", width=w, height=h, count=1,
                       dtype="uint8", crs="EPSG:4326", nodata=255,
                       transform=from_origin(lon0, lat0, res, res)) as d:
        d.write(arr[None])
    st = area_stats(p1)
    # 手算：R²·Δλ·(sin φ_top − sin φ_bottom)
    lon_span = math.radians(res * w)
    phi_top = math.radians(lat0)
    phi_bot = math.radians(lat0 - res * h)
    expect = R_AUTHALIC ** 2 * lon_span * (math.sin(phi_top) - math.sin(phi_bot)) / 1e6
    got = st["per_class_area_km2"]["bare_ice"]
    check("地理坐标球面积分手算一致", abs(got - expect) / expect < 1e-6,
          f"got={got:.4f} expect={expect:.4f} km²")

    # ===== 2 投影坐标（UTM 90m）：面积=像元数×8100m² =====
    from pyproj import Transformer
    tr = Transformer.from_crs("EPSG:4326", "EPSG:32645", always_xy=True)
    x0, y0 = tr.transform(80.0, 42.0)
    p2 = TMP / "utm_area.tif"
    with rasterio.open(p2, "w", driver="GTiff", width=200, height=100, count=1,
                       dtype="uint8", crs="EPSG:32645", nodata=255,
                       transform=from_origin(x0, y0, 90.0, 90.0)) as d:
        d.write(np.ones((100, 200), dtype="uint8")[None])
    st2 = area_stats(p2)
    expect2 = 200 * 100 * 90.0 * 90.0 / 1e6  # = 162 km²
    got2 = st2["per_class_area_km2"]["bare_ice"]
    check("投影坐标按米制像元面积", abs(got2 - expect2) / expect2 < 1e-6,
          f"got={got2:.3f} expect={expect2:.3f} km²")

    # ===== 3 change 在投影坐标上的面积（修复前把米当度 → 荒谬值）=====
    p3, p4 = TMP / "utm_t1.tif", TMP / "utm_t2.tif"
    for p, val in ((p3, 1), (p4, 2)):
        with rasterio.open(p, "w", driver="GTiff", width=50, height=50, count=1,
                           dtype="uint8", crs="EPSG:32645", nodata=255,
                           transform=from_origin(x0, y0, 90.0, 90.0)) as d:
            d.write(np.full((50, 50), val, dtype="uint8")[None])
    r = CH.detect_change(p3, p4)
    expect3 = 50 * 50 * 8100 / 1e6  # 20.25 km²
    got3 = r["areas"]["ice_to_debris_km2"]
    check("投影坐标变化面积正确", abs(got3 - expect3) < 1e-6,
          f"got={got3:.4f} expect={expect3:.4f} km²（修复前≈{50*50*1e-8:.6f}）")

    # ===== 4 矢量面积与栅格球面口径一致（同一矩形，误差<0.5%）=====
    poly = Polygon([(80.0, 42.0), (80.09, 42.0), (80.09, 41.91), (80.0, 41.91)])
    vec_km2 = _area_km2(poly)
    # 球面手算（矩形）
    sph = (R_AUTHALIC ** 2 * math.radians(0.09) *
           (math.sin(math.radians(42.0)) - math.sin(math.radians(41.91)))) / 1e6
    check("矢量为等面积球（与栅格一致）", abs(vec_km2 - sph) / sph < 0.005,
          f"vec={vec_km2:.4f} sphere={sph:.4f} km² (差 {abs(vec_km2-sph)/sph*100:.3f}%)")

    print("\n" + "=" * 58)
    if issues:
        print(f"失败 {len(issues)} 项：" + "、".join(issues))
        raise SystemExit(1)
    print("面积口径一致性测试通过")


if __name__ == "__main__":
    main()
