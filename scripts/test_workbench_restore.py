# -*- coding: utf-8 -*-
"""P1-① 核验：工作台恢复历史结果不得误选变化任务。

缺陷：workbench 按 imagery_id 找 "最近成功任务" 时未排除 type=change；
变化任务的 imagery_id 指向 T2 影像，其 stats 无单期面积 → 统计卡显示 "—"/0.00%。

运行：D:/Miniconda_3/envs/gee/python.exe scripts/test_workbench_restore.py
（需服务已启动）
"""
import json
import sys
import time
import urllib.request
from pathlib import Path

from ui_test import CDP, BASE

ROOT = Path(__file__).resolve().parents[1]
issues = []


def check(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + (("  → " + detail) if detail else ""))
    if not ok:
        issues.append(name)


def api(path):
    with urllib.request.urlopen(BASE + path, timeout=10) as r:
        return json.loads(r.read())


def main():
    tasks = api("/api/tasks")
    change_tasks = [t for t in tasks if t.get("type") == "change" and t.get("imagery_id")]
    if not change_tasks:
        print("  ⚠️ 库里没有带 imagery_id 的变化任务，跳过（需先跑一次变化监测）")
        return
    cid = change_tasks[0]["imagery_id"]
    print(f"  使用变化任务关联影像 #{cid}（task {change_tasks[0]['id']}）")

    cdp = CDP()
    cdp.launch("about:blank")
    try:
        cdp.goto(BASE + "/workbench.html")
        time.sleep(3)
        # 选择该影像
        ok_sel = cdp.eval(f"""(() => {{
            const sel = document.getElementById('imagerySelect');
            if (![...sel.options].some(o => o.value === '{cid}')) return false;
            sel.value = '{cid}';
            sel.dispatchEvent(new Event('change'));
            return true;
        }})()""")
        check(f"影像 #{cid} 可选中", bool(ok_sel), "")
        time.sleep(4)

        card = cdp.eval("document.getElementById('statsCard').style.display") or ""
        glacier = cdp.eval("document.getElementById('stGlacier')?.innerText || ''") or ""
        ratio = cdp.eval("document.getElementById('stRatio')?.innerText || ''") or ""
        note = cdp.eval("document.getElementById('statNote')?.innerText || ''") or ""
        print(f"    statsCard={card!r} glacier={glacier!r} ratio={ratio!r}")
        # 断言：不得把变化成果当单期成果展示（不出现 0.00% 也不出现错误的面积）
        bad_ratio = "0.00" in ratio
        check("未显示虚假表碛率 0.00%", not bad_ratio, ratio)
        # 若显示了统计卡，则面积必须真实（非 —）
        if card == "block":
            check("统计面积非占位", "—" not in glacier, glacier)
        else:
            check("统计卡已隐藏（无单期成果）", True, card)
    finally:
        if cdp.ws:
            cdp.ws.close()
        if cdp.proc:
            cdp.proc.terminate()

    print("\n" + "=" * 56)
    if issues:
        print(f"失败 {len(issues)} 项：" + "、".join(issues))
        raise SystemExit(1)
    print("工作台历史结果恢复测试通过")


if __name__ == "__main__":
    main()
