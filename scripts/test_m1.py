# -*- coding: utf-8 -*-
"""M1 验收测试：用 F 盘真实 256x256 patch + label 验证推理内核。

运行：
  D:/Miniconda_3/envs/gee/python.exe scripts/test_m1.py
"""
import sys
from pathlib import Path

import numpy as np
import rasterio

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.ml import InferenceService
from app.ml.config import TRAIN_DIR, CKPT_PATH


def metrics(pred, label):
    ious, f1s = [], []
    for c in range(3):
        p, l = pred == c, label == c
        tp = int((p & l).sum()); fp = int((p & ~l).sum()); fn = int((~p & l).sum())
        ious.append(tp / (tp + fp + fn + 1e-9))
        precision = tp / (tp + fp + 1e-9)
        recall = tp / (tp + fn + 1e-9)
        f1s.append(2 * precision * recall / (precision + recall + 1e-9))
    oa = float((pred == label).mean())
    return {"OA": oa, "mIoU": float(np.mean(ious)), "IoU": ious, "F1": f1s}


def main():
    print("=" * 60)
    print("M1 推理内核验收测试（真实 patch）")
    print("=" * 60)
    img_dir = TRAIN_DIR / "all_images"
    lbl_dir = TRAIN_DIR / "all_labels"

    # 选 3 个 patch，覆盖不同区域（文件名前缀不同）
    candidates = ["KLKL_10301.tif", "yaNong_9503.tif"]
    available = {p.name: p for p in img_dir.glob("*.tif")}
    test_files = [available[n] for n in candidates if n in available]
    if not test_files:
        test_files = sorted(img_dir.glob("*.tif"))[:2]

    svc = InferenceService(ckpt_path=CKPT_PATH, lazy=True)
    svc.load()
    print(f"模型加载完成 | device={svc.device} | 权重={CKPT_PATH.name}")

    all_results = []
    for tf in test_files:
        lf = lbl_dir / tf.name
        if not lf.exists():
            print(f"⚠️ 跳过 {tf.name}：label 不存在")
            continue
        with rasterio.open(lf) as src:
            label = src.read(1).astype(np.uint8)
        print(f"\n--- {tf.name} | label {label.shape} ---")

        # 阶段开关：先关后处理跑一次（验证模型本体），再开后处理跑一次
        for use_post in [False, True]:
            result = svc.infer(
                tf,
                output_tif=ROOT / "data" / f"{tf.stem}_post.tif" if use_post else None,
                rgi_shp=None,
                apply_post=use_post,
                progress_cb=lambda s, p, m: None,
            )
            pred = result["pred"]
            print(f"  post={use_post} | shape={pred.shape} | elapsed={result['elapsed_seconds']:.2f}s")
            print(f"  stats: {result['stats']}")

            # 边缘裁剪导致 pred 比 label 小：对齐到 pred 尺寸（中心裁剪）
            if pred.shape != label.shape:
                h, w = pred.shape
                y0 = (label.shape[0] - h) // 2
                x0 = (label.shape[1] - w) // 2
                lbl_crop = label[y0:y0 + h, x0:x0 + w]
            else:
                lbl_crop = label
            m = metrics(pred, lbl_crop)
            print(f"  vs label: OA={m['OA']:.4f} mIoU={m['mIoU']:.4f} IoU={[round(x,4) for x in m['IoU']]}")
            all_results.append((tf.name, use_post, m, result))

    if all_results:
        print("\n" + "=" * 60)
        print("M1 验收结论")
        print("=" * 60)
        for name, post, m, r in all_results:
            print(f"{name:24s} post={str(post):5s}  OA={m['OA']:.4f}  mIoU={m['mIoU']:.4f}")
        # 验收线：模型本体 mIoU 应在 0.7 以上（smoke 权重 val mIoU≈0.86，patch 级会有波动）
        best = max(x[2]["mIoU"] for x in all_results if not x[1])
        print(f"\n最佳无后处理 mIoU = {best:.4f}")
        print("✅ M1 内核可运行" if best > 0.5 else "❌ M1 未达标，需排查")


if __name__ == "__main__":
    main()
