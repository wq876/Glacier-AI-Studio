# -*- coding: utf-8 -*-
"""区域级推理验证：513x512 整幅 + 大图窗口裁剪，并校验地理参考。

验证点：
1. 非 256 整数倍尺寸（513x512）能正确 padding/滑窗/裁剪
2. 输出 tif 的 transform 与输入对应区域对齐（EC 裁剪后不偏移）
3. 大图 crop 窗口推理能跑通
"""
import sys
from pathlib import Path

import numpy as np
import rasterio

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.ml import InferenceService
from app.ml import config as C
from app.stats import area_stats

DATA = ROOT / "data"


def check_transform(input_tif, output_tif, crop=None, ec_expected=None):
    """校验输出 tif 的地理范围是否等于输入对应区域减去 EC 边缘。"""
    with rasterio.open(input_tif) as s:
        if crop:
            y0, y1, x0, x1 = crop
            win_t = s.window_transform(((y0, y1), (x0, x1)))
            src_bounds = rasterio.transform.array_bounds(y1 - y0, x1 - x0, win_t)
        else:
            src_bounds = tuple(s.bounds)
        res = s.res
    with rasterio.open(output_tif) as d:
        out_bounds = tuple(d.bounds)
        out_res = d.res
    ec = ec_expected or 0
    # 期望输出范围：输入范围向内缩 ec 像元
    exp = (src_bounds[0] + ec * res[0], src_bounds[1] + ec * abs(res[1]),
           src_bounds[2] - ec * res[0], src_bounds[3] - ec * abs(res[1]))
    err = max(abs(a - b) for a, b in zip(exp, out_bounds))
    return {"src_bounds": src_bounds, "out_bounds": out_bounds,
            "expected": exp, "max_err_deg": err,
            "res_deg": res, "max_err_m": err * 111000}


def main():
    svc = InferenceService(lazy=True)
    svc.load()
    print(f"device={svc.device}\n")

    # --- 用例1：TS_101 整幅 513x512 ---
    ts = Path(r"F:\16Bands\TS\TS_101.tif")
    if ts.exists():
        print("=" * 60)
        print(f"[用例1] 整幅 {ts.name} (513x512，非256整数倍)")
        out = DATA / "TS_101_pred.tif"
        r = svc.infer(ts, output_tif=out, auto_rgi=True, progress_cb=None)
        print(f"  输出 shape={r['output_shape']} 用时={r['elapsed_seconds']:.1f}s")
        print(f"  RGI: {r['rgi_used']}")
        print(f"  统计: {r['stats']['pixel_counts']} 表碛占比={r['stats']['debris_ratio']*100:.1f}%")
        chk = check_transform(ts, out, ec_expected=C.EDGE_CROP)
        print(f"  地理参考校验: 期望={tuple(round(x,4) for x in chk['expected'])}")
        print(f"                实际={tuple(round(x,4) for x in chk['out_bounds'])}")
        print(f"                最大误差={chk['max_err_m']:.2f} m")
        print("  ✅ 地理参考正确" if chk["max_err_m"] < 1.0 else "  ⚠️ 地理参考偏移！")
        st = area_stats(out)
        print(f"  面积: 冰川={st['glacier_area_km2']} km² 裸冰={st['bare_ice_area_km2']} 表碛={st['debris_area_km2']}")
        print(f"  双方法差异={st['rel_diff_pct']}%")

    # --- 用例2：KLKL 大图 1024x1024 窗口 ---
    big = Path(r"F:\16Bands\261030add\KLKL_add-02.tif")
    if big.exists():
        print("\n" + "=" * 60)
        print(f"[用例2] 大图窗口 {big.name} crop=(2000,3024,1000,2024)")
        crop = (2000, 3024, 1000, 2024)  # 1024x1024（KLKL 宽2311 高7061，x勿越界）
        out = DATA / "KLKL_02_1024_pred.tif"
        r = svc.infer(big, output_tif=out, crop=crop, auto_rgi=True, progress_cb=None)
        print(f"  输出 shape={r['output_shape']} 用时={r['elapsed_seconds']:.1f}s")
        print(f"  RGI: {r['rgi_used']}")
        print(f"  统计: {r['stats']['pixel_counts']}")
        chk = check_transform(big, out, crop=crop, ec_expected=C.EDGE_CROP)
        print(f"  地理参考最大误差={chk['max_err_m']:.2f} m")
        print("  ✅ 地理参考正确" if chk["max_err_m"] < 1.0 else "  ⚠️ 地理参考偏移！")


if __name__ == "__main__":
    main()
