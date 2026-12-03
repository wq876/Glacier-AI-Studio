# -*- coding: utf-8 -*-
"""阶段B 红-绿：数据质量检查（10项 / 三态 / 基于8band真实配置）。

运行：D:/Miniconda_3/envs/gee/python.exe scripts/test_quality.py
"""
import sys
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import quality as Q
from app.ml import config as C

TMP = ROOT / "data" / "_test_quality"
TMP.mkdir(exist_ok=True)
issues = []


def check(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + (("  → " + detail) if detail else ""))
    if not ok:
        issues.append(name)


def make_tif(path, bands, crs="EPSG:4326", res=0.00009, nodata_frac=0):
    h = w = 64
    arr = np.stack([np.full((h, w), v, dtype=np.float32) for v in bands])
    if nodata_frac:
        arr[:, :int(h * w * nodata_frac)] = 0
    with rasterio.open(path, "w", driver="GTiff", height=h, width=w, count=len(bands),
                       dtype="float32", crs=crs, transform=from_origin(85, 43, res, res)) as dst:
        dst.write(arr)
    return path


def main():
    print("=" * 60)
    print(f"数据质量检查测试（当前 profile={C.MODEL_PROFILE}, {C.IN_CHANNELS}波段）")
    print("=" * 60)

    # 1 正常 8band 影像 → 应 PASS（或仅无害 WARNING）
    mean_vals = [float(m[0][0]) for m in C.GLOBAL_MEAN]
    good = make_tif(TMP / "good.tif", mean_vals)
    r = Q.check_image(good, profile=C.MODEL_PROFILE)
    print(f"  正常影像: {r['verdict']}  checks={len(r['checks'])}")
    check("10 项检查齐全", len(r["checks"]) == 10, f"n={len(r['checks'])}")
    check("正常影像不被 BLOCK", r["verdict"] != "BLOCKED", r["verdict"])

    # 2 波段数错误（16 波段喂给 8band 模型profile）→ 关键检查
    vals16 = [float(C.GLOBAL_MEAN[i % C.IN_CHANNELS][0][0]) for i in range(16)]
    wrong_bands = make_tif(TMP / "wrong_bands.tif", vals16)
    r2 = Q.check_image(wrong_bands, profile=C.MODEL_PROFILE)
    band_check = [c for c in r2["checks"] if c["item"] == "band_count"]
    check("波段数检查存在", len(band_check) == 1, str(band_check))
    # 16 波段对 8band profile 是可接受的（推理会抽子集），不应 BLOCKED
    check("16波段源对8band模型不误判BLOCKED", r2["verdict"] != "BLOCKED", r2["verdict"])

    # 3 波段数不足（3 波段）→ 必须 BLOCKED
    few = make_tif(TMP / "few_bands.tif", mean_vals[:3])
    r3 = Q.check_image(few, profile=C.MODEL_PROFILE)
    check("波段不足被 BLOCKED", r3["verdict"] == "BLOCKED", r3["verdict"])

    # 4 错误 CRS（无 CRS）→ BLOCKED
    no_crs = TMP / "no_crs.tif"
    with rasterio.open(no_crs, "w", driver="GTiff", height=64, width=64, count=8,
                       dtype="float32", transform=from_origin(85, 43, 0.00009, 0.00009)) as dst:
        dst.write(np.stack([np.full((64, 64), v, dtype=np.float32) for v in mean_vals]))
    r4 = Q.check_image(no_crs, profile=C.MODEL_PROFILE)
    crs_check = [c for c in r4["checks"] if c["item"] == "crs"]
    check("CRS 缺失被检查", len(crs_check) == 1 and crs_check[0]["status"] == "BLOCKED", str(crs_check))

    # 5 高 NoData 比例 → WARNING 或 BLOCKED（不能 PASS）
    nodata = make_tif(TMP / "nodata.tif", mean_vals, nodata_frac=0.6)
    r5 = Q.check_image(nodata, profile=C.MODEL_PROFILE)
    nd_check = [c for c in r5["checks"] if c["item"] == "nodata_ratio"]
    check("高NoData被标记", nd_check and nd_check[0]["status"] != "PASS", str(nd_check))

    # 6 PROCESSING_BASELINE 05.00 → BLOCKED（回归 S2 基线修复）
    r6 = Q.check_image(good, profile=C.MODEL_PROFILE,
                       meta={"processing_baseline": "05.00"})
    bl_check = [c for c in r6["checks"] if c["item"] == "processing_baseline"]
    check("05.00基线被BLOCKED", bl_check and bl_check[0]["status"] == "BLOCKED", str(bl_check))
    r6b = Q.check_image(good, profile=C.MODEL_PROFILE,
                        meta={"processing_baseline": "02.14"})
    bl2 = [c for c in r6b["checks"] if c["item"] == "processing_baseline"]
    check("02.14基线不被BLOCKED", bl2 and bl2[0]["status"] != "BLOCKED", str(bl2))

    # 7 全部检查项名称齐全（用户列的10项）
    items = {c["item"] for c in r["checks"]}
    expect = {"band_count", "band_order", "value_range", "crs", "resolution",
              "nodata_ratio", "aoi_coverage", "capture_time",
              "processing_baseline", "model_config"}
    check("10项名称与用户要求一致", expect.issubset(items), f"缺 {expect - items}")

    # 8 16波段源：value_range 必须按 SRC_IDX16 抽取（不能读前8波段误报）
    #    构造：SRC_IDX16 位置 = 训练均值（正常），其余位置 = 悬殊值（模拟 MSK/glcm）
    if C.IN_CHANNELS == 8 and len(C.SRC_IDX16) == 8:
        vals16 = [9000.0] * 16                      # 无关通道给悬殊值
        for j, si in enumerate(C.SRC_IDX16):
            vals16[si] = float(C.GLOBAL_MEAN[j][0][0])
        src16 = make_tif(TMP / "sem16.tif", vals16)
        r8 = Q.check_image(src16, profile=C.MODEL_PROFILE)
        vr = [c for c in r8["checks"] if c["item"] == "value_range"]
        check("16波段源按SRC_IDX16取样不误报", vr and vr[0]["status"] == "PASS",
              vr[0]["detail"] if vr else "缺检查项")
        # 反证：若读前8波段（错误做法），第6-8通道=9000 会误报
        check("反证：前8波段取样会误报", any(
            abs(9000.0 - float(np.asarray(C.GLOBAL_MEAN[i]).reshape(-1)[0]))
            > 4 * float(np.asarray(C.GLOBAL_STD[i]).reshape(-1)[0])
            for i in range(5, 8)), "构造需保证悬殊")

    print("\n" + "=" * 60)
    if issues:
        print(f"发现 {len(issues)} 个问题：" + "、".join(issues))
        raise SystemExit(1)
    print("数据质量检查测试全部通过")


if __name__ == "__main__":
    main()
