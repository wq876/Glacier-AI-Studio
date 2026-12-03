# -*- coding: utf-8 -*-
"""P1-② 核验：专题分析只列单期成果，不展示变化成果的 0.00 假数据。

运行：D:/Miniconda_3/envs/gee/python.exe scripts/test_analysis_filter.py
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


def api(path):
    with urllib.request.urlopen(BASE + path, timeout=10) as r:
        return json.loads(r.read())


def main():
    all_results = api("/api/results")
    n_change = sum(1 for r in all_results if r.get("task_type") == "change" or r.get("change_tif"))
    n_single = len(all_results) - n_change
    print(f"  库中成果: 单期 {n_single} / 变化 {n_change}")

    cdp = CDP()
    cdp.launch("about:blank")
    try:
        cdp.goto(BASE + "/analysis.html")
        time.sleep(3.5)
        n_opts = cdp.eval("document.getElementById('resultSel')?.options.length") or 0
        check("下拉只含单期成果", n_opts == n_single, f"页面={n_opts} 期望={n_single}")

        kpi = cdp.eval("""({
            g: document.getElementById('kGlacier')?.innerText || '',
            r: document.getElementById('kRatio')?.innerText || ''})""") or {}
        print(f"    KPI: glacier={kpi.get('g')!r} ratio={kpi.get('r')!r}")
        check("冰川面积非 0.00 假值", "0.00" not in kpi.get("g", "0.00"), kpi.get("g", ""))
        check("表碛率非 0.00 假值", "0.00" not in kpi.get("r", "0.00"), kpi.get("r", ""))
        # 与 API 真值对照（最新单期成果）
        single = [r for r in all_results if not (r.get("task_type") == "change" or r.get("change_tif"))]
        if single:
            st = api(f"/api/results/{single[0]['id']}/stats")
            expect = f"{st['glacier_area_km2']:.2f}"
            check(f"KPI 与API真值一致({expect})", expect in kpi.get("g", ""), kpi.get("g", ""))
    finally:
        if cdp.ws:
            cdp.ws.close()
        if cdp.proc:
            cdp.proc.terminate()

    print("\n" + "=" * 56)
    if issues:
        print(f"失败 {len(issues)} 项：" + "、".join(issues))
        raise SystemExit(1)
    print("专题分析过滤测试通过")


if __name__ == "__main__":
    main()
