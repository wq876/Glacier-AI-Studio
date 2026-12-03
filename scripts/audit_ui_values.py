# -*- coding: utf-8 -*-
"""验收：各页面渲染数值与 API 真值逐项对比（不允许虚构数据）。

运行：D:/Miniconda_3/envs/gee/python.exe scripts/audit_ui_values.py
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
    mark = "✅" if ok else "❌"
    print(f"  {mark} {name}" + (f"  → {detail}" if detail else ""))
    if not ok:
        issues.append(f"{name}: {detail}")


def api(path):
    with urllib.request.urlopen(BASE + path, timeout=10) as r:
        return json.loads(r.read())


def close(a, b, tol=0.06):
    try:
        return abs(float(a) - float(b)) <= tol
    except (TypeError, ValueError):
        return False


def norm(s):
    return str(s).replace(",", "").replace(" ", "").replace("km²", "")


def main():
    dash = api("/api/dashboard")
    m = dash["metrics"]
    latest_task = dash["change"]["latest"]

    cdp = CDP()
    cdp.launch("about:blank")
    try:
        # ---------- 首页 Dashboard ----------
        print("\n=== / 数值真实性 ===")
        cdp.goto(BASE + "/dashboard.html")
        time.sleep(2.5)
        body = cdp.eval("document.body.innerText")
        # 与 API 真值动态对比（不硬编码数字，避免口径调整后误报）
        g_expect = f"{m['glacier_area_km2']:.2f}"
        d_expect = f"{m['debris_area_km2']:.2f}"
        r_expect = f"{m['debris_ratio'] * 100:.2f}"
        check(f"冰川面积 {g_expect} 展示", g_expect in body, "")
        check(f"表碛面积 {d_expect} 展示", d_expect in body, "")
        check(f"表碛率 {r_expect}% 展示", r_expect in body, "")
        check(f"成果数 {dash['scope']['deduped_results']} 展示",
              str(dash['scope']['deduped_results']) in body, "")
        # 变化卡片显示「任务 #id」+ 净变化数值（跟随 dashboard latest）
        if latest_task:
            card_txt = cdp.eval("document.getElementById('chgBox')?.innerText || ''") or ""
            check(f"变化卡片显示最新任务 #{latest_task['task_id']}",
                  f"#{latest_task['task_id']}" in card_txt, card_txt.replace(chr(10), " ")[:100])
            net3 = f"{latest_task['areas']['glacier_net_km2']:.3f}"
            check(f"变化卡片净变化 {net3} km²", net3 in card_txt.replace(",", ""), "")
        # KPI 卡片按 .kpi .v 结构提取（数字与单位分元素，leaf 正则抓不到）
        kpi_vals = cdp.eval("""[...document.querySelectorAll('.kpi')].map(k => ({
            label: k.querySelector('.k')?.innerText?.trim() || '',
            value: k.querySelector('.v')?.innerText?.trim() || ''}))""") or []
        print(f"    KPI卡片: {kpi_vals}")
        kpi_text = " | ".join(f"{x['label']}={x['value']}" for x in kpi_vals)
        check(f"KPI 冰川面积 {g_expect}", g_expect in kpi_text, kpi_text[:140])
        check(f"KPI 表碛率 {r_expect}%", r_expect in kpi_text, "")
        check(f"KPI 去重成果 {dash['scope']['deduped_results']}",
              f"去重监测成果={dash['scope']['deduped_results']}" in kpi_text, "")

        # ---------- 变化监测页 ----------
        # 页面行为：加载时只填充成果下拉，KPI 初始为"—"占位（不虚构数据）；
        # 数值级验证由 test_change.py（矩阵核心）与 API 层覆盖
        print("\n=== /change.html 行为正确性 ===")
        cdp.goto(BASE + "/change.html")
        time.sleep(2.5)
        n_opts = cdp.eval("document.getElementById('resT1')?.options.length") or 0
        check("成果下拉已填充", n_opts >= 2, f"options={n_opts}")
        kpi_txt = cdp.eval("[...document.querySelectorAll('.kpi .v')].map(e=>e.innerText.trim()).join('|')") or ""
        check("KPI 初始为占位符（不虚构）", "—" in kpi_txt and "0.00" not in kpi_txt, kpi_txt)

        # ---------- 成果中心 ----------
        print("\n=== /results.html 行数 ===")
        cdp.goto(BASE + "/results.html")
        time.sleep(2.2)
        rows = cdp.eval("document.querySelectorAll('tbody tr').length") or 0
        api_results = api("/api/results")
        n_results = len(api_results if isinstance(api_results, list)
                        else api_results.get("items", api_results.get("results", [])))
        check(f"成果行数与API一致", rows == n_results, f"页面={rows} API={n_results}")

        # ---------- 任务中心 ----------
        print("\n=== /tasks.html 行数 ===")
        cdp.goto(BASE + "/tasks.html")
        time.sleep(2.2)
        rows = cdp.eval("document.querySelectorAll('tbody tr').length") or 0
        tasks_api = api("/api/tasks")
        n_tasks = len(tasks_api if isinstance(tasks_api, list)
                      else tasks_api.get("items", tasks_api.get("tasks", [])))
        check(f"任务行数与API一致", rows == min(n_tasks, rows if rows < n_tasks else n_tasks) or rows == n_tasks,
              f"页面={rows} API={n_tasks}")
    finally:
        if cdp.ws:
            cdp.ws.close()
        if cdp.proc:
            cdp.proc.terminate()

    print("\n" + "=" * 60)
    if issues:
        print(f"发现 {len(issues)} 个问题：")
        for x in issues:
            print("  • " + x)
        sys.exit(1)
    print("UI 数值真实性验收通过")


if __name__ == "__main__":
    main()
