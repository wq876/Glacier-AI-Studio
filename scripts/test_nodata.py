# -*- coding: utf-8 -*-
"""P0-① 红-绿：分类图 nodata 语义统一（255=无效 / 0=背景）。

真实缺陷（实测 result#38）：分类图 nodata=0，而 change 用 !=255 判有效，
导致 nodata/mask 外区域被当作"背景"类 → 假"背景↔冰川"转移 0.82km²。

约定（修复后）：
- 分类图：0=背景、1=裸冰、2=表碛、255=无效（mask 外/nodata）
- change：valid = (a<=2)&(b<=2)；reproject 无源区域填 255
- area_stats：background(0) 是真实类，nodata(255) 单独统计

运行：D:/Miniconda_3/envs/gee/python.exe scripts/test_nodata.py
"""
import sys
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import change as CH
from app.stats.area import area_stats

TMP = ROOT / "data" / "_test_nodata"
TMP.mkdir(exist_ok=True)
issues = []


def check(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + (("  → " + detail) if detail else ""))
    if not ok:
        issues.append(name)


def write_tif(path, arr, lon0, lat0, res=0.001):
    h, w = arr.shape
    profile = dict(driver="GTiff", width=w, height=h, count=1, dtype="uint8",
                   crs="EPSG:4326", nodata=255,
                   transform=from_origin(lon0, lat0, res, res), compress="lzw")
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(arr.astype(np.uint8), 1)


def main():
    # ========== 场景1：同几何，含 255 无效区 ==========
    a = np.zeros((20, 20), dtype=np.uint8)
    a[5:15, 5:15] = 1        # 裸冰 10x10
    a[:, 18:] = 255          # 右侧 2 列无效
    b = a.copy()
    b[0:5, 0:5] = 2          # 背景新增表碛（真实变化）
    p1, p2 = TMP / "nodata_t1.tif", TMP / "nodata_t2.tif"
    write_tif(p1, a, 80.0, 42.2)
    write_tif(p2, b, 80.0, 42.2)
    r = CH.detect_change(p1, p2)
    pc = np.array(r["pixel_counts"])
    valid_expected = 20 * 18  # 排除 2 列无效
    check("有效像元不含255区", r["valid_pixels"] == valid_expected,
          f"valid={r['valid_pixels']} expect={valid_expected}")
    check("255区不计入矩阵（总像元守恒）", int(pc.sum()) == valid_expected,
          f"sum={int(pc.sum())}")
    check("真实背景→表碛被检出", pc[0, 2] == 25, f"{pc[0,2]}")
    check("无效区未产生假背景转移",
          pc[0, 1] == 0 and pc[1, 0] == 0 and pc[0, 0] == valid_expected - 100 - 25,
          f"背景→裸冰={pc[0,1]} 裸冰→背景={pc[1,0]} 背景→背景={pc[0,0]}")

    # ========== 场景2：几何不一致，T2 范围小于 T1 ==========
    big = np.ones((40, 40), dtype=np.uint8)          # 全裸冰
    small = np.ones((20, 20), dtype=np.uint8)        # 全裸冰，仅覆盖 T1 左上 1/4
    p3, p4 = TMP / "nodata_big.tif", TMP / "nodata_small.tif"
    write_tif(p3, big, 80.0, 42.2)
    write_tif(p4, small, 80.0, 42.2)                 # 起点相同，范围小
    r2 = CH.detect_change(p3, p4)
    pc2 = np.array(r2["pixel_counts"])
    # 关键：T2 覆盖外必须 255（无效），不能被当作"背景"产生"裸冰→背景"
    check("几何不一致时不产生假'裸冰→背景'", pc2[1, 0] == 0,
          f"裸冰→背景={pc2[1,0]} 像素（修复前≈1200）")
    check("几何不一致时 valid 仅覆盖 T2 有效区", r2["valid_pixels"] == 400,
          f"valid={r2['valid_pixels']} expect=400")
    check("稳定裸冰=重叠区", pc2[1, 1] == 400, f"{pc2[1,1]}")

    # ========== 场景3：area_stats 区分背景与无效 ==========
    p5 = TMP / "nodata_area.tif"
    arr = np.zeros((10, 10), dtype=np.uint8)
    arr[0:5, :] = 1      # 裸冰 50
    arr[5, :] = 2        # 表碛 10
    arr[:, 8:] = 255     # 无效 20
    write_tif(p5, arr, 80.0, 42.2)
    st = area_stats(p5)
    cls = st["per_class_area_km2"]
    check("background 为真实背景面积(非0)", cls["background"] > 0,
          f"background={cls['background']}")
    check("nodata_pixels 准确=20", st["nodata_pixels"] == 20, f"{st['nodata_pixels']}")
    check("valid 像元=80", st["total_valid_pixels"] == 80, f"{st['total_valid_pixels']}")

    print("\n" + "=" * 58)
    if issues:
        print(f"失败 {len(issues)} 项：" + "、".join(issues))
        raise SystemExit(1)
    print("nodata 语义统一测试通过")


if __name__ == "__main__":
    main()
