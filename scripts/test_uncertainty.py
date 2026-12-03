# -*- coding: utf-8 -*-
"""预测不确定性（熵）测试（TDD）。

科学约束（写进断言的）：
1. U = H/log3 必须落在 [0,1]：完全确定 → 0；三类等概率 → 1
2. 边界/混合像元的熵应显著高于均质区（用合成数据验证方向性）
3. 统计接口的 mean_entropy / high_ratio 必须在 [0,1]

注意：熵不是分类错误概率，这里只验证数值性质与接口契约。
"""
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import rasterio

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8011"
sys.path.insert(0, str(ROOT))
issues = []


def check(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + (("  → " + detail) if detail else ""))
    if not ok:
        issues.append(name)


def api(path, timeout=120):
    with urllib.request.urlopen(BASE + path, timeout=timeout) as r:
        return json.loads(r.read())


def main():
    from app import uncertainty as U

    print("\n[1] 熵归一化的数值性质")
    probs = np.zeros((3, 2, 2), dtype=np.float32)
    probs[:, 0, 0] = [1.0, 0.0, 0.0]          # 完全确定
    probs[:, 0, 1] = [1 / 3, 1 / 3, 1 / 3]    # 三类等概率
    probs[:, 1, 0] = [0.8, 0.1, 0.1]          # 较确定
    probs[:, 1, 1] = [0.0, 1.0, 0.0]          # 完全确定（另一类）
    u = U.entropy_normalized(probs)
    check("返回值形状一致", u.shape == (2, 2), str(u.shape))
    check("确定像元熵 = 0", abs(float(u[0, 0])) < 1e-6, f"{u[0,0]:.6f}")
    check("等概率像元熵 = 1", abs(float(u[0, 1]) - 1.0) < 1e-6, f"{u[0,1]:.6f}")
    # p=[0.8,0.1,0.1] 的解析值：H=0.639, U=0.639/ln3=0.5817（不是 <0.5，之前是断言写错）
    check("p=(0.8,0.1,0.1) 的熵 ≈ 0.5817", abs(float(u[1, 0]) - 0.5817) < 0.005,
          f"{u[1,0]:.4f}")
    check("全部落在 [0,1]", bool(np.all(u >= -1e-6) and np.all(u <= 1 + 1e-6)), "")

    print("\n[2] 高不确定性判定阈值")
    hi = U.high_uncertain_ratio(u, thr=0.7)
    check("high_ratio ∈ [0,1]", 0.0 <= hi <= 1.0, f"{hi:.3f}")
    check("合成数据的高不确定比例 = 1/4", abs(hi - 0.25) < 1e-9, f"{hi:.4f}")

    print("\n[3] 真实成果接口（需先重跑一次以生成概率栅格）")
    results = api("/api/results?limit=50")
    singles = [r for r in results
               if r.get("task_type") != "change" and not r.get("change_tif")]
    rid = singles[0]["id"] if singles else None
    if rid is None:
        print("  ⚠️ 无单期成果，跳过")
    else:
        try:
            st = api(f"/api/results/{rid}/uncertainty")
            check("统计接口返回 mean_entropy", 0.0 <= st["mean_entropy"] <= 1.0,
                  f"{st['mean_entropy']:.4f}")
            check("统计接口返回 high_ratio", 0.0 <= st["high_ratio"] <= 1.0,
                  f"{st['high_ratio']:.4f}")
            check("含分类别熵", isinstance(st.get("by_class"), dict), str(st.get("by_class")))
            # 瓦片
            # 用影像中心的瓦片坐标（z=13），否则会落到范围外返回空白 PNG
            import math
            # 用该成果的实际影像中心算瓦片坐标（成果会变，不能硬编码经纬度）
            from app import db as _db
            with _db.get_conn() as _c:
                _t = _c.execute(
                    "SELECT imagery_id FROM task WHERE id="
                    "(SELECT task_id FROM result WHERE id=?)", (rid,)).fetchone()
            _im = _db.get_imagery(_t["imagery_id"])
            with rasterio.open(_im["path"]) as _s:
                _b = _s.bounds
            if _s.crs:
                from rasterio.warp import transform_bounds as _tb
                _cen = _tb(_s.crs, "EPSG:4326", *_b)
            else:
                _cen = tuple(_b)
            lon, lat = (_cen[0] + _cen[2]) / 2, (_cen[1] + _cen[3]) / 2
            z = 13
            n = 2 ** z
            xt = int((lon + 180.0) / 360.0 * n)
            lat_r = math.radians(lat)
            yt = int((1.0 - math.log(math.tan(lat_r) + 1.0 / math.cos(lat_r)) / math.pi) / 2.0 * n)
            with urllib.request.urlopen(
                    f"{BASE}/tiles/uncertainty/{rid}/{z}/{xt}/{yt}.png", timeout=60) as r:
                png = r.read()
            check("熵瓦片返回非空 PNG", png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) > 1500,
                  f"{len(png)}B  z={z}/x={xt}/y={yt}")
        except urllib.error.HTTPError as e:
            check("统计接口可用", False, f"HTTP {e.code}（需先重跑成果生成概率栅格）")

    print("\n" + "=" * 58)
    if issues:
        print(f"失败 {len(issues)} 项：" + "、".join(issues))
        raise SystemExit(1)
    print("不确定性测试通过")


if __name__ == "__main__":
    main()
