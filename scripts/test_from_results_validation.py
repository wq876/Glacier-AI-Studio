# -*- coding: utf-8 -*-
"""A8/A9 核验：from-results 输入校验与文件所有权。

修复点：
1) 两期必须来自成功的单期任务、profile 一致、栅格存在（否则 400）
2) 变化成果不能当单期输入
3) 结果复制 T2 栅格到本任务目录（原任务重跑不会破坏本成果）

运行：D:/Miniconda_3/envs/gee/python.exe scripts/test_from_results_validation.py
"""
import json
import sqlite3
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8011"
issues = []


def check(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + (("  → " + detail) if detail else ""))
    if not ok:
        issues.append(name)


def post(path, payload):
    req = urllib.request.Request(BASE + path, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def api(path):
    with urllib.request.urlopen(BASE + path, timeout=20) as r:
        return json.loads(r.read())


def main():
    conn = sqlite3.connect(str(ROOT / "data" / "glacier.db"))
    conn.row_factory = sqlite3.Row

    # 找一个变化成果、两个同 profile 单期成果
    change_res = conn.execute("SELECT id FROM result WHERE change_tif IS NOT NULL LIMIT 1").fetchone()
    singles = conn.execute(
        """SELECT r.id, r.model_profile, r.class_tif FROM result r JOIN task t ON t.id=r.task_id
           WHERE t.status='succeeded' AND t.type IN ('local','gee') AND r.change_tif IS NULL
           ORDER BY r.id DESC LIMIT 2""").fetchall()
    if not singles or len(singles) < 2:
        print("  ⚠️ 单期成果不足 2 个，跳过"); return

    # 1) 变化成果当输入 → 400
    if change_res:
        code, body = post("/api/change/from-results",
                          {"result_t1": change_res["id"], "result_t2": singles[0]["id"]})
        check("变化成果作输入被拒(400)", code == 400,
              f"{code} {str(body.get('detail'))[:50]}")

    # 2) 正常两期 → 200，且 class_tif 是复制到本任务的新文件
    code, body = post("/api/change/from-results",
                      {"result_t1": singles[1]["id"], "result_t2": singles[0]["id"]})
    check("同profile两期成功(200)", code == 200, f"{code} {str(body)[:80]}")
    if code == 200:
        rid, tid = body["result_id"], body["task_id"]
        r = conn.execute("SELECT class_tif FROM result WHERE id=?", (rid,)).fetchone()
        p = Path(r["class_tif"])
        check("class_tif 已复制到本任务目录", p.name == f"task_{tid}_t2_class.tif" and p.exists(),
              p.name)
        # 3) 模拟 T2 原任务重跑删文件：本成果的栅格仍存在
        src = conn.execute("SELECT class_tif FROM result WHERE id=?", (singles[0]["id"],)).fetchone()
        check("与T2原栅格解耦（路径不同）", src["class_tif"] != str(p),
              f"{Path(src['class_tif']).name} vs {p.name}")
        # 清理本次产物
        for f in (p, ROOT / "data" / "results" / f"task_{tid}_change.tif"):
            if Path(f).exists():
                Path(f).unlink()
        conn.execute("DELETE FROM stat WHERE result_id=?", (rid,))
        conn.execute("DELETE FROM result WHERE id=?", (rid,))
        conn.execute("DELETE FROM task WHERE id=?", (tid,))
        conn.commit()

    # 4) 跨 profile → 400（临时插入一个不同 profile 的成果）
    fake = 992950
    with conn:
        conn.execute("""INSERT INTO task (id,name,type,status,progress,created_at,imagery_id)
                        VALUES (?, '跨profile测试','local','succeeded',1,datetime('now'),9)""", (fake,))
        conn.execute("""INSERT INTO result (id,task_id,class_tif,model_profile,created_at)
                        VALUES (?, ?, ?, '16band', datetime('now'))""",
                     (fake, fake, singles[0]["class_tif"]))
    code, body = post("/api/change/from-results",
                      {"result_t1": fake, "result_t2": singles[0]["id"]})
    check("跨profile被拒(400)", code == 400, f"{code} {str(body.get('detail'))[:60]}")
    with conn:
        conn.execute("DELETE FROM result WHERE id=?", (fake,))
        conn.execute("DELETE FROM task WHERE id=?", (fake,))
    conn.close()

    print("\n" + "=" * 58)
    if issues:
        print(f"失败 {len(issues)} 项：" + "、".join(issues))
        raise SystemExit(1)
    print("from-results 输入校验测试通过")


if __name__ == "__main__":
    main()
