# -*- coding: utf-8 -*-
"""回填：为已保存的精度核验补充面积加权 OA（复用原 labels，不改变样本）。"""
import sys
import json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import db
from app import accuracy as ACC
import rasterio

with db.get_conn() as conn:
    rows = list(conn.execute("SELECT result_id, extra_json FROM stat WHERE metric='accuracy_json'"))
    for r in rows:
        rid = r["result_id"]
        body = json.loads(r["extra_json"] or "{}")
        labels = body.get("labels") or []
        if not labels:
            print(f"#{rid}: 无 labels，跳过")
            continue
        row = conn.execute("SELECT class_tif FROM result WHERE id=?", (rid,)).fetchone()
        class_areas = None
        try:
            if row and row["class_tif"]:
                with rasterio.open(row["class_tif"]) as cs:
                    arr = cs.read(1)
                class_areas = {c: int((arr == c).sum()) for c in (0, 1, 2)}
        except Exception as e:
            print(f"#{rid}: 面积读取失败 {e}")
        m = ACC.metrics(labels, class_areas=class_areas)
        body["oa_weighted"] = m["oa_weighted"]
        body["class_weights"] = m["class_weights"]
        body["oa_weighted_method"] = "area_weighted_by_map_class"
        ACC.save_accuracy(conn, rid, body)
        print(f"#{rid}: n={m['n']} OA={m['oa']} -> 加权OA={m['oa_weighted']} 权重={m['class_weights']}")
