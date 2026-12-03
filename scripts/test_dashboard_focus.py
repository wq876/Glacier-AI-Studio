# -*- coding: utf-8 -*-
"""Dashboard 大屏数据契约测试（TDD）。

首页要展示"真实地图"，就必须知道当前主成果对应哪张影像、哪个成果、
地图范围是多少（且必须是 EPSG:4326，否则地图会飞到非法经纬度）。
这些信息不能靠前端猜，必须由 /api/dashboard 明确返回。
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
    with urllib.request.urlopen(BASE + path, timeout=60) as r:
        return json.loads(r.read())


def main():
    from app import db

    print("\n[1] focus 必须指向真实可展示的成果")
    d = api("/api/dashboard")
    focus = d.get("focus")
    check("返回 focus 字段", focus is not None, str(focus)[:80])
    if not focus:
        raise SystemExit(1)

    rid = focus["result_id"]
    st = db.get_stats(rid)
    check("focus 成果有冰川面积", (st.get("glacier_area_km2") or 0) > 0,
          f"result#{rid} area={st.get('glacier_area_km2')}")
    check("focus 带 imagery_id（地图要用）", bool(focus.get("imagery_id")),
          str(focus.get("imagery_id")))
    check("focus 带 bounds 四元组", isinstance(focus.get("bounds"), list)
          and len(focus["bounds"]) == 4, str(focus.get("bounds")))

    print("\n[2] bounds 必须是 EPSG:4326 经纬度")
    b = focus["bounds"]
    if b:
        in_lon = -180 <= b[0] <= 180 and -180 <= b[2] <= 180
        in_lat = -90 <= b[1] <= 90 and -90 <= b[3] <= 90
        check("经度在 [-180,180]", in_lon, f"{b[0]}, {b[2]}")
        check("纬度在 [-90,90]", in_lat, f"{b[1]}, {b[3]}")
        check("顺序 west<south<east<north", b[0] < b[2] and b[1] < b[3], str(b))

    print("\n[3] 焦点成果必须是可瓦片化的（分类栅格存在）")
    with db.get_conn() as conn:
        r = conn.execute("SELECT class_tif FROM result WHERE id=?", (rid,)).fetchone()
    check("分类栅格存在", bool(r and r["class_tif"] and Path(r["class_tif"]).exists()),
          str(r["class_tif"]) if r else "no row")

    print("\n[4] 不返回空壳字段（无数据时不许造数）")
    check("有 quality 结论或明确为空",
          "quality_verdict" in focus, str(focus.get("quality_verdict")))
    chg = d.get("change") or {}
    check("变化卡片字段齐全", "result_count" in chg, str(list(chg.keys()))[:80])

    print("\n" + "=" * 58)
    if issues:
        print(f"失败 {len(issues)} 项：" + "、".join(issues))
        raise SystemExit(1)
    print("Dashboard 大屏数据契约测试通过")


if __name__ == "__main__":
    main()
