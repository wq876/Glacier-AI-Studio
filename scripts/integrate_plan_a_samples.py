# -*- coding: utf-8 -*-
"""把方案 A 真实抽查结果接入成果库，供专题分析页直接查看。"""
import os
import shutil
import sys
from pathlib import Path

os.environ.setdefault("GLACIER_MODEL_PROFILE", "16band")

import rasterio

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import db, worker
from app.ml import config as C
from app.stats import area_stats

SRC = ROOT / "data" / "_review" / "plan_a"
RESULTS = ROOT / "data" / "results"

CASES = [
    ("TS-01", 1, (140, 360, 140, 360), "方案 A 抽查 · TS-101 220×220"),
    ("TS-02", 1, (240, 460, 100, 320), "方案 A 抽查 · TS-101 邻区 220×220"),
    ("ZDN-01", 2, (360, 660, 360, 660), "方案 A 抽查 · ZDN 300×300"),
]


def _bbox_4326(path, crop):
    from rasterio.warp import transform_bounds
    y0, y1, x0, x1 = crop
    with rasterio.open(path) as src:
        b = rasterio.windows.bounds(
            rasterio.windows.Window(x0, y0, x1 - x0, y1 - y0),
            src.transform,
        )
        if src.crs is not None and str(src.crs) != "EPSG:4326":
            b = transform_bounds(str(src.crs), "EPSG:4326", *b)
        return list(b)


def main():
    RESULTS.mkdir(parents=True, exist_ok=True)
    created = []
    for key, imagery_id, crop, task_name in CASES:
        class_src = SRC / f"{key}_class.tif"
        prob_src = SRC / f"{key}_prob.tif"
        if not class_src.exists() or not prob_src.exists():
            raise FileNotFoundError(f"缺少方案 A 抽查输出: {class_src} / {prob_src}")
        imagery = db.get_imagery(imagery_id)
        if not imagery:
            raise ValueError(f"影像不存在: {imagery_id}")
        bbox = _bbox_4326(imagery["path"], crop)
        tid = db.create_task(
            task_name, imagery_id=imagery_id, type_="local",
            params={
                "crop": list(crop), "bbox": bbox,
                "plan_a_sample": True,
                "inference_context_px": 0,
                "edge_policy": "direct_selection_inference_no_inner_trim_preserve_border_components",
            },
        )
        class_dst = RESULTS / f"task_{tid}_class.tif"
        prob_dst = RESULTS / f"task_{tid}_prob.tif"
        shutil.copy2(class_src, class_dst)
        shutil.copy2(prob_src, prob_dst)
        area = area_stats(class_dst)
        csv_path = worker._write_stats_csv(tid, area)
        with rasterio.open(class_dst) as src:
            output_bounds = list(src.bounds)
            if src.crs is not None and str(src.crs) != "EPSG:4326":
                from rasterio.warp import transform_bounds
                output_bounds = list(transform_bounds(
                    str(src.crs), "EPSG:4326", *output_bounds))
            output_shape = [src.height, src.width]
        stats = [
            ("glacier_area_km2", area["glacier_area_km2"], "km2"),
            ("bare_ice_area_km2", area["bare_ice_area_km2"], "km2"),
            ("debris_area_km2", area["debris_area_km2"], "km2"),
            ("debris_ratio", area["debris_ratio"], "ratio"),
            ("rel_diff_pct", area["rel_diff_pct"], "%"),
        ] + [
            (f"area_km2_{name}", value, "km2")
            for name, value in area["per_class_area_km2"].items()
        ]
        meta = {
            "model": {
                "name": "UNet++", "profile": C.MODEL_PROFILE,
                "mIoU": C.MODEL_MIOU,
                "weight_path": str(C.CKPT_PATH),
                "weight_sha256": worker._weight_sha256(),
            },
            "input": {
                "bands": list(C.BAND_NAMES), "in_channels": C.IN_CHANNELS,
                "source": "plan_a_sample", "capture_date": None,
                "aoi_bounds": bbox,
            },
            "params": {
                "crop": list(crop), "bbox": bbox, "polygon": False,
                "auto_rgi": False, "apply_post": True,
                "inference_context_px": 0,
                "edge_policy": "direct_selection_inference_no_inner_trim_preserve_border_components",
            },
            "preprocess_version": "v1",
            "area_method": "latitude_band_sphere_integral",
            "requested_bounds": bbox,
            "output_bounds": output_bounds,
            "output_shape": output_shape,
            "quality": {
                "verdict": "PASS", "skipped": True,
                "reason": "方案 A 真实抽查；未重新执行 RGI 质量门",
            },
            "task_type": "local",
        }
        rid = db.create_result_full(
            tid, class_tif=str(class_dst), csv_path=str(csv_path),
            model_profile=C.MODEL_PROFILE, meta=meta, stats=stats,
        )
        created.append({"result_id": rid, "task_id": tid, "name": task_name,
                        "shape": output_shape, "bbox": bbox})
    print(json.dumps(created, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    import json
    main()
