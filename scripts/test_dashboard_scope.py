# -*- coding: utf-8 -*-
"""A6/A7 核验：Dashboard 去重口径（整幅优先 / 子区不叠加 / 跳过无统计）。

修复背景：
- A7 半成品（无 glacier_area_km2）会把有效值挤掉
- A6 同影像多子区：简单相加会与整幅成果重复计算同一片冰川

口径：同一(影像,模型) 优先取最新"整幅"成果；无整幅时才按子区分别计入。

运行：D:/Miniconda_3/envs/gee/python.exe scripts/test_dashboard_scope.py
（需服务 + 模型权重；会创建 2 个真实子区任务并清理）
"""
import json
import sqlite3
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8011"
issues = []


def check(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + (("  → " + detail) if detail else ""))
    if not ok:
        issues.append(name)


def api(path):
    with urllib.request.urlopen(BASE + path, timeout=20) as r:
        return json.loads(r.read())


def post(path, payload):
    req = urllib.request.Request(BASE + path, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def main():
    sys.path.insert(0, str(ROOT))
    from app.db import _spatial_scope, _bbox_is_full

    # ---- 单元 ----
    check("无范围 → full", _spatial_scope(None) == "full", "")
    check("bbox 与影像范围一致 → full",
          _bbox_is_full([80.0, 42.0, 80.1, 42.1], (80.0, 42.0, 80.1, 42.1)), "")
    check("明显更小的 bbox → 子区",
          not _bbox_is_full([80.02, 42.02, 80.05, 42.05], (80.0, 42.0, 80.1, 42.1)), "")
    check("子区 bbox 生成 key",
          _spatial_scope('{"bbox":[80.02,42.02,80.05,42.05]}',
                         (80.0, 42.0, 80.1, 42.1)).startswith("bbox:"), "")
    check("整幅 bbox 不当子区",
          _spatial_scope('{"bbox":[80.0,42.0,80.1,42.1]}',
                         (80.0, 42.0, 80.1, 42.1)) == "full", "")

    # ---- 真实任务：影像9 已有整幅成果，新增两个子区不应叠加 ----
    base = api("/api/dashboard")["metrics"]["glacier_area_km2"]
    print(f"  基线冰川面积: {base:.3f} km²（影像9 已有整幅成果）")
    tids = []
    try:
        for bbox in ([80.055, 42.135, 80.078, 42.158], [80.065, 42.150, 80.088, 42.173]):
            r = post("/api/tasks", {"name": "scope核验", "imagery_id": 9, "model_id": 1,
                                    "type": "local", "bbox": bbox, "apply_post": True})
            tids.append(r["task_id"])
        sts = []
        for _ in range(40):
            time.sleep(3)
            sts = [api(f"/api/tasks/{t}")["status"] for t in tids]
            if all(s in ("succeeded", "failed") for s in sts):
                break
        check("两个子区任务都成功", all(s == "succeeded" for s in sts), str(sts))
        if not all(s == "succeeded" for s in sts):
            raise SystemExit(1)

        after = api("/api/dashboard")["metrics"]["glacier_area_km2"]
        check("整幅优先：子区成果不叠加", abs(after - base) < 0.02,
              f"基线={base:.3f} 加任务后={after:.3f}（差值 {after-base:+.3f}）")

        # ---- A7：插入一个"无统计面积"的成果（同影像同模型、id 更大=最新），
        #      若不去重跳过，它会挤掉整幅有效值 → 断言总量保持不变 ----
        conn = sqlite3.connect(str(ROOT / "data" / "glacier.db"))
        with conn:
            conn.execute("""INSERT INTO task (id,name,type,status,progress,created_at,imagery_id)
                            VALUES (992900,'A7半成品测试','local','succeeded',1,datetime('now'),9)""")
            conn.execute("""INSERT INTO result (id,task_id,class_tif,model_profile,created_at)
                            VALUES (992900,992900,'data/_nonexist.tif','8band',datetime('now'))""")
        conn.close()
        d2 = api("/api/dashboard")["metrics"]["glacier_area_km2"]
        check("无统计成果被跳过（总量不变）", abs(d2 - after) < 0.02,
              f"插入半成品前={after:.3f} 后={d2:.3f}")
        conn = sqlite3.connect(str(ROOT / "data" / "glacier.db"))
        with conn:
            conn.execute("DELETE FROM result WHERE id=992900")
            conn.execute("DELETE FROM task WHERE id=992900")
        conn.close()
    finally:
        conn = sqlite3.connect(str(ROOT / "data" / "glacier.db"))
        conn.row_factory = sqlite3.Row
        for t in tids:
            for r in conn.execute("SELECT id, class_tif, csv_path FROM result WHERE task_id=?", (t,)).fetchall():
                for f in (r["class_tif"], r["csv_path"]):
                    if f and Path(f).exists():
                        Path(f).unlink()
                conn.execute("DELETE FROM stat WHERE result_id=?", (r["id"],))
                conn.execute("DELETE FROM result WHERE id=?", (r["id"],))
            conn.execute("DELETE FROM task WHERE id=?", (t,))
        conn.commit()
        conn.close()
        print(f"  已清理验证任务 {tids}")

    print("\n" + "=" * 58)
    if issues:
        print(f"失败 {len(issues)} 项：" + "、".join(issues))
        raise SystemExit(1)
    print("Dashboard 去重口径测试通过")


if __name__ == "__main__":
    main()
