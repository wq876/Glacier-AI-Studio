# -*- coding: utf-8 -*-
"""数据完整性检查（阶段A）：影像/任务/成果/文件/统计的一致性。

只读检查，不修改任何数据。
运行：D:/Miniconda_3/envs/gee/python.exe scripts/check_integrity.py
"""
import sys
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import db

issues = []
warnings = []


def check(name, ok, detail="", warn=False):
    mark = "✅" if ok else ("⚠️" if warn else "❌")
    print(f"  {mark} {name}" + (f"  → {detail}" if detail else ""))
    if not ok:
        (warnings if warn else issues).append(f"{name}: {detail}")


def main():
    print("=" * 62)
    print("数据完整性检查（只读）")
    print("=" * 62)
    with db.get_conn() as c:
        imgs = [dict(r) for r in c.execute("SELECT * FROM imagery ORDER BY id")]
        tasks = [dict(r) for r in c.execute("SELECT * FROM task ORDER BY id")]
        results = [dict(r) for r in c.execute("SELECT * FROM result ORDER BY id")]
        stats = [dict(r) for r in c.execute("SELECT result_id, metric FROM stat")]

    print(f"\n影像 {len(imgs)} / 任务 {len(tasks)} / 成果 {len(results)} / 统计行 {len(stats)}")

    # 1 影像文件存在性
    print("\n[1] 影像文件")
    for im in imgs:
        p = Path(im["path"])
        orphan = im["source"] == "archived_orphan"
        check(f"影像#{im['id']} {im['name'][:22]}", p.exists(),
              f"{'已归档' if orphan else ''} {p.name}" if p.exists() else str(p))

    # 2 成果文件存在性
    print("\n[2] 成果文件")
    for r in results:
        for field in ("class_tif", "change_tif", "vector_geojson", "csv_path"):
            v = r.get(field)
            if v:
                check(f"成果#{r['id']} {field}", Path(v).exists(), Path(v).name)

    # 3 任务引用完整性
    print("\n[3] 引用完整性")
    img_ids = {i["id"] for i in imgs}
    task_ids = {t["id"] for t in tasks}
    for t in tasks:
        if t["imagery_id"]:
            check(f"任务#{t['id']} 影像引用", t["imagery_id"] in img_ids,
                  f"imagery_id={t['imagery_id']}")
    for r in results:
        check(f"成果#{r['id']} 任务引用", r["task_id"] in task_ids,
              f"task_id={r['task_id']}")
    # from-results 变化任务：params 中的成果引用应存在
    for t in tasks:
        pj = t.get("params_json")
        if not pj:
            continue
        try:
            p = json.loads(pj)
        except Exception:
            continue
        if p.get("from_results"):
            res_ids = {r["id"] for r in results}
            for key in ("result_t1", "result_t2"):
                if p.get(key) and p[key] not in res_ids:
                    check(f"任务#{t['id']} {key} 引用", False, f"{key}={p[key]} 不存在")

    # 4 孤儿影像（无任务引用、无成果meta引用且非已归档）
    # 阶段B：变化任务T1影像通过 result.meta_json.imagery_t1 引用，
    # from-results 变化通过 result_t1/result_t2 引用其他成果。
    print("\n[4] 孤儿资产")
    referenced = {t["imagery_id"] for t in tasks if t["imagery_id"]}
    meta_referenced = set()
    for r in results:
        mj = r.get("meta_json")
        if not mj:
            continue
        try:
            m = json.loads(mj)
        except Exception:
            continue
        for key in ("imagery_t1", "imagery_t2", "imagery_id"):
            if m.get(key):
                meta_referenced.add(int(m[key]))
    all_referenced = referenced | meta_referenced
    for im in imgs:
        if im["id"] not in all_referenced and im["source"] != "archived_orphan":
            check(f"影像#{im['id']} 无引用", False,
                  f"{im['name']}（应归档或确认）", warn=True)
        elif im["id"] in meta_referenced and im["id"] not in referenced:
            print(f"  ℹ️ 影像#{im['id']} 由成果meta引用（变化T1），非孤儿")

    # 5 成果有统计
    print("\n[5] 统计完整性")
    with_stats = {s["result_id"] for s in stats}
    for r in results:
        check(f"成果#{r['id']} 有统计", r["id"] in with_stats)

    # 6 已归档文件不应被任务引用或成果meta引用
    print("\n[6] 归档隔离")
    # 归档（archived_orphan）语义 = 从工作台下拉隐藏，但历史任务/成果仍应能引用它。
    # 因此这里只检查"被引用的归档影像文件是否还在"，而不是禁止引用——
    # 否则每次归档演示用的重复影像都会报一堆假错误。
    archived_paths = {i["id"]: i.get("path") for i in imgs
                      if (i["source"] or "").startswith("archived")}

    def _file_ok(iid):
        pth = archived_paths.get(iid)
        return bool(pth) and Path(pth).exists()

    for t in tasks:
        iid = t["imagery_id"]
        if iid in archived_paths and not _file_ok(iid):
            check(f"任务#{t['id']} 引用的归档影像文件缺失", False, f"imagery#{iid}")
    for r in results:
        mj = r.get("meta_json")
        if not mj:
            continue
        try:
            m = json.loads(mj)
        except Exception:
            continue
        for key in ("imagery_t1", "imagery_t2"):
            if m.get(key) and int(m[key]) in archived_paths and not _file_ok(int(m[key])):
                check(f"成果#{r['id']} 引用的归档影像文件缺失", False, f"{key}={m[key]}")

    print("\n" + "=" * 62)
    if issues:
        print(f"发现 {len(issues)} 个错误：")
        for x in issues:
            print("  • " + x)
    if warnings:
        print(f"发现 {len(warnings)} 个警告：")
        for x in warnings:
            print("  • " + x)
    if not issues and not warnings:
        print("数据完整性检查通过（无错误、无警告）")
    if issues:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
