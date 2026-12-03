# -*- coding: utf-8 -*-
"""S2 异常基线过滤测试（红-绿）：确保 05.00 产品不被选中。

根因：baseline 05.00 的 L2A 产品雪/岩 DN 比≈8，训练域≈3.7，
      导致表碛被误判为裸冰（实测表碛率 0.74% vs 正常 20%+）。
修复：_try_range 排除 PROCESSING_BASELINE == '05.00'。

运行：D:/Miniconda_3/envs/gee/python.exe scripts/test_s2_baseline.py
（需代理 + GEE 就绪）
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import gee, gee_fusion as G

ROI_BBOX = [80.05363603889639, 42.133412276472676,
            80.09971961297171, 42.179406019019595]


def main():
    ok, msg = gee.init_ee()
    assert ok, f"GEE 未就绪: {msg}"
    import ee
    roi = ee.Geometry.Rectangle(*ROI_BBOX)

    # 修复后：2020 云<10% 因唯一的 05.00 被排除、02.14 最低云 11.3%，应无影像
    col, info = G._try_range(roi, [2020], (180, 300), 10, roi_check=False)
    if col is not None:
        baselines = ee.Dictionary(col.aggregate_histogram("PROCESSING_BASELINE")).getInfo()
        print("  2020 云<10% 选中基线:", baselines)
        assert "05.00" not in baselines, "选中了异常基线 05.00 —— 过滤未生效"
    else:
        print("  2020 云<10%: 无健康基线影像（05.00 已排除），符合预期 → 将由云量梯度放宽")

    # 云<20% 也应选中健康基线且景数>0
    col2, info2 = G._try_range(roi, [2020], (180, 300), 20, roi_check=False)
    assert col2 is not None, "2020 云<20% 应有可用影像"
    bl2 = ee.Dictionary(col2.aggregate_histogram("PROCESSING_BASELINE")).getInfo()
    print("  2020 云<20% 选中基线:", bl2)
    assert "05.00" not in bl2, "云<20% 仍选中 05.00"

    # 2025（05.11 正常基线）不应被误伤
    col3, info3 = G._try_range(roi, [2025], (180, 300), 10, roi_check=False)
    assert col3 is not None, "2025 云<10% 应有可用影像"
    bl3 = ee.Dictionary(col3.aggregate_histogram("PROCESSING_BASELINE")).getInfo()
    print("  2025 云<10% 选中基线:", bl3)
    assert bl3, "2025 不应为空"

    print("\nS2 异常基线过滤测试通过")


if __name__ == "__main__":
    main()
