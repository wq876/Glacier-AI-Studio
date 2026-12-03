# -*- coding: utf-8 -*-
"""验证样本库测试（TDD）。

科研价值：把"单成果抽查"升级为跨成果持久积累的验证样本库——
同一个地理点位在不同成果（不同日期/模型）上重复判读，才能回答
"模型在哪些地点持续出错"（系统性误差）vs"偶发分类抖动"。

契约：
1. 标注按 (lat, lon, 判读人) 唯一，重复判读 = 更新而非新增行
2. 记录每次判读时的成果上下文（rid、pred），可追溯
3. 库存统计：总数、n>=50 时给出"可用于精度报告"标记
4. 分类别 OA/PA/UA 基于全部历史样本（不只当前成果）
"""
import json
import sqlite3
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


def api(path, method="GET", body=None):
    req = urllib.request.Request(
        BASE + path, method=method,
        data=json.dumps(body).encode() if body else None,
        headers={"Content-Type": "application/json"} if body else {})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def main():
    print("\n[1] 表结构")
    from app import db
    with db.get_conn() as conn:
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(val_sample)").fetchall()]
    need = ["id", "lat", "lon", "truth", "pred", "result_id", "annotator",
            "judged_at", "note"]
    check("样本表包含全部字段", all(c in cols for c in need), str(cols))

    print("\n[2] 提交判读（含重复点位更新）")
    pt = {"lat": 42.1501, "lon": 80.0755, "truth": 2, "annotator": "tester",
          "note": "测试点"}
    # 先拿到当前成果 id 与其 pred
    results = api("/api/results?limit=50")
    rid = next((r["id"] for r in results
                if r.get("task_type") != "change" and not r.get("change_tif")), None)
    pt["result_id"] = rid
    pt["pred"] = 2
    a1 = api("/api/validate/submit", "POST", pt)
    check("首次提交返回 added=1", a1.get("added") == 1, str(a1))
    pt2 = dict(pt, truth=1)          # 同点改判 → 更新
    a2 = api("/api/validate/submit", "POST", pt2)
    check("重复提交返回 updated=1（不新增行）",
          a2.get("updated") == 1 and a2.get("added") == 0, str(a2))

    print("\n[3] 库存统计")
    s = api("/api/validate/inventory")
    check("总数 >= 1", s.get("total", 0) >= 1, str(s.get("total")))
    check("含 ready 标记（n>=50）", "ready" in s, str(s.get("ready")))
    check("n<50 时 ready=false", s["ready"] == (s["total"] >= 50), "")
    check("按 truth 分组计数", isinstance(s.get("by_truth"), dict), str(s.get("by_truth")))

    print("\n[4] 库内精度（对测试点）")
    acc = api("/api/validate/accuracy")
    check("返回 per_class", isinstance(acc.get("per_class"), dict), str(acc.get("per_class"))[:60])
    if s["total"] > 0:
        check("n 与库存一致", acc.get("n") == s["total"], f"{acc.get('n')} vs {s['total']}")

    # 清理测试点
    from app import db
    with db.get_conn() as conn:
        conn.execute("DELETE FROM val_sample WHERE annotator='tester'")
    print("  已清理测试标注")

    print("\n" + "=" * 58)
    if issues:
        print(f"失败 {len(issues)} 项：" + "、".join(issues))
        raise SystemExit(1)
    print("验证样本库测试通过")


if __name__ == "__main__":
    main()
