# -*- coding: utf-8 -*-
"""分布密度图数据契约测试（TDD）。

要点：
1. 密度数据必须是真实像元统计（不是分带面积再插值），且裸冰/表碛分开
2. 两个类别的密度积分应 ≈1（归一化后可比）
3. 必须是按面积加权的（与项目统一面积口径一致），不能简单数像元
"""
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8011"
sys.path.insert(0, str(ROOT))
issues = []


def check(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + (("  → " + detail) if detail else ""))
    if not ok:
        issues.append(name)


def api(path):
    with urllib.request.urlopen(BASE + path, timeout=120) as r:
        return json.loads(r.read())


def main():
    results = api("/api/results?limit=50")
    rid = next((r["id"] for r in results
                if r.get("task_type") != "change" and not r.get("change_tif")), None)
    if rid is None:
        print("  ⚠️ 无单期成果，跳过")
        return
    print(f"  成果 #{rid}")

    print("\n[1] 高程分布（真实像元统计）")
    d = api(f"/api/results/{rid}/distribution?kind=elevation&bins=20")
    check("返回 bare_ice / debris 两条分布",
          bool(d.get("bare_ice")) and bool(d.get("debris")),
          str(list(d.keys()))[:80])
    check("每条 20 个 bin", len(d["bare_ice"]) == 20 and len(d["debris"]) == 20,
          f"{len(d['bare_ice'])}/{len(d['debris'])}")

    for cls in ("bare_ice", "debris"):
        arr = d[cls]
        total = sum(x["area_km2"] for x in arr)
        if total <= 0:
            check(f"{cls} 无像元时面积合计为 0", total == 0, f"{total:.3f} km²")
            check(f"{cls} 无像元时密度全为 0",
                  all(float(x["density"]) == 0 for x in arr), "")
            check(f"{cls} 无像元时各 bin 像元数为 0",
                  all(int(x["pixels"]) == 0 for x in arr), "")
            continue
        dens = sum(x["density"] for x in arr) * d["bin_width"]
        check(f"{cls} 密度积分 ≈ 1", abs(dens - 1.0) < 0.02, f"{dens:.4f}")
        check(f"{cls} 每 bin 有像元数", all(x["pixels"] >= 0 for x in arr), "")

    print("\n[2] 与分区统计对账（同一口径）")
    st = api(f"/api/results/{rid}/stats")
    from app import db
    st_db = db.get_stats(rid)
    ice_area = sum(x["area_km2"] for x in d["bare_ice"])
    deb_area = sum(x["area_km2"] for x in d["debris"])
    rel = abs((ice_area + deb_area) - st_db["glacier_area_km2"]) / st_db["glacier_area_km2"]
    check("分布面积合计 = 冰川面积", rel < 0.005,
          f"{ice_area+deb_area:.4f} vs {st_db['glacier_area_km2']:.4f}（差 {rel*100:.3f}%）")

    print("\n[3] 坡度分布同样可用")
    ds = api(f"/api/results/{rid}/distribution?kind=slope&bins=12")
    check("坡度分布 12 bin", len(ds.get("bare_ice", [])) == 12,
          str(len(ds.get("bare_ice", []))))

    print("\n" + "=" * 58)
    if issues:
        print(f"失败 {len(issues)} 项：" + "、".join(issues))
        raise SystemExit(1)
    print("分布密度图测试通过")


if __name__ == "__main__":
    main()
