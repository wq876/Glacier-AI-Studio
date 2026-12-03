# -*- coding: utf-8 -*-
"""验证框选区域推理：输出尺寸应等于用户框选尺寸（不丢边缘），且地理参考正确。

同时验证区域大小限制。
运行：D:/Miniconda_3/envs/gee/python.exe scripts/test_crop_edge.py
"""
import sys
from pathlib import Path

import rasterio

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.ml import InferenceService
from app.ml import config as C

BIG = Path(r"F:\16Bands\261030add\KLKL_add-02.tif")
DATA = ROOT / "data"


def main():
    svc = InferenceService(lazy=True)
    svc.load()

    # ---- 用例1：大图上框选 200×200，期望输出 200×200（完整保留，不丢 64px 边） ----
    crop = (2000, 2200, 1000, 1200)  # 200 行 × 200 列
    with rasterio.open(BIG) as s:
        T = s.transform
        exp_bounds = (T.c + crop[2] * T.a, T.f + crop[1] * T.e,
                      T.c + crop[3] * T.a, T.f + crop[0] * T.e)
    out = DATA / "_test_crop200.tif"
    r = svc.infer(BIG, output_tif=out, crop=crop, auto_rgi=True, progress_cb=None)
    H, W = r["output_shape"]
    print(f"[用例1] crop 200×200 → 输出 {W}×{H}")
    with rasterio.open(out) as d:
        b = d.bounds
        err = max(abs(b[0]-exp_bounds[0]), abs(b[1]-exp_bounds[1]),
                  abs(b[2]-exp_bounds[2]), abs(b[3]-exp_bounds[3]))
        err_m = err * 111000
    ok_size = (W == 200 and H == 200)
    print(f"  尺寸完整: {'✅' if ok_size else '❌ 期望 200×200'}")
    print(f"  地理参考误差: {err_m:.2f} m {'✅' if err_m < 1 else '❌'}")
    print(f"  用时 {r['elapsed_seconds']:.1f}s | 分类像素 {r['stats']['pixel_counts']}")

    # ---- 用例2：超限区域应被拒绝（上限见 C.MAX_REGION_SIDE，当前 8192）----
    too_big = (0, C.MAX_REGION_SIDE + 800, 0, C.MAX_REGION_SIDE + 800)
    try:
        svc.infer(BIG, crop=too_big, auto_rgi=False, progress_cb=None)
        raise AssertionError(
            f"[用例2] ❌ 超大区域未被拒绝（应 > {C.MAX_REGION_SIDE} 单边即报错）")
    except ValueError as e:
        print(f"[用例2] ✅ 超大区域被拒绝：{str(e)[:80]}")

    # ---- 用例3：整幅小图仍正常（TS_101 513×512 < MAX_REGION_SIDE）----
    small = Path(r"F:\16Bands\TS\TS_101.tif")
    r3 = svc.infer(small, auto_rgi=False, progress_cb=None)
    print(f"[用例3] 整幅 513×512 → 输出 {r3['output_shape'][1]}×{r3['output_shape'][0]}"
          f"（整幅模式保留原有 EC 裁剪，属预期）")

    out.unlink(missing_ok=True)
    print("\n完成")


if __name__ == "__main__":
    main()
