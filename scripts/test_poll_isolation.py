# -*- coding: utf-8 -*-
"""P1 核验：工作台两个任务并行轮询互不打断。

缺陷：state.pollTimer 单例，pollTask 开头 clearInterval 会掐掉另一个任务的轮询
→ 先提交的任务永远停在"推理中…"，onTaskDone 不执行。

方法：页面内真实提交两个 local 任务，分别 pollTask，断言两个都完成、
定时器全部清理、无 JS 错误。

运行：D:/Miniconda_3/envs/gee/python.exe scripts/test_poll_isolation.py
"""
import json
import sys
import time
import urllib.request
from pathlib import Path

from ui_test import CDP, BASE

issues = []


def check(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + (("  → " + detail) if detail else ""))
    if not ok:
        issues.append(name)


def main():
    cdp = CDP()
    cdp.launch("about:blank")
    tids = []
    try:
        cdp.goto(BASE + "/workbench.html")
        time.sleep(3)
        cdp.eval("window.__errs = []; window.addEventListener('error', e => window.__errs.push(e.message));")

        # 在页面内提交两个真实任务并各自启动轮询（hook fetch 统计每个任务被轮询次数）
        res = cdp.eval("""(async () => {
          const origFetch = window.fetch;
          window.__ticks = {};
          window.fetch = function(u, o) {
            const m = String(u).match(/\\/api\\/tasks\\/(\\d+)$/);
            if (m) window.__ticks[m[1]] = (window.__ticks[m[1]] || 0) + 1;
            return origFetch.call(this, u, o);
          };
          const mk = (bbox, name) => fetch('/api/tasks', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ name, imagery_id: 9, model_id: 1, type: 'local',
                                   bbox, apply_post: true }) }).then(r => r.json());
          const a = await mk([80.058, 42.138, 80.085, 42.165], '轮询隔离A');
          const b = await mk([80.062, 42.145, 80.088, 42.172], '轮询隔离B');
          state.taskId = b.task_id;          // B 是"当前任务"
          pollTask(a.task_id);               // A 先提交
          pollTask(b.task_id);               // B 后提交（旧代码会掐掉 A）
          return { a: a.task_id, b: b.task_id };
        })()""")
        if not res:
            print("  ❌ 页面内提交失败"); sys.exit(1)
        tids = [res["a"], res["b"]]
        print(f"  已提交任务 A=#{tids[0]} B=#{tids[1]}（B 为当前任务）")

        # 等待两个任务都进入终态（succeeded 或 failed 均可：环境无关）
        import urllib.request
        state = {}
        for _ in range(40):
            time.sleep(3)
            state = {}
            for tid in tids:
                with urllib.request.urlopen(f"{BASE}/api/tasks/{tid}", timeout=5) as r:
                    state[tid] = json.loads(r.read())["status"]
            if all(s in ("succeeded", "failed") for s in state.values()):
                break
        check("任务 A 进入终态", state.get(tids[0]) in ("succeeded", "failed"), str(state))
        check("任务 B 进入终态", state.get(tids[1]) in ("succeeded", "failed"), str(state))

        time.sleep(3)
        ticks = cdp.eval("window.__ticks || {}") or {}
        ta = ticks.get(str(tids[0]), 0)
        tb = ticks.get(str(tids[1]), 0)
        print(f"    轮询次数: A={ta} B={tb}")
        # 关键：两个任务都必须被持续轮询（旧代码 A 只 tick 1 次就被 B 掐断）
        check("任务 A 被持续轮询", ta >= 2, f"ticks={ta}")
        check("任务 B 被持续轮询", tb >= 2, f"ticks={tb}")

        left = cdp.eval("pollTimers.size") if res else None
        check("轮询定时器全部清理", left == 0, f"剩余 {left}")
        errs = cdp.eval("window.__errs || []") or []
        check("无 JS 运行时错误", len(errs) == 0, "; ".join(errs[:3])[:100])
    finally:
        if cdp.ws:
            cdp.ws.close()
        if cdp.proc:
            cdp.proc.terminate()

    # 清理本次验证任务产物
    try:
        import sqlite3
        conn = sqlite3.connect(str(Path(__file__).resolve().parents[1] / "data" / "glacier.db"))
        conn.row_factory = sqlite3.Row
        for tid in tids:
            for r in conn.execute("SELECT id, class_tif, csv_path FROM result WHERE task_id=?", (tid,)).fetchall():
                for f in (r["class_tif"], r["csv_path"]):
                    if f and Path(f).exists():
                        Path(f).unlink()
                conn.execute("DELETE FROM stat WHERE result_id=?", (r["id"],))
                conn.execute("DELETE FROM result WHERE id=?", (r["id"],))
            conn.execute("DELETE FROM task WHERE id=?", (tid,))
        conn.commit()
        conn.close()
        print(f"  已清理验证任务 {tids}")
    except Exception as e:
        print(f"  清理失败(可手动): {e}")

    print("\n" + "=" * 56)
    if issues:
        print(f"失败 {len(issues)} 项：" + "、".join(issues))
        raise SystemExit(1)
    print("轮询隔离测试通过")


if __name__ == "__main__":
    main()
