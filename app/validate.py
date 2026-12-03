# -*- coding: utf-8 -*-
"""验证样本库：跨成果持久积累的人工判读样本。

科学动机：单成果抽查（n=8）只能验证流程。真正有说服力的是
**同一地理点位在不同日期/模型下的重复判读积累**——
- 持续判错的点位 → 系统性误差（如阴影区、季节雪）
- 偶发不一致 → 分类边界抖动
积累到 n≥50 才能给"可用于精度报告"的标记（写死在阈值，界面注明）。

表设计：val_sample 以 (lat, lon, annotator) 唯一；重复判读是 UPDATE
（保留最新 truth），同时把每次判写的成果上下文留在 last_result_id。
"""
from __future__ import annotations

import json
import math

from . import db

READY_N = 50          # 达到该样本量才允许出正式精度结论
_SCHEMA = """
CREATE TABLE IF NOT EXISTS val_sample (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lat REAL NOT NULL,
    lon REAL NOT NULL,
    truth INTEGER NOT NULL,          -- 0背景 1裸冰 2表碛
    pred INTEGER,                    -- 判读时模型的预测（追溯用）
    result_id INTEGER,               -- 判读时的成果
    annotator TEXT NOT NULL DEFAULT 'anonymous',
    note TEXT,
    judged_at TEXT,
    UNIQUE(lat, lon, annotator)
);
"""


def init_table():
    with _lock_conn() as conn:
        conn.execute(_SCHEMA)


def _lock_conn():
    return db.get_conn()


CLASS_CN = {0: "背景", 1: "裸冰", 2: "表碛"}


def submit(lat, lon, truth, pred=None, result_id=None,
           annotator="anonymous", note=None):
    """提交/更新一个点位判读。返回 {added, updated}。"""
    lat, lon = round(float(lat), 6), round(float(lon), 6)
    truth = int(truth)
    if truth not in (0, 1, 2):
        raise ValueError("truth 必须是 0/1/2")
    now = db.now()
    with _lock_conn() as conn:
        row = conn.execute(
            "SELECT id FROM val_sample WHERE lat=? AND lon=? AND annotator=?",
            (lat, lon, annotator)).fetchone()
        if row:
            conn.execute(
                """UPDATE val_sample SET truth=?, pred=?, result_id=?, note=?, judged_at=?
                   WHERE id=?""",
                (truth, pred, result_id, note, now, row["id"]))
            return {"added": 0, "updated": 1, "id": row["id"]}
        cur = conn.execute(
            """INSERT INTO val_sample(lat,lon,truth,pred,result_id,annotator,note,judged_at)
               VALUES(?,?,?,?,?,?,?,?)""",
            (lat, lon, truth, pred, result_id, annotator, note, now))
        return {"added": 1, "updated": 0, "id": cur.lastrowid}


def inventory(annotator=None):
    """库存统计：总数、分组计数、ready 标记。"""
    with _lock_conn() as conn:
        where, args = "", []
        if annotator:
            where, args = "WHERE annotator=?", [annotator]
        total = conn.execute(
            f"SELECT COUNT(*) FROM val_sample {where}", args).fetchone()[0]
        by_truth = {CLASS_CN[k]: 0 for k in (0, 1, 2)}
        for r in conn.execute(
                f"SELECT truth, COUNT(*) n FROM val_sample {where} GROUP BY truth", args):
            by_truth[CLASS_CN.get(r["truth"], r["truth"])] = r["n"]
    return {"total": total, "by_truth": by_truth,
            "ready": total >= READY_N, "ready_n": READY_N}


def accuracy(annotator=None):
    """基于库内全部样本的混淆矩阵与精度。

    注意口径：pred 是"判读当时的模型预测"，跨成果混合时不同模型/日期的
    预测混在一起——报告里必须写明这一点（当前实现按样本原样统计）。
    """
    with _lock_conn() as conn:
        where, args = "", []
        if annotator:
            where, args = "WHERE annotator=?", [annotator]
        rows = conn.execute(
            f"SELECT truth, pred FROM val_sample {where} "
            "AND pred IS NOT NULL" if where else
            "SELECT truth, pred FROM val_sample WHERE pred IS NOT NULL",
            args).fetchall()
    mat = [[0] * 3 for _ in range(3)]        # [truth][pred]
    for r in rows:
        t, p = int(r["truth"]), int(r["pred"])
        if t in (0, 1, 2) and p in (0, 1, 2):
            mat[t][p] += 1
    n = sum(sum(row) for row in mat)
    oa = None
    kappa = None
    if n:
        diag = sum(mat[i][i] for i in range(3))
        oa = round(diag / n, 4)
        pe = sum(
            sum(mat[i]) * sum(mat[j][i] for j in range(3)) for i in range(3)) / (n * n)
        kappa = round((oa - pe) / (1 - pe), 4) if (1 - pe) > 1e-9 else None
    per = {}
    for k in (0, 1, 2):
        tp = mat[k][k]
        tn = sum(mat[k])
        pn = sum(mat[j][k] for j in range(3))
        per[CLASS_CN[k]] = {
            "n_truth": tn, "n_pred": pn,
            "pa": round(tp / tn, 4) if tn else None,
            "ua": round(tp / pn, 4) if pn else None,
        }
    inv = inventory(annotator)
    return {"n": n, "oa": oa, "kappa": kappa, "matrix": mat,
            "per_class": per, "ready": inv["ready"],
            "note": "pred 为判读当时模型输出；跨成果样本混合统计，正式报告需分成果分层。",
            "total_samples": inv["total"]}


def near(lat, lon, radius_m=200, limit=20):
    """查找附近已有标注（供判读时提示"此点已判过"）。"""
    # 简化距离：小范围内 1deg lat≈111km, lon 乘 cos(lat)
    dlat = radius_m / 111_000.0
    dlon = radius_m / (111_000.0 * max(0.2, math.cos(math.radians(lat))))
    with _lock_conn() as conn:
        rows = [dict(r) for r in conn.execute(
            """SELECT id, lat, lon, truth, annotator, judged_at FROM val_sample
               WHERE lat BETWEEN ? AND ? AND lon BETWEEN ? AND ? LIMIT ?""",
            (lat - dlat, lat + dlat, lon - dlon, lon + dlon, limit)).fetchall()]
    return rows
