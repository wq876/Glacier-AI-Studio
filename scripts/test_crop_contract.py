# -*- coding: utf-8 -*-
"""无模型依赖的裁边契约测试：方案 A 直接读取框选范围并以相同尺寸写出。"""
import sys
import tempfile
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.ml import InferenceService
from app.ml import config as C


def main():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        src_path = tmp / "synthetic_8band.tif"
        out_path = tmp / "cropped_class.tif"
        transform = from_origin(80.0, 42.1, 0.0001, 0.0001)
        bands = np.zeros((C.IN_CHANNELS, 420, 420), dtype=np.float32)
        bands[C.IDX_DEM] = 4300
        bands[C.IDX_SLOPE] = 12
        with rasterio.open(
            src_path, "w", driver="GTiff", width=420, height=420,
            count=C.IN_CHANNELS, dtype="float32", crs="EPSG:4326",
            transform=transform,
        ) as dst:
            dst.write(bands)

        crop = (100, 150, 120, 180)  # y0,y1,x0,x1 = 50×60
        svc = InferenceService(lazy=True)
        svc.device = "cpu"
        svc.load = lambda: None

        def fake_predict(norm, progress_cb=None, stage_offset=0.0, stage_span=1.0):
            h, w = norm.shape[1], norm.shape[2]
            assert (h, w) == (50, 60), (h, w)  # 方案 A：不读取选区外上下文
            pred = np.zeros((h, w), dtype=np.uint8)
            pred[2:-2, 2:-2] = 1
            prob = np.zeros((3, h, w), dtype=np.float32)
            prob[1] = 1.0
            return pred, prob

        svc.predict_tile = fake_predict
        result = svc.infer(
            src_path, output_tif=out_path, crop=crop,
            apply_post=False, auto_rgi=False,
        )

        expected_bounds = (
            transform.c + crop[2] * transform.a,
            transform.f + crop[1] * transform.e,
            transform.c + crop[3] * transform.a,
            transform.f + crop[0] * transform.e,
        )
        assert result["output_shape"] == [50, 60], result["output_shape"]
        with rasterio.open(out_path) as dst:
            assert (dst.height, dst.width) == (50, 60)
            assert max(abs(a - b) for a, b in zip(dst.bounds, expected_bounds)) < 1e-9
    print("PASS crop contract")


if __name__ == "__main__":
    main()
