# -*- coding: utf-8 -*-
"""矢量化导出的严格验收：结构 / 几何 / 面积 / 与栅格统计一致性。

运行：D:/Miniconda_3/envs/gee/python.exe scripts/verify_vector.py [result_id ...]
"""
import json
import sys
from pathlib import Path

import rasterio
from pyproj import Geod
from shapely.geometry import shape

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import db

GEOD = Geod(ellps="WGS84")
issues = []


def check(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + (("  → " + detail) if detail else ""))
    if not ok:
        issues.append((name, detail))


def verify(rid):
    with db.get_conn() as conn:
        row = conn.execute("SELECT * FROM result WHERE id=?", (rid,)).fetchone()
    if not row:
        print(f"result#{rid} 不存在")
        return
    r = dict(row)
    p = r.get("vector_geojson")
    if not p or not Path(p).exists():
        print(f"result#{rid} 尚未矢量化，跳过")
        return

    print(f"\n=== result#{rid} ({Path(p).name}) ===")
    txt = Path(p).read_text(encoding="utf-8")
    fc = json.loads(txt)

    # 1 结构
    check("GeoJSON 结构合法", fc.get("type") == "FeatureCollection" and isinstance(fc.get("features"), list),
          f"features={len(fc.get('features', []))}")

    # 2 几何有效性 + 坐标范围
    with rasterio.open(r["class_tif"]) as src:
        b = src.bounds
    bad_geo, out_of_bounds, area_sum = 0, 0, 0.0
    by_class = {}
    for f in fc["features"]:
        g = shape(f["geometry"])
        if not g.is_valid or g.is_empty:
            bad_geo += 1
        minx, miny, maxx, maxy = g.bounds
        eps = 1e-6
        if minx < b.left - eps or maxx > b.right + eps or miny < b.bottom - eps or maxy > b.top + eps:
            out_of_bounds += 1
        a, _ = GEOD.geometry_area_perimeter(g)
        a = abs(a) / 1e6
        area_sum += a
        c = f["properties"]["class_name"]
        by_class[c] = by_class.get(c, 0.0) + a

    check("所有几何有效", bad_geo == 0, f"无效 {bad_geo} 个")
    check("几何未超出栅格范围", out_of_bounds == 0, f"越界 {out_of_bounds} 个")

    # 3 properties 面积与重算一致
    mism = 0
    for f in fc["features"]:
        g = shape(f["geometry"])
        a, _ = GEOD.geometry_area_perimeter(g)
        a = abs(a) / 1e6
        if abs(a - f["properties"]["area_km2"]) > max(0.001, a * 0.01):
            mism += 1
    check("属性面积与几何重算一致", mism == 0, f"偏差>1%的 {mism} 个")

    # 4 与栅格统计一致性
    st = db.get_stats(rid)
    for cls_key, cls_name, stat_key in [("bare_ice", "裸冰", "bare_ice_area_km2"),
                                        ("debris", "表碛", "debris_area_km2")]:
        v_area = by_class.get(cls_key, 0.0)
        s_area = st.get(stat_key, 0.0)
        if s_area <= 0:
            check(f"{cls_name} 面积（栅格无该类）", v_area == 0, f"矢量 {v_area:.3f}")
            continue
        diff = abs(v_area - s_area) / s_area * 100
        check(f"{cls_name} 面积与栅格一致", diff < 1.0,
              f"矢量 {v_area:.3f} vs 栅格 {s_area:.3f} km²（差 {diff:.2f}%）")

    total_v = by_class.get("bare_ice", 0) + by_class.get("debris", 0)
    total_s = st.get("glacier_area_km2", 0)
    if total_s > 0:
        d = abs(total_v - total_s) / total_s * 100
        check("冰川总面积与栅格一致", d < 1.0, f"矢量 {total_v:.3f} vs 栅格 {total_s:.3f}（差 {d:.2f}%）")

    # 5 文件体积
    kb = Path(p).stat().st_size / 1024
    check("文件体积可控", kb < 20000, f"{kb:.0f} KB")
    print(f"  特征数 {len(fc['features'])}｜类别 {list(by_class.keys())}")


def main():
    ids = [int(x) for x in sys.argv[1:]] or [24, 25, 26, 27, 28, 29, 30]
    print("=" * 66)
    print("矢量化导出验收")
    print("=" * 66)
    for rid in ids:
        verify(rid)
    print("\n" + "=" * 66)
    if issues:
        print(f"发现 {len(issues)} 个问题")
        for n, d in issues:
            print(f"  • {n}: {d}")
        sys.exit(1)
    print("全部通过")


if __name__ == "__main__":
    main()
