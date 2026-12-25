# -*- coding: utf-8 -*-
"""Hypsometry（高程—面积曲线）测试（TDD）。

要点：
1. 分箱必须可调（默认 100m）：5km 级研究区高程跨度常只有 1–2km，
   500m 分箱只剩 2–3 档，看不出形态
2. 面积守恒：各档冰川面积之和 = 单期统计的冰川面积（口径必须一致）
3. 累积占比终点 = 100%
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
    from app import db
    results = api("/api/results?limit=50")
    singles = [r for r in results
               if r.get("task_type") != "change" and not r.get("change_tif")]
    if not singles:
        print("  ⚠️ 无单期成果，跳过")
        return
    rid = singles[0]["id"]
    print(f"  测试成果 #{rid}")

    print("\n[1] 100m 细分成箱")
    z = api(f"/api/results/{rid}/zonal?kind=elevation&step=100")
    zones = z["zones"]
    check("分箱数 >= 5（100m 粒度）", len(zones) >= 5, f"{len(zones)} 档")
    widths = {round(float(r["upper"]) - float(r["lower"]), 1) for r in zones}
    check("每档宽度 = 100m", widths == {100.0}, str(sorted(widths)[:4]))
    z_default = api(f"/api/results/{rid}/zonal?kind=elevation")
    default_widths = {
        round(float(r["upper"]) - float(r["lower"]), 1)
        for r in z_default.get("zones", [])
    }
    check("默认高程分带同样为 100m", default_widths == {100.0},
          str(sorted(default_widths)[:4]))

    print("\n[2] 面积守恒（与单期统计一致）")
    st = db.get_stats(rid)
    glacier = st["glacier_area_km2"]
    s_all = sum(float(r["glacier_km2"]) for r in zones)
    rel = abs(s_all - glacier) / glacier
    check("各档面积之和 = 冰川面积", rel < 0.005,
          f"分档 {s_all:.4f} vs 统计 {glacier:.4f}（差 {rel*100:.3f}%）")

    print("\n[3] 累积占比")
    total = s_all
    acc = 0.0
    cum = []
    for r in zones:
        acc += float(r["glacier_km2"])
        cum.append(acc / total * 100)
    check("累积终点 = 100%", abs(cum[-1] - 100) < 0.01, f"{cum[-1]:.2f}%")
    check("累积单调不减", all(cum[i] <= cum[i + 1] + 1e-9 for i in range(len(cum) - 1)), "")

    print("\n[4] 坡度同样支持细分")
    zs = api(f"/api/results/{rid}/zonal?kind=slope&step=5")
    check("坡度分箱 >= 5 档", len(zs["zones"]) >= 5, f"{len(zs['zones'])} 档")

    print("\n" + "=" * 58)
    if issues:
        print(f"失败 {len(issues)} 项：" + "、".join(issues))
        raise SystemExit(1)
    print("Hypsometry 测试通过")


if __name__ == "__main__":
    main()
