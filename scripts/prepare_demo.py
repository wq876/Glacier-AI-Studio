# -*- coding: utf-8 -*-
"""演示数据整理：隐藏重复/孤儿影像，把开发期任务改成可讲述的名称。

只做"元数据整理"，不删除任何成果与栅格文件：
- 影像：source 改为 archived_orphan → 工作台下拉不再显示（get_imagery 仍可读，历史成果的
  分区统计/瓦片不受影响）
- 任务：重命名为业务化名称，便于演示时讲述

用法：
  python scripts/prepare_demo.py            # 预览（默认 dry-run）
  python scripts/prepare_demo.py --apply    # 实际执行
"""
import argparse
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "glacier.db"

# 演示时希望保留在下拉里的影像（研究区 2025 单期 + 变化两期）
KEEP_IMAGERY = {9, 992002, 992003}

# 影像改名：下拉里直接显示业务名，而不是 GEE_change_T2_2025_2025.tif
IMAGERY_RENAME = {
    9: "研究区 2025 年 Sentinel-2 融合影像",
    992002: "研究区 2020 年 Sentinel-2 融合影像",
    992003: "研究区 2025 年 Sentinel-2 融合影像（变化 T2）",
}

# 任务重命名：id -> 新名称（None 表示保持不变）
RENAME = {
    1: "示例 · 天山样片（整幅）",
    2: "示例 · 雪样片子区 A",
    3: "示例 · ZDN 冰川子区 A",
    4: "示例 · ZDN 冰川子区 B",
    11: "示例 · ZDN 冰川子区 C",
    12: "示例 · ZDN 冰川子区 D",
    18: "研究区 · 2025 单期解译",
    25: "示例 · 跨区域对比（勿作结论）",
    28: "旧版 · 2020→2025（口径修正前）",
    29: "研究区 · 2025 单期解译（含质量检查）",
    990006: "旧版 · 2020→2025（口径修正前）",
    991906: "研究区 · 2020→2025 变化监测",
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="真正写库（默认只预览）")
    args = ap.parse_args()

    conn = sqlite3.connect(str(DB))
    conn.row_factory = sqlite3.Row

    print("=" * 66)
    print("演示数据整理" + ("" if args.apply else "（预览模式，加 --apply 执行）"))
    print("=" * 66)

    # ---------- 1 影像 ----------
    print("\n[影像] 工作台下拉当前会显示：")
    rows = conn.execute("SELECT id, name, source FROM imagery ORDER BY id").fetchall()
    hide = []
    for r in rows:
        keep = r["id"] in KEEP_IMAGERY
        mark = "保留" if keep else "隐藏"
        print(f"  #{r['id']:3} {mark}  source={r['source'] or '-':16} {r['name']}")
        if not keep and not (r["source"] or "").startswith("archived"):
            hide.append(r["id"])
    print(f"  → 将归档隐藏 {len(hide)} 条重复影像：{hide}")

    # ---------- 2 任务 ----------
    print("\n[任务] 重命名：")
    for tid, newname in RENAME.items():
        r = conn.execute("SELECT name FROM task WHERE id=?", (tid,)).fetchone()
        if not r:
            continue
        if r["name"] == newname:
            print(f"  #{tid:6} 已符合：{newname}")
        else:
            print(f"  #{tid:6} {r['name'][:26]:28} → {newname}")

    # ---------- 2b 影像改名 ----------
    print("\n[影像改名]")
    for iid, newname in IMAGERY_RENAME.items():
        r = conn.execute("SELECT name FROM imagery WHERE id=?", (iid,)).fetchone()
        if r and r["name"] != newname:
            print(f"  #{iid:6} {r['name'][:34]:36} → {newname}")

    # ---------- 3 汇总预览 ----------
    print("\n[首页口径] 当前计入汇总的成果：")
    for r in conn.execute("""
            SELECT r.id, t.name, t.imagery_id,
                   (SELECT value FROM stat WHERE result_id=r.id
                    AND metric='glacier_area_km2') a
            FROM result r JOIN task t ON t.id=r.task_id
            WHERE t.status='succeeded' AND t.type IN ('local','gee') ORDER BY r.id""").fetchall():
        print(f"  result#{r['id']:3} img#{r['imagery_id']:6} {round(r['a'] or 0, 3):8} km²  {r['name'][:26]}")

    if not args.apply:
        print("\n（预览结束，未修改数据。确认无误后加 --apply）")
        return

    with conn:
        for iid in hide:
            conn.execute("UPDATE imagery SET source='archived_orphan' WHERE id=?", (iid,))
        for tid, newname in RENAME.items():
            conn.execute("UPDATE task SET name=? WHERE id=?", (newname, tid))
        for iid, newname in IMAGERY_RENAME.items():
            conn.execute("UPDATE imagery SET name=? WHERE id=?", (newname, iid))
    print("\n✅ 已应用；下拉将只显示：", sorted(KEEP_IMAGERY & {r["id"] for r in rows}))
    conn.close()


if __name__ == "__main__":
    main()
