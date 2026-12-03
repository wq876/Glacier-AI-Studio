# -*- coding: utf-8 -*-
"""矢量化的边界场景回归测试（强简化 / 特征截断 / 碎片过滤）。

这些场景在生产默认参数下不触发，但一旦用户改参数就会暴露统计不一致问题。
历史 bug：截断重算统计时 cname/cls 解包顺序反了；area_km2 用简化前面积。
运行：D:/Miniconda_3/envs/gee/python.exe scripts/verify_vector_edges.py
"""
import sys
from pathlib import Path

from pyproj import Geod
from shapely.geometry import shape

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.vector import vectorize

TIF = ROOT / "data" / "results" / "task_1_class.tif"
GEOD = Geod(ellps="WGS84")
issues = []


def check(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + (("  → " + detail) if detail else ""))
    if not ok:
        issues.append(name)


def area_mismatch_count(fc, tol_pct=0.01):
    bad = 0
    for f in fc["features"]:
        a = abs(GEOD.geometry_area_perimeter(shape(f["geometry"]))[0]) / 1e6
        if abs(a - f["properties"]["area_km2"]) > max(0.001, a * tol_pct):
            bad += 1
    return bad


def main():
    print("=" * 60)
    print("矢量化边界场景回归")
    print("=" * 60)

    # 1 强简化：属性面积必须按简化后几何重算
    fc, s = vectorize(TIF, simplify_ratio=3.0)
    bad = area_mismatch_count(fc)
    check("强简化后属性面积与几何一致", bad == 0, f"偏差>1% {bad} 个 / {s['features']} 个")

    # 2 特征截断：数量受限 + stats 与导出文件一致
    fc, s = vectorize(TIF, max_features=3)
    real = {}
    for f in fc["features"]:
        c = f["properties"]["class_name"]
        real[c] = real.get(c, 0) + f["properties"]["area_km2"]
    check("截断后特征数受限", len(fc["features"]) == 3 and s.get("truncated") is True,
          f"features={len(fc['features'])} truncated={s.get('truncated')}")
    check("截断后 stats 与导出一致",
          all(abs(real.get(c, 0) - v["area_km2"]) < 0.01 for c, v in s["classes"].items())
          and all(v["polygons"] == len([f for f in fc["features"]
                                       if f["properties"]["class_name"] == c])
                  for c, v in s["classes"].items()),
          f"stats={s['classes']} real={ {k: round(v, 4) for k, v in real.items()} }")

    # 3 碎片过滤：丢弃计数 + 面积总和下降
    fc0, s0 = vectorize(TIF, min_area_km2=0)
    fc1, s1 = vectorize(TIF, min_area_km2=0.5)
    a0 = sum(f["properties"]["area_km2"] for f in fc0["features"])
    a1 = sum(f["properties"]["area_km2"] for f in fc1["features"])
    check("碎片过滤生效", s1["dropped_small"] > 0 and a1 < a0,
          f"丢弃 {s1['dropped_small']} 个 / 面积 {a0:.3f}→{a1:.3f} km²")

    print("\n" + "=" * 60)
    if issues:
        print(f"发现 {len(issues)} 个问题：" + "、".join(issues))
        sys.exit(1)
    print("边界场景全部通过")


if __name__ == "__main__":
    main()
