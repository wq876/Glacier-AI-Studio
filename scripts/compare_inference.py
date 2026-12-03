# -*- coding: utf-8 -*-
"""M2 验收：平台推理 vs 原 postprocess.py 核心推理段，逐像元一致性对比。

对比范围：归一化 → padding → 256滑窗/stride128 → 3路TTA → Hanning加权
         → 阈值过滤 → EC=32边缘裁剪（即模型输出概率图与 argmax 分类）。
不对比：8 阶段后处理。原因：原脚本后处理强依赖 RGI shp（本机无）且
        原 main() 有 UNetPlusPlus_Raw 未定义 bug；后处理正确性由 M1 的
        post=True/False 指标变化间接验证。

原脚本权重 UNetPlusPlus_Raw(16,3) 与平台 UNetPPDeep(block=none) 的
state_dict 100% 严格兼容（实测 124 keys），因此用同一权重对象对比是公平的。

运行：D:/Miniconda_3/envs/gee/python.exe scripts/compare_inference.py
"""
import sys
from pathlib import Path

import numpy as np
import torch
import rasterio

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.ml import InferenceService
from app.ml import config as C
from app.ml.postprocess import hanning_window_2d

DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")


def original_core_infer(img_tif, model):
    """忠实复刻 tools/postprocess.py:493-565 的核心推理段。"""
    with rasterio.open(img_tif) as src:
        img_origin = src.read()[:16].astype(np.float32)
    img_origin = np.nan_to_num(img_origin, nan=0.0)
    H, W = img_origin.shape[1], img_origin.shape[2]

    norm = np.clip((img_origin - C.GLOBAL_MEAN) / C.GLOBAL_STD, -3.0, 3.0)
    IS, ST, EC = C.INPUT_SIZE, C.STRIDE, C.EDGE_CROP
    pad_m = IS // 2
    extra_h = ST - ((H + 2 * pad_m) % ST) if (H + 2 * pad_m) % ST != 0 else 0
    extra_w = ST - ((W + 2 * pad_m) % ST) if (W + 2 * pad_m) % ST != 0 else 0
    pt, pb = pad_m, pad_m + extra_h
    pl, pr = pad_m, pad_m + extra_w
    img_pad = np.pad(norm, ((0, 0), (pt, pb), (pl, pr)), mode="constant", constant_values=0)
    _, Hp, Wp = img_pad.shape

    prob_map = np.zeros((3, Hp, Wp), dtype=np.float32)
    weight_map = np.zeros((Hp, Wp), dtype=np.float32)
    wk = hanning_window_2d(IS)
    ys = list(range(0, Hp - IS + 1, ST))
    xs = list(range(0, Wp - IS + 1, ST))
    with torch.no_grad():
        for y in ys:
            for x in xs:
                patch = torch.from_numpy(img_pad[:, y:y + IS, x:x + IS]).unsqueeze(0).to(DEVICE)
                p1 = torch.softmax(model(patch)[0], 1)
                p2 = torch.flip(torch.softmax(model(torch.flip(patch, [3]))[0], 1), [3])
                p3 = torch.flip(torch.softmax(model(torch.flip(patch, [2]))[0], 1), [2])
                avg = (p1 * 0.5 + p2 * 0.25 + p3 * 0.25).cpu().numpy()[0]
                prob_map[:, y:y + IS, x:x + IS] += avg * wk
                weight_map[y:y + IS, x:x + IS] += wk
    weight_map[weight_map == 0] = 1e-6
    final_prob = (prob_map / weight_map)[:, pt:pt + H, pl:pl + W]

    pt_t = torch.from_numpy(final_prob).to(DEVICE)
    pred = torch.argmax(pt_t, dim=0).byte()
    pred[(pred == 1) & (pt_t[1] <= C.ICE_CONF_THRESH)] = 0
    pred[(pred == 2) & (pt_t[2] <= C.DEBRIS_CONF_THRESH)] = 0
    pred = pred.cpu().numpy()
    if EC > 0 and H > 2 * EC and W > 2 * EC:
        pred = pred[EC:H - EC, EC:W - EC]
        final_prob = final_prob[:, EC:H - EC, EC:W - EC]
    return pred, final_prob


def main():
    print("=" * 64)
    print("M2 验收：平台推理 vs 原 postprocess.py 核心段 逐像元对比")
    print("=" * 64)
    img_dir = C.TRAIN_DIR / "all_images"
    tests = ["KLKL_10301.tif", "yaNong_9503.tif"]
    tests = [img_dir / t for t in tests if (img_dir / t).exists()]
    if not tests:
        tests = sorted(img_dir.glob("*.tif"))[:2]

    for tf in tests:
        print(f"\n--- {tf.name} ---")
        # 1) 原脚本核心段（用平台加载的模型对象，权重同一份）
        svc = InferenceService(ckpt_path=C.CKPT_PATH, lazy=False)
        pred_orig, prob_orig = original_core_infer(tf, svc.model)
        del svc
        torch.cuda.empty_cache()

        # 2) 平台推理（apply_post=False，只到 argmax）
        svc2 = InferenceService(ckpt_path=C.CKPT_PATH, lazy=False)
        r = svc2.infer(tf, rgi_shp=None, apply_post=False, progress_cb=None)
        pred_plat = r["pred"]
        prob_plat = r["final_prob"]
        del svc2
        torch.cuda.empty_cache()

        if pred_orig.shape != pred_plat.shape:
            print(f"  形状不一致：原 {pred_orig.shape} vs 平台 {pred_plat.shape}")
            continue

        # 3) 逐像元对比
        cls_diff = int((pred_orig != pred_plat).sum())
        cls_total = pred_orig.size
        prob_abs_max = float(np.abs(prob_orig - prob_plat).max())
        prob_abs_mean = float(np.abs(prob_orig - prob_plat).mean())
        # 最大概率值对应类别是否一致（判定概率图整体等价）
        argmax_orig = np.argmax(prob_orig, axis=0)
        argmax_plat = np.argmax(prob_plat, axis=0)
        raw_argmax_diff = int((argmax_orig != argmax_plat).sum())

        print(f"  分类图：{cls_total:,} 像元中差异 {cls_diff:,} ({cls_diff/cls_total*100:.4f}%)")
        print(f"  阈值前 argmax 差异：{raw_argmax_diff:,} ({raw_argmax_diff/cls_total*100:.4f}%)")
        print(f"  概率图绝对误差：max={prob_abs_max:.3e} mean={prob_abs_mean:.3e}")

        if cls_diff == 0 and prob_abs_max < 1e-4:
            print("  ✅ 完全一致（逐像元 0 差异，概率图误差 < 1e-4）")
        elif cls_diff / cls_total < 0.001 and prob_abs_max < 1e-3:
            print("  ✅ 实质一致（差异 < 0.1%，概率误差 < 1e-3，可归因于浮点/TTA 顺序）")
        else:
            print(f"  ⚠️ 差异偏大，需排查")


if __name__ == "__main__":
    main()
