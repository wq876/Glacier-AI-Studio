# -*- coding: utf-8 -*-
"""多期序列与条件地形分析回归测试。"""
import sys
import tempfile
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.analysis import series_payload, terrain_context_from_arrays
from app.ml import config as C


def _write_class(path, transform, glacier_width):
    arr = np.zeros((12, 12), dtype=np.uint8)
    arr[2:10, 2:2 + glacier_width] = 1
    if glacier_width >= 4:
        arr[4:7, 3:6] = 2
    with rasterio.open(
        path, "w", driver="GTiff", width=12, height=12, count=1,
        dtype="uint8", crs="EPSG:4326", transform=transform, nodata=255,
    ) as dst:
        dst.write(arr, 1)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        transform = from_origin(80.0, 42.2, 0.005, 0.005)
        paths = []
        for i, width in enumerate((8, 6, 5)):
            path = tmp / f"class_{i}.tif"
            _write_class(path, transform, width)
            paths.append(path)
        series = series_payload(
            {"result_id": 1, "class_tif": paths[0], "timestamp": "2020-07-01", "label": "2020"},
            [
                {"result_id": 2, "class_tif": paths[1], "timestamp": "2022-07-01", "label": "2022"},
                {"result_id": 3, "class_tif": paths[2], "timestamp": "2024-07-01", "label": "2024"},
            ],
            max_points=5,
        )
    points = series["series"]
    assert len(points) == 3, points
    assert points[0]["net_change_km2"] == 0
    assert points[1]["glacier_area_km2"] < points[0]["glacier_area_km2"]
    assert points[2]["glacier_area_km2"] < points[1]["glacier_area_km2"]
    assert points[1]["annualized_change_km2_per_year"] < 0
    assert series["common_valid_pixels"] > 0

    cls = np.zeros((100, 100), dtype=np.uint8)
    cls[:, :] = 1
    dem = np.linspace(4000, 4500, 100, dtype=np.float32)[:, None].repeat(100, axis=1)
    small_ctx = terrain_context_from_arrays(
        cls, dem, x_res_m=100.0, y_res_m=100.0)
    assert small_ctx["area_km2"] >= 100
    assert small_ctx["relief_m"] > 300
    assert small_ctx["aspect_enabled"] is True
    assert len(small_ctx["aspect_zones"]) == 8

    tiny_cls = np.ones((10, 10), dtype=np.uint8)
    tiny_dem = np.linspace(4000, 4050, 10, dtype=np.float32)[:, None].repeat(10, axis=1)
    tiny_ctx = terrain_context_from_arrays(
        tiny_cls, tiny_dem, x_res_m=10.0, y_res_m=10.0)
    assert tiny_ctx["aspect_enabled"] is False
    print("PASS analysis series")


if __name__ == "__main__":
    main()
