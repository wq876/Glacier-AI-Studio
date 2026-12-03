# -*- coding: utf-8 -*-
"""P0-② 核验：change 接口 bounds 统一为 EPSG:4326。

缺陷：/api/tasks/{tid}/change 原样返回 change_tif 原生 CRS 的 bounds，
前端当地理坐标用 → 投影影像（UTM）会飞到非法经纬度黑屏。

运行：D:/Miniconda_3/envs/gee/python.exe scripts/test_bounds_crs.py
"""
import sys
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.main import _bounds_4326

TMP = ROOT / "data" / "_test_bounds"
TMP.mkdir(exist_ok=True)
issues = []


def check(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + (("  → " + detail) if detail else ""))
    if not ok:
        issues.append(name)


def main():
    # 1) 地理坐标 tif：bounds 保持不变
    p1 = TMP / "geo.tif"
    with rasterio.open(p1, "w", driver="GTiff", width=20, height=20, count=1,
                       dtype="uint8", crs="EPSG:4326", nodata=255,
                       transform=from_origin(80.05, 42.18, 0.001, 0.001)) as d:
        d.write(np.zeros((20, 20), dtype="uint8")[None])
    b1 = _bounds_4326(p1)
    check("4326 成果 bounds 原样", b1 and abs(b1[0] - 80.05) < 1e-6 and abs(b1[3] - 42.18) < 1e-6,
          str([round(v, 4) for v in b1]) if b1 else "None")

    # 2) UTM 投影 tif：bounds 必须转换为经纬度（约 80.05E/42.18N）
    from pyproj import Transformer
    tr = Transformer.from_crs("EPSG:4326", "EPSG:32645", always_xy=True)
    x0, y0 = tr.transform(80.05, 42.18)          # 左上角 → UTM 米
    p2 = TMP / "utm.tif"
    with rasterio.open(p2, "w", driver="GTiff", width=20, height=20, count=1,
                       dtype="uint8", crs="EPSG:32645", nodata=255,
                       transform=from_origin(x0, y0, 90.0, 90.0)) as d:
        d.write(np.zeros((20, 20), dtype="uint8")[None])
    b2 = _bounds_4326(p2)
    ok = (b2 is not None
          and 79.9 < b2[0] < 80.2 and 41.9 < b2[1] < 42.2
          and 79.9 < b2[2] < 80.2 and 41.9 < b2[3] < 42.2)
    check("UTM 成果 bounds 已转经纬度", ok, str([round(v, 4) for v in b2]) if b2 else "None")
    check("UTM 不再返回米制坐标", b2 and max(abs(v) for v in b2) < 180,
          f"max|bound|={max(abs(v) for v in b2):.1f}" if b2 else "None")

    # 3) 不存在文件 → None（不抛异常）
    check("缺文件返回 None", _bounds_4326(TMP / "nope.tif") is None, "")

    print("\n" + "=" * 56)
    if issues:
        print(f"失败 {len(issues)} 项：" + "、".join(issues))
        raise SystemExit(1)
    print("bounds CRS 转换测试通过")


if __name__ == "__main__":
    main()
