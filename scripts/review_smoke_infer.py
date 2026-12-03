# -*- coding: utf-8 -*-
"""真实推理冒烟：用真实 8 波段影像跑一遍推理 + 后处理，校验地理参考与面积，跑完删除产物。"""
import sys
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.ml import InferenceService
from app.stats import area_stats
import rasterio


def main():
    c = sqlite3.connect(str(ROOT / "data" / "glacier.db"))
    c.row_factory = sqlite3.Row
    row = c.execute("SELECT id,path,width,height,band_count FROM imagery WHERE id=9").fetchone()
    print("影像:", dict(row) if row else None)
    src = Path(row["path"])
    assert src.exists(), f"影像不存在: {src}"

    svc = InferenceService(lazy=True)
    svc.load()
    print("device:", svc.device, "| profile:", __import__("app.ml.config", fromlist=["x"]).MODEL_PROFILE)

    out = ROOT / "data" / "_review" / "_smoke_class.tif"
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        r = svc.infer(src, output_tif=out, auto_rgi=True, apply_post=True)
        print("输出 shape:", r["output_shape"], "| 用时:", round(r["elapsed_seconds"], 1), "s")
        print("RGI:", r["rgi_used"])
        print("后处理日志条数:", len(r.get("post_log") or []))
        print("像元统计:", r["stats"]["pixel_counts"], "表碛率:", round(r["stats"]["debris_ratio"] * 100, 2), "%")
        st = area_stats(str(out))
        print("面积: 冰川", st["glacier_area_km2"], "裸冰", st["bare_ice_area_km2"],
              "表碛", st["debris_area_km2"], "| 交叉验证差", st["rel_diff_pct"], "%")
        with rasterio.open(src) as s, rasterio.open(out) as d:
            print("源尺寸:", s.width, s.height, "→ 输出尺寸:", d.width, d.height)
            print("源 CRS:", s.crs, "| 输出 CRS:", d.crs)
            print("输出 transform ≈ 源:", d.transform.almost_equals(s.transform))
    finally:
        if out.exists():
            out.unlink()
            print("已删除临时输出:", out.name)


if __name__ == "__main__":
    main()
