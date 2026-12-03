# -*- coding: utf-8 -*-
"""阶段A 红-绿：Dashboard 统计口径测试。

要求（用户明确）：
1. 面积类只统计单期成果，不把变化成果的 t1/t2 混进来
2. 比率类不能相加（debris_ratio 84.76% 是错的），按面积加权
3. 变化面积独立成组
4. 同一影像+同一时期+同一模型去重，不重复累计

运行：D:/Miniconda_3/envs/gee/python.exe scripts/test_dashboard_stats.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import db

issues = []


def check(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + (("  → " + detail) if detail else ""))
    if not ok:
        issues.append(name)


def main():
    d = db.dashboard_summary()
    m = d.get("metrics", {})

    # 1 比率不能是累加值（当前 bug：0.8476）
    ratio = m.get("debris_ratio", 0)
    check("表碛率不是比率累加值", ratio < 1.0 and ratio < 0.5,
          f"debris_ratio={ratio}（84.76% 说明比率被相加）")

    # 2 单期冰川面积不能含变化成果重复计数（当前 bug：189.5）
    glacier = m.get("glacier_area_km2", 0)
    check("冰川面积不含变化成果重复计数", glacier < 100,
          f"glacier_area_km2={glacier}（189.5 说明变化 t1/t2 被混入）")

    # 3 变化指标必须独立分组，不能混在单期 metrics 里
    check("变化面积独立分组", isinstance(d.get("change"), dict),
          f"change={d.get('change')}")
    check("单期与变化指标分离", "glacier_t1_km2" not in m and "glacier_t2_km2" not in m,
          f"metrics 仍含变化指标: {[k for k in m if k.startswith('glacier_t')]}")

    # 4 口径说明存在
    check("统计口径说明存在", isinstance(d.get("scope"), dict) and len(d["scope"]) > 0,
          f"scope={d.get('scope')}")

    # 5 变化成果数量：与DB实际一致（不硬编码，防测试污染时序巧合）
    change = d.get("change", {})
    conn = db.get_conn()
    with conn:
        n_change = conn.execute(
            """SELECT COUNT(*) c FROM result r JOIN task t ON t.id=r.task_id
               WHERE t.status='succeeded' AND t.type='change' AND r.change_tif IS NOT NULL"""
        ).fetchone()["c"]
    check("变化成果计数与DB一致", change.get("result_count") == n_change,
          f"API={change.get('result_count')} DB={n_change}")

    # 6 最新变化案例不得是全零退化案例（如测试bbox无冰川），否则挤掉有效案例
    latest = change.get("latest")
    if latest:
        areas = latest.get("areas", {})
        t2 = float(areas.get("glacier_t2_km2", 0) or 0)
        check("最新变化案例非全零退化", t2 > 0,
              f"latest=result#{latest.get('result_id')} glacier_t2_km2={t2}")

    # 7 防护逻辑单元验证：临时插入全零变化成果，latest 应跳过它（提交→断言→清理）
    d2_conn = db.get_conn()
    try:
        with d2_conn:
            d2_conn.execute(
                """INSERT INTO task (id, name, type, status, progress, created_at)
                   VALUES (990001, '零案例防护测试', 'change', 'succeeded', 1, datetime('now'))""")
            d2_conn.execute(
                """INSERT INTO result (id, task_id, change_tif, model_profile, created_at)
                   VALUES (990001, 990001, 'data/_test_zero.tif', '8band', datetime('now'))""")
            d2_conn.execute(
                """INSERT INTO stat (result_id, metric, value)
                   VALUES (990001, 'glacier_t2_km2', 0.0)""")
        d2 = db.dashboard_summary()
        l2 = d2.get("change", {}).get("latest") or {}
        check("全零案例被latest选择跳过", l2.get("result_id") not in (990001, None),
              f"latest={l2.get('result_id')}")
        check("全零案例仍计入result_count", d2.get("change", {}).get("result_count") == n_change + 1,
              f"count={d2.get('change', {}).get('result_count')}")
    finally:
        with d2_conn:
            d2_conn.execute("DELETE FROM stat WHERE result_id=990001")
            d2_conn.execute("DELETE FROM result WHERE id=990001")
            d2_conn.execute("DELETE FROM task WHERE id=990001")

    print("\n" + "=" * 55)
    if issues:
        print(f"发现 {len(issues)} 个问题：" + "、".join(issues))
        raise SystemExit(1)
    print("Dashboard 统计口径测试通过")


if __name__ == "__main__":
    main()
