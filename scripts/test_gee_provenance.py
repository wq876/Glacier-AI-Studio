# -*- coding: utf-8 -*-
"""GEE 实际取数条件必须进入成果 meta。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    from app.worker import _build_meta

    gee = {
        "n_s2": 7,
        "image_dates": ["2025-06-01", "2025-08-30"],
        "neighbor_used": False,
        "cloud_used": 20,
        "manual": False,
        "attempts": [{"years": [2025, 2025], "cloud": 10, "n": 0},
                     {"years": [2025, 2025], "cloud": 20, "n": 7}],
    }
    meta = _build_meta(
        {"bbox": [80.0, 42.0, 80.1, 42.1], "year": 2025},
        {"verdict": "PASS"},
        gee_meta=gee,
    )
    assert meta["gee"] == gee, meta.get("gee")
    print("GEE 成果追溯元数据测试通过")


if __name__ == "__main__":
    main()
