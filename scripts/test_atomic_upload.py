# -*- coding: utf-8 -*-
"""核验：成果写入原子性（单事务 + .part 原子替换）与上传波段校验。

运行：D:/Miniconda_3/envs/gee/python.exe scripts/test_atomic_upload.py
（需服务已启动）
"""
import json
import sqlite3
import sys
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8011"
sys.path.insert(0, str(ROOT))
from app import db

TMP = ROOT / "data" / "_test_atomic"
TMP.mkdir(exist_ok=True)
issues = []


def check(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + (("  → " + detail) if detail else ""))
    if not ok:
        issues.append(name)


def upload(path):
    """multipart 上传，返回 (status, body)"""
    boundary = "----b0undary"
    data = path.read_bytes()
    body = (f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{path.name}"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n").encode() + data + \
           f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(
        BASE + "/api/imagery/upload", data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def main():
    # ========== 1 单事务：stat 写入失败必须整体回滚 ==========
    conn = db.get_conn()
    before = conn.execute("SELECT COUNT(*) FROM result").fetchone()[0]
    fake_tid = 993900
    with conn:
        conn.execute("""INSERT INTO task (id,name,type,status,progress,created_at)
                        VALUES (?, '事务测试','local','running',0.5,datetime('now'))""", (fake_tid,))
    try:
        db.create_result_full(
            fake_tid, class_tif="x.tif", model_profile="8band",
            meta={"ok": True},
            stats=[("glacier_area_km2", 1.0, "km2"),
                   ("bad_metric", object(), "km2")],   # 不可 JSON 序列化 → 必抛
            finish_task=True)
        check("原子写：异常路径本应抛出", False, "没有抛出异常")
    except Exception as e:
        mid = db.get_conn().execute("SELECT COUNT(*) FROM result WHERE task_id=?", (fake_tid,)).fetchone()[0]
        st = db.get_conn().execute("SELECT COUNT(*) FROM stat WHERE result_id NOT IN (SELECT id FROM result)").fetchone()[0]
        check("原子写：失败后无半成品 result 行", mid == 0, f"残留 {mid} 行")
        check("原子写：无孤儿 stat 行", st == 0, f"孤儿 {st} 行")
        t = db.get_conn().execute("SELECT status FROM task WHERE id=?", (fake_tid,)).fetchone()
        check("原子写：任务未被误标成功", t["status"] == "running", t["status"])
    conn = db.get_conn()
    with conn:
        conn.execute("DELETE FROM task WHERE id=?", (fake_tid,))

    # ========== 2 .part 原子替换：推理后不应残留 .part ==========
    parts = list((ROOT / "data" / "results").glob("*.part"))
    check("无 .part 残留文件", len(parts) == 0, f"{len(parts)} 个")

    # ========== 3 上传校验 ==========
    bands8 = ["B2", "B3", "B4", "B8", "B11", "dem", "slope", "demdiff"]

    def make(name, count, descs=None, crs="EPSG:4326"):
        p = TMP / name
        with rasterio.open(p, "w", driver="GTiff", width=32, height=32, count=count,
                           dtype="float32", crs=crs,
                           transform=from_origin(80.0, 42.0, 0.001, 0.001)) as d:
            for i in range(1, count + 1):
                d.write(np.full((32, 32), float(i), dtype="float32"), i)
            if descs:
                for i, nm in enumerate(descs, start=1):
                    d.set_band_description(i, nm)
        return p

    code, body = upload(make("ok_8band_named.tif", 8, bands8))
    check("8 波段顺序正确 → 200 verified", code == 200 and body.get("band_check") == "verified",
          f"{code} {body.get('band_check')}")

    bad = ["B3", "B2", "B4", "B8", "B11", "dem", "slope", "demdiff"]  # 前两波段互换
    code, body = upload(make("bad_order.tif", 8, bad))
    check("8 波段顺序错误 → 400", code == 400, f"{code} {str(body.get('detail'))[:52]}")

    code, body = upload(make("no_desc.tif", 8))
    check("无波段名 → unverified（允许但提示）", code == 200 and body.get("band_check") == "unverified",
          f"{code} {body.get('band_check')}")

    code, body = upload(make("five.tif", 5, ["B2", "B3", "B4", "B8", "B11"]))
    check("5 波段 → 400 白名单拒绝", code == 400, f"{code}")

    code, body = upload(make("noc.crs.tif", 8, bands8, crs=None))
    check("缺 CRS → 400", code == 400, f"{code} {str(body.get('detail'))[:40]}")

    # 清理测试影像记录与文件
    conn = db.get_conn()
    ids = [r["id"] for r in conn.execute(
        "SELECT id FROM imagery WHERE name LIKE '%_test_atomic%' OR source='upload' AND name IN "
        "('ok_8band_named.tif','bad_order.tif','no_desc.tif','five.tif','noc.crs.tif')")]
    with conn:
        for iid in ids:
            row = conn.execute("SELECT path FROM imagery WHERE id=?", (iid,)).fetchone()
            if row and row["path"] and Path(row["path"]).exists():
                Path(row["path"]).unlink()
            conn.execute("DELETE FROM imagery WHERE id=?", (iid,))
    print(f"  已清理测试影像 {ids}")

    print("\n" + "=" * 56)
    if issues:
        print(f"失败 {len(issues)} 项：" + "、".join(issues))
        raise SystemExit(1)
    print("原子写入 + 上传校验测试通过")


if __name__ == "__main__":
    main()
