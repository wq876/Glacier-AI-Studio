# -*- coding: utf-8 -*-
"""变化矩阵守恒 + 不确定性 + 旧口径识别（专家视角）。"""
import sqlite3
import json
import numpy as np
import rasterio

c = sqlite3.connect("data/glacier.db")
c.row_factory = sqlite3.Row


def matrix_from_tif(p):
    with rasterio.open(p) as ds:
        a = ds.read(1)
    # change tif 值 0-8 表示 3x3 转移（from*3+to 之类）
    vals, cnts = np.unique(a, return_counts=True)
    return dict(zip(vals.tolist(), cnts.tolist()))


print("=== 变化矩阵守恒检查 ===")
for rid in (990017, 990007, 38, 35):
    r = c.execute("select change_tif,task_id,meta_json from result where id=?", (rid,)).fetchone()
    if not r or not r["change_tif"]:
        continue
    try:
        d = matrix_from_tif(r["change_tif"])
    except Exception as e:
        print(f"  #{rid} 读取失败: {e}")
        continue
    total = sum(d.values())
    # 0-8: 假设 value = from*3+to, from,to in 0..2
    from_cnt = [0, 0, 0]
    to_cnt = [0, 0, 0]
    ok = True
    for v, n in d.items():
        if v == 255 or v < 0 or v > 8:
            continue
        f, t = divmod(int(v), 3)
        from_cnt[f] += n
        to_cnt[t] += n
    print(f"  #{rid} task={r['task_id']} 合法像元={total} 值域={sorted(d.keys())}")
    print(f"        T1(from)= {from_cnt}  T2(to)= {to_cnt}")
    mj = json.loads(r["meta_json"] or "{}")
    print(f"        area_method={mj.get('area_method')} from_results={mj.get('from_results')}")

print("\n=== 不确定性（成果 993031）===")
try:
    from app import uncertainty as U
    p = U.prob_path_for("data/results/task_993953_class.tif")
    print("  prob 路径:", p)
    if p:
        s = U.stats(p)
        print("  stats:", json.dumps(s, ensure_ascii=False) if isinstance(s, dict) else s)
except Exception as e:
    print("  不确定性读取异常:", e)
