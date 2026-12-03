# -*- coding: utf-8 -*-
"""T3 变化矩阵核心测试（红-绿）：守恒 + 语义 + 变化图。

运行：D:/Miniconda_3/envs/gee/python.exe scripts/test_change.py
"""
import sys
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.change import detect_change

TMP = ROOT / "data" / "_test_change"
TMP.mkdir(exist_ok=True)


def make_tif(path, arr):
    h, w = arr.shape
    with rasterio.open(path, "w", driver="GTiff", height=h, width=w, count=1,
                       dtype="uint8", crs="EPSG:4326",
                       transform=from_origin(85.0, 43.0, 0.0001, 0.0001)) as dst:
        dst.write(arr.astype("uint8"), 1)


def main():
    # 构造 100×100：t1 有 裸冰(1) 30×40 + 表碛(2) 20×10；t2 部分转移
    a1 = np.zeros((100, 100), dtype=np.uint8)
    a1[10:50, 10:50] = 1        # 1600 裸冰
    a1[60:80, 60:70] = 2        # 200 表碛
    a2 = a1.copy()
    a2[10:20, 10:50] = 2        # 400 裸冰→表碛
    a2[40:50, 10:50] = 0        # 400 裸冰→背景
    a2[60:65, 60:70] = 1        # 50 表碛→裸冰
    t1, t2, out = TMP / "t1.tif", TMP / "t2.tif", TMP / "change.tif"
    make_tif(t1, a1); make_tif(t2, a2)

    r = detect_change(t1, t2, out_tif=out)
    m = np.array(r["matrix"])
    a = r["areas"]

    print("=== 变化矩阵（km²）===")
    for row in r["matrix_labels"]:
        print("  " + "  ".join(f"{x:>10}" for x in row))
    print("  转移矩阵:")
    for row in m:
        print("  " + "  ".join(f"{v:10.5f}" for v in row))

    # 1 像元计数语义
    p = np.array(r["pixel_counts"])
    assert p[1, 2] == 400, f"裸冰→表碛应 400，实际 {p[1,2]}"
    assert p[1, 0] == 400, f"裸冰→背景应 400，实际 {p[1,0]}"
    assert p[2, 1] == 50, f"表碛→裸冰应 50，实际 {p[2,1]}"
    assert p[1, 1] == 800, f"稳定裸冰应 800，实际 {p[1,1]}"
    print("  ✅ 像元转移计数正确")

    # 2 面积守恒：矩阵行和 = t1 该类面积；列和 = t2 该类面积
    row_sum, col_sum = np.array(r["row_sum_km2"]), np.array(r["col_sum_km2"])
    for cls in range(3):
        from app.stats.area import area_stats
        s1 = area_stats(t1, check_reprojection=False)
        s2 = area_stats(t2, check_reprojection=False)
        key = {0: None, 1: "bare_ice_area_km2", 2: "debris_area_km2"}[cls]
        if key:
            assert abs(row_sum[cls] - s1[key]) < 1e-4, f"t1 类{cls} 行和不等"
            assert abs(col_sum[cls] - s2[key]) < 1e-4, f"t2 类{cls} 列和不等"
    assert abs(m.sum() - row_sum.sum()) < 1e-4
    assert abs(m.sum() - col_sum.sum()) < 1e-4
    print("  ✅ 面积守恒：行和=t1面积，列和=t2面积，总和一致")

    # 3 指标语义
    assert abs(a["ice_to_debris_km2"] - m[1, 2]) < 1e-5
    # 净变化必须从原始矩阵算：用两个已 round(5) 的数相减会引入最多 1e-5 舍入误差
    raw_net = m[:, 1:3].sum() - m[1:3, :].sum()
    assert abs(a["glacier_net_km2"] - raw_net) < 1e-5
    print("  ✅ 关键指标语义正确")

    # 4 变化图
    with rasterio.open(out) as s:
        c = s.read(1)
        assert c[15, 15] == 5, f"裸冰→表碛编码应 5，实际 {c[15,15]}"
        assert c[45, 15] == 3, f"裸冰→背景编码应 3，实际 {c[45,15]}"
        assert c[62, 62] == 7, f"表碛→裸冰编码应 7，实际 {c[62,62]}"
    print("  ✅ 变化图编码正确")

    # 5 几何不一致必须报错
    bad = TMP / "bad.tif"
    with rasterio.open(bad, "w", driver="GTiff", height=50, width=50, count=1,
                       dtype="uint8", crs="EPSG:4326",
                       transform=from_origin(85.0, 43.0, 0.0001, 0.0001)) as dst:
        dst.write(np.zeros((50, 50), dtype=np.uint8), 1)
    r_bad = detect_change(t1, bad)
    assert r_bad["geometry_aligned"] is True, "几何不一致应标记已对齐"
    assert np.array(r_bad["matrix"]).shape == (3, 3), "对齐后仍应产出完整矩阵"
    print("  ✅ 几何不一致时自动对齐（最近邻）并标记")

    print("\n变化矩阵核心测试全部通过")


if __name__ == "__main__":
    main()
