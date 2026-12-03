# -*- coding: utf-8 -*-
"""变化斑块提取测试（TDD：先写测试）。

核心约束：斑块面积必须与转移矩阵对应格对账——
同一份 change_tif，两条路径算出的面积之和必须一致（含被 MMU 剔除的部分）。

运行：D:/Miniconda_3/envs/gee/python.exe scripts/test_change_patches.py
"""
import json
import sqlite3
import sys
import tempfile
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

issues = []


def check(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + (("  → " + detail) if detail else ""))
    if not ok:
        issues.append(name)


def make_change_tif(path, h=40, w=40):
    """合成变化栅格：9 像元 3x3 的 code=5，1 像元 code=1，其余 code=4（稳定）。"""
    arr = np.full((h, w), 4, dtype=np.uint8)
    arr[10:13, 10:13] = 5          # 3x3 → 应保留
    arr[30, 30] = 1                # 单像元 → 小于 MMU 应剔除
    prof = dict(driver="GTiff", height=h, width=w, count=1, dtype="uint8",
                crs="EPSG:4326", transform=from_origin(80.0, 42.0, 0.001, 0.001),
                nodata=255, compress="lzw")
    with rasterio.open(path, "w", **prof) as dst:
        dst.write(arr, 1)
    return arr


def main():
    from app import change_patches as CP

    print("\n[1] 合成栅格：MMU 与面积")
    with tempfile.TemporaryDirectory() as td:
        tif = Path(td) / "change.tif"
        make_change_tif(tif)
        res = CP.extract_patches(str(tif), min_pixels=9)

        patches = [p for p in res["patches"] if p["code"] == 5]
        check("3x3 斑块保留", len(patches) == 1, f"实际 {len(patches)} 个")
        if patches:
            p = patches[0]
            check("斑块像元数 = 9", p["pixel_count"] == 9, str(p["pixel_count"]))
            # 单像元面积：0.001° × 0.001° @42°N
            px_m2 = CP.pixel_area_m2(str(tif), 0, 0)
            expect = 9 * px_m2 / 1e6
            check("面积按统一口径计算", abs(p["area_km2"] - expect) / expect < 1e-3,
                  f"实际 {p['area_km2']:.6f} 期望 {expect:.6f}")

        single = [p for p in res["patches"] if p["code"] == 1]
        check("单像元斑块被 MMU 剔除", len(single) == 0, f"实际 {len(single)} 个")
        check("剔除像元被记录", res["excluded_pixels"] == 1, str(res["excluded_pixels"]))
        check("按类型汇总存在", "裸冰→表碛" in res["by_type"],
              str(list(res["by_type"].keys()))[:60])

        # 稳定类（code 4）默认不作为"变化斑块"返回，但面积仍要能对账
        check("稳定类不计入变化斑块", all(p["code"] not in (0, 4, 8) for p in res["patches"]),
              str(sorted({p["code"] for p in res["patches"]})))

    print("\n[2] 真实成果：与转移矩阵对账")
    conn = sqlite3.connect(str(ROOT / "data" / "glacier.db"))
    conn.row_factory = sqlite3.Row
    row = conn.execute("""SELECT r.id, r.change_tif FROM result r
                          WHERE r.change_tif IS NOT NULL ORDER BY r.id DESC LIMIT 1""").fetchone()
    if not row or not Path(row["change_tif"]).exists():
        print("  ⚠️ 无变化成果，跳过真实数据对账")
    else:
        rid = row["id"]
        extra = conn.execute("SELECT extra_json FROM stat WHERE result_id=? AND metric='change_matrix_json'",
                             (rid,)).fetchone()
        m = json.loads(extra["extra_json"])
        matrix = m["matrix"]          # 3x3 面积矩阵（行=t1, 列=t2）
        code_of = {(0, 0): 0, (0, 1): 1, (0, 2): 2, (1, 0): 3, (1, 1): 4,
                   (1, 2): 5, (2, 0): 6, (2, 1): 7, (2, 2): 8}
        res = CP.extract_patches(row["change_tif"], min_pixels=9)

        worst = 0.0
        for (i, j), code in code_of.items():
            mat_area = float(matrix[i][j])
            if mat_area <= 0:
                continue
            got = res["all_type_area_km2"].get(code, 0.0)   # 含被剔除
            rel = abs(got - mat_area) / mat_area
            worst = max(worst, rel)
            check(f"code={code} 面积对账", rel < 0.01,
                  f"斑块 {got:.4f} vs 矩阵 {mat_area:.4f} (差 {rel*100:.3f}%)")
        check("全部类型最大相对差 <1%", worst < 0.01, f"{worst*100:.3f}%")
        check("存在可展示斑块", len(res["patches"]) > 0, f"{len(res['patches'])} 个")
        check("斑块含质心坐标", all("centroid" in p and len(p["centroid"]) == 2
                                    for p in res["patches"]), "")

    print("\n" + "=" * 58)
    if issues:
        print(f"失败 {len(issues)} 项：" + "、".join(issues))
        raise SystemExit(1)
    print("变化斑块提取测试通过")


if __name__ == "__main__":
    main()
