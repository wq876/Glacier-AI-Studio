# -*- coding: utf-8 -*-
"""方案 A 实图抽查：直接对框选窗口推理，不做内侧裁边。"""
import os
import sys
from pathlib import Path

os.environ.setdefault("GLACIER_MODEL_PROFILE", "16band")

import numpy as np
import rasterio
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.ml import InferenceService, config as C

OUT = ROOT / "data" / "_review" / "plan_a"
TS = ROOT / "data" / "uploads" / "TS_101.tif"
ZDN = ROOT / "data" / "uploads" / "ZDN_demo.tif"


def _rgb_preview(path, crop):
    y0, y1, x0, x1 = crop
    with rasterio.open(path) as src:
        rgb = src.read(
            [3, 2, 1], window=((y0, y1), (x0, x1))
        ).astype(np.float32)
    out = np.zeros((3, rgb.shape[1], rgb.shape[2]), dtype=np.uint8)
    for i in range(3):
        vals = rgb[i][rgb[i] > 0]
        lo, hi = np.percentile(vals, [2, 98]) if vals.size > 20 else (0, 4000)
        if hi <= lo:
            hi = lo + 1
        out[i] = np.clip((rgb[i] - lo) / (hi - lo) * 255, 0, 255).astype(np.uint8)
    return out


def _overlay(rgb, class_tif):
    with rasterio.open(class_tif) as src:
        cls = src.read(1)
    out = rgb.copy()
    out[:, cls == 1] = (0.35 * out[:, cls == 1] + 0.65 * np.array([56, 189, 248])[:, None])
    out[:, cls == 2] = (0.35 * out[:, cls == 2] + 0.65 * np.array([251, 146, 60])[:, None])
    return np.clip(out, 0, 255).astype(np.uint8)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    svc = InferenceService(lazy=True)
    svc.load()
    cases = [
        ("TS-01", TS, (140, 360, 140, 360)),
        ("TS-02", TS, (240, 460, 100, 320)),
        ("ZDN-01", ZDN, (360, 660, 360, 660)),
    ]
    panels = []
    for name, path, crop in cases:
        class_tif = OUT / f"{name}_class.tif"
        result = svc.infer(
            path, output_tif=class_tif, crop=crop,
            auto_rgi=False, apply_post=True,
        )
        rgb = _rgb_preview(path, crop)
        over = _overlay(rgb, class_tif)
        h, w = rgb.shape[1], rgb.shape[2]
        canvas = Image.new("RGB", (w * 2 + 18, h + 32), (7, 13, 24))
        canvas.paste(Image.fromarray(np.moveaxis(rgb, 0, -1)), (0, 32))
        canvas.paste(Image.fromarray(np.moveaxis(over, 0, -1)), (w + 18, 32))
        draw = ImageDraw.Draw(canvas)
        draw.text((8, 8), f"{name}  input {w}x{h}", fill=(210, 225, 240))
        draw.text((w + 26, 8), f"prediction {result['output_shape'][1]}x{result['output_shape'][0]}", fill=(210, 225, 240))
        # 结果覆盖框边缘：验证输出不会相对输入窗口内缩
        for box in ((0, 32, w - 1, h + 31), (w + 18, 32, w * 2 + 17, h + 31)):
            draw.rectangle(box, outline=(34, 211, 238), width=2)
        panels.append(canvas)

    width = max(p.width for p in panels)
    height = sum(p.height for p in panels) + 12 * (len(panels) - 1)
    sheet = Image.new("RGB", (width, height), (7, 13, 24))
    y = 0
    for panel in panels:
        sheet.paste(panel, (0, y))
        y += panel.height + 12
    sheet.save(OUT / "plan_a_contact_sheet.png")
    print(f"PASS plan A inference: {OUT / 'plan_a_contact_sheet.png'}")


if __name__ == "__main__":
    main()
