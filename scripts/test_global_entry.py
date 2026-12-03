# -*- coding: utf-8 -*-
"""全球影像入口测试（TDD）。

成功标准：
1. 打开工作台，地图初始视野是全球/亚洲（不自动锁到某个小研究区）
2. 有全球影像底图开关；已有影像下拉默认不选（用户自己决定分析哪里）
3. 有"用框选区域取影像并解译"入口，且后端接受 bbox 提交
"""
import json
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8011"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
issues = []


def check(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + (("  → " + detail) if detail else ""))
    if not ok:
        issues.append(name)


def main():
    from ui_test import CDP

    print("\n[1] 页面初始状态（浏览器实测）")
    cdp = CDP(); cdp.launch("about:blank")
    tid_to_clean = None
    try:
        cdp.goto(BASE + "/workbench.html?entry=test"); time.sleep(8)
        info = cdp.eval("""(()=>({
          sel: document.getElementById('imagerySelect')?.value || '',
          globalBtn: !!document.getElementById('btnGlobalBase'),
          bboxGeeBtn: !!document.getElementById('btnBboxGee'),
          hint: document.getElementById('mapHint')?.textContent || '',
          stats: getComputedStyle(document.getElementById('statsCard')).display,
          layers: (window.__glLayers || []),
        }))()""")
        print("   ", info)
        check("影像下拉默认未选中（不锁死研究区）", info["sel"] == "", info["sel"])
        check("有全球影像底图开关", info["globalBtn"], "")
        check("有框选区域→GEE解译按钮", info["bboxGeeBtn"], "")
        check("初始不显示分类统计", info["stats"] == "none", info["stats"])
        check("提示文案引导框选", "框选" in info["hint"], info["hint"][:40])

        print("\n[2] 后端接受 bbox 提交（GEE 链路已存在）")
        body = json.dumps({"bbox": [80.05, 42.13, 80.10, 42.18], "year": 2025,
                           "label": "__TEST_CLEANUP__"}).encode()
        req = urllib.request.Request(
            BASE + "/api/gee/pipeline", data=body,
            headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=30) as r:
            d = json.loads(r.read())
        tid_to_clean = d.get("task_id")
        check("返回 task_id", bool(tid_to_clean), str(d))
        check("任务类型 = gee", d.get("type") == "gee", str(d.get("type")))
    finally:
        cdp.ws.close(); cdp.proc.terminate()

    if tid_to_clean:
        from app import db
        import time as _t
        # 必须等 worker 跑完再清理：GEE 任务是异步的，直接删 task 行会让
        # worker 事后写出"成果引用不存在的任务"的孤儿数据（完整性检查会抓到）
        for _ in range(90):
            try:
                with urllib.request.urlopen(
                        f"{BASE}/api/tasks/{tid_to_clean}", timeout=5) as r:
                    stt = json.loads(r.read()).get("status")
                if stt in ("succeeded", "failed"):
                    break
            except Exception:
                break
            _t.sleep(1)
        _t.sleep(2)      # 给 worker 尾部落盘时间
        with db.get_conn() as conn:
            # 按唯一 label 扫描全部测试产物（worker 可能写出多个 task/result/imagery）
            tids = [x[0] for x in conn.execute(
                "SELECT id FROM task WHERE name LIKE '%__TEST_CLEANUP__%'").fetchall()]
            for tid in tids:
                for rr in conn.execute("SELECT * FROM result WHERE task_id=?", (tid,)).fetchall():
                    for key in ("class_tif", "csv_path", "change_tif"):
                        fp = rr[key]
                        if fp and Path(fp).exists():
                            try:
                                Path(fp).unlink()
                            except Exception:
                                pass
                    conn.execute("DELETE FROM stat WHERE result_id=?", (rr["id"],))
                conn.execute("DELETE FROM result WHERE task_id=?", (tid,))
            for im in conn.execute(
                    "SELECT id, path FROM imagery WHERE name LIKE '%__TEST_CLEANUP__%'").fetchall():
                if im["path"] and Path(im["path"]).exists():
                    try:
                        Path(im["path"]).unlink()
                    except Exception:
                        pass
                conn.execute("DELETE FROM imagery WHERE id=?", (im["id"],))
            conn.execute("DELETE FROM task WHERE name LIKE '%__TEST_CLEANUP__%'")
        print(f"  已清理测试任务 #{tid_to_clean}（按标记扫描全部异步产物）")

    print("\n" + "=" * 58)
    if issues:
        print(f"失败 {len(issues)} 项：" + "、".join(issues))
        raise SystemExit(1)
    print("全球影像入口测试通过")


if __name__ == "__main__":
    main()
