# -*- coding: utf-8 -*-
"""专家视角数据核对 v2：成果 meta 状态、面积指标、变化矩阵。"""
import sqlite3
import json

c = sqlite3.connect("data/glacier.db")
c.row_factory = sqlite3.Row

print("=== 全部成果 meta 状态 ===")
for r in c.execute("select id,task_id,model_profile,change_tif,meta_json from result order by id desc"):
    has_meta = "有" if r["meta_json"] else "无"
    has_chg = "有" if r["change_tif"] else "无"
    print(f"  #{r['id']:<8} task={r['task_id']:<7} {r['model_profile']} meta={has_meta} change={has_chg}")

print("\n=== 成果 993031 全部指标 ===")
for r in c.execute("select metric,value,unit from stat where result_id=993031 order by metric"):
    print(f"  {r['metric']:<32} {r['value']} {r['unit']}")

print("\n=== 变化成果候选（有 change_tif）===")
for r in c.execute("select id,task_id,change_tif from result where change_tif is not null"):
    print(f"  #{r['id']} task={r['task_id']} -> {r['change_tif']}")
    mj = c.execute("select meta_json from result where id=?", (r["id"],)).fetchone()
    if mj and mj["meta_json"]:
        m = json.loads(mj["meta_json"])
        print("   meta:", json.dumps(m, ensure_ascii=False)[:700])
