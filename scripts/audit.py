# -*- coding: utf-8 -*-
"""项目自审脚本：检查运行时隐患与业务逻辑缺陷。

运行：D:/Miniconda_3/envs/gee/python.exe scripts/audit.py
"""
import gc
import os
import sys
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import db

issues = []


def check(name, ok, detail=""):
    print(("✅ " if ok else "❌ ") + name + (("  → " + detail) if detail else ""))
    if not ok:
        issues.append((name, detail))


def test_db_conn_leak():
    """sqlite3 的 `with conn` 不会关闭连接 → 检查是否有句柄泄漏。"""
    proc = psutil.Process()
    db.init_db()
    gc.collect()
    n0 = len(proc.open_files())
    for _ in range(300):
        db.list_imagery()
    gc.collect()
    n1 = len(proc.open_files())
    check("DB 连接不泄漏", (n1 - n0) <= 5, f"300 次查询后句柄 {n0}→{n1}（delta={n1-n0}）")


def test_db_exception_rollback():
    """异常时事务是否正确回滚、连接是否释放。"""
    proc = psutil.Process()
    n0 = len(proc.open_files())
    before = len(db.list_aoi())
    try:
        with db.get_conn() as conn:
            conn.execute("INSERT INTO aoi(name,created_at) VALUES(?,?)", ("__audit_tmp__", "x"))
            raise RuntimeError("deliberate")
    except RuntimeError:
        pass
    gc.collect()
    after = [a["name"] for a in db.list_aoi()]
    leaked_row = "__audit_tmp__" in after
    n1 = len(proc.open_files())
    check("异常事务回滚", not leaked_row, "残留脏数据" if leaked_row else "已回滚")
    check("异常后连接释放", (n1 - n0) <= 5, f"句柄 {n0}→{n1}")
    # 清理
    if leaked_row:
        with db.get_conn() as c:
            c.execute("DELETE FROM aoi WHERE name='__audit_tmp__'")


def test_upload_name_collision():
    """同名上传是否覆盖已有影像文件。"""
    up = ROOT / "data" / "uploads"
    files = list(up.glob("*.tif"))
    names = [f.name for f in files]
    dup = len(names) != len(set(names))
    check("上传文件不重名", not dup, f"{len(names)} 个文件" + ("，存在重名" if dup else ""))
    # 检查代码层面是否有去重策略
    src = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
    has_uuid = "uuid.uuid4()" in src
    check("上传接口有防覆盖策略", has_uuid,
          "已使用唯一文件名" if has_uuid else "直接按原文件名落盘，同名会覆盖")
    has_limit = ("MAX_BYTES" in src) or ("413" in src)
    check("上传有大小限制", has_limit, "已限制 2GB" if has_limit else "无上限")


def test_tile_out_of_range():
    """瓦片接口越界/非法参数是否安全返回而非 500。"""
    import urllib.request
    import urllib.error
    base = "http://127.0.0.1:8011"
    cases = [(0, 0, 0), (20, 1, 1), (13, 999999, 999999)]
    ok = True
    detail = []
    for z, x, y in cases:
        try:
            with urllib.request.urlopen(f"{base}/tiles/1/{z}/{x}/{y}.png", timeout=10) as r:
                code = r.status
        except urllib.error.HTTPError as e:
            code = e.code
        detail.append(f"z{z}({x},{y})→{code}")
        if code >= 500:
            ok = False
    check("瓦片越界不报 500", ok, " ".join(detail))


def test_nonexistent_result():
    """不存在的 result 瓦片/下载应 404 而非 500。"""
    import urllib.request
    import urllib.error
    base = "http://127.0.0.1:8011"
    ok = True
    detail = []
    for path in ["/tiles/99999/10/1/1.png", "/api/results/99999/download?type=tif",
                 "/api/tasks/99999", "/api/tasks/99999/result"]:
        try:
            with urllib.request.urlopen(base + path, timeout=10) as r:
                code = r.status
        except urllib.error.HTTPError as e:
            code = e.code
        detail.append(f"{path.split('?')[0]}→{code}")
        if code >= 500:
            ok = False
    check("不存在的资源返回 4xx", ok, " ".join(detail))


def test_region_edge_cases():
    """行政区检索边界情况：空串、超长、特殊字符、不存在的 adcode。"""
    from app import regions
    r1 = regions.search("")
    check("空查询返回空列表", r1 == [], f"返回 {len(r1)} 条")
    r2 = regions.search("不存在的地区名xyz")
    check("无匹配返回空", r2 == [], f"返回 {len(r2)} 条")
    b = regions.boundary(999999)
    check("不存在 adcode 边界返回 None", b is None)
    # 超长输入
    r3 = regions.search("啊" * 2000)
    check("超长输入不崩溃", isinstance(r3, list), f"返回 {len(r3)} 条")


def test_stats_edges():
    """面积统计边界：全背景图、极小图。"""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin
    from app.stats import area_stats

    tmp = ROOT / "data" / "_audit_empty.tif"
    prof = dict(driver="GTiff", height=64, width=64, count=1, dtype="uint8",
                crs="EPSG:4326", transform=from_origin(80.0, 42.0, 0.0001, 0.0001), nodata=0)
    with rasterio.open(tmp, "w", **prof) as d:
        d.write(np.zeros((64, 64), dtype=np.uint8), 1)
    r = area_stats(tmp)
    check("全背景图不除零", r["glacier_area_km2"] == 0 and r["debris_ratio"] == 0,
          f"glacier={r['glacier_area_km2']} ratio={r['debris_ratio']}")
    tmp.unlink(missing_ok=True)


def test_region_code_stale():
    """前端 state.regionCode 在切影像/改范围时是否会残留导致错误 mask。"""
    js = (ROOT / "web" / "workbench.js").read_text(encoding="utf-8")
    # 检查 btnFull 是否清除 regionCode
    ok_full = "state.regionCode = null" in js
    check("切整幅时清除 regionCode", ok_full)
    # 检查框选时是否处理 regionCode（保留或清除都需显式）
    has_handle = ("mouseup" in js and "regionCode" in js)
    check("框选逻辑显式处理 regionCode", has_handle, "需确认语义是否符合预期")


def test_worker_concurrency():
    """任务执行器并发配置：多任务是否会互相覆盖 GPU/模型。"""
    src = (ROOT / "app" / "worker.py").read_text(encoding="utf-8")
    check("任务串行执行（max_workers=1）", "max_workers=1" in src, "避免显存竞争")
    check("推理异常被捕获并落库", "except Exception" in src and "failed" in src)


def main():
    print("=" * 66)
    print("Glacier AI Studio · 项目自审")
    print("=" * 66)
    test_db_conn_leak()
    test_db_exception_rollback()
    test_upload_name_collision()
    test_tile_out_of_range()
    test_nonexistent_result()
    test_region_edge_cases()
    test_stats_edges()
    test_region_code_stale()
    test_worker_concurrency()

    print("\n" + "=" * 66)
    if issues:
        print(f"发现 {len(issues)} 个问题：")
        for n, d in issues:
            print(f"  • {n}: {d}")
    else:
        print("未发现问题")
    print("=" * 66)


if __name__ == "__main__":
    main()
