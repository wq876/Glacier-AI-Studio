# -*- coding: utf-8 -*-
"""全站 UI 巡检：逐页真实浏览器加载，检测 JS 错误/渲染/导航/空状态/加载反馈。

运行：D:/Miniconda_3/envs/gee/python.exe scripts/audit_ui_full.py
"""
import json
import sys
import time
from pathlib import Path

from ui_test import CDP, BASE

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
PAGES = ["/", "/dashboard.html", "/workbench.html", "/analysis.html", "/check.html", "/tasks.html", "/results.html", "/change.html"]
issues = []


def check(page, name, ok, detail=""):
    mark = "✅" if ok else "❌"
    print(f"  {mark} {name}" + (f"  → {detail}" if detail else ""))
    if not ok:
        issues.append(f"{page} {name}: {detail}")


def main():
    cdp = CDP()
    cdp.launch("about:blank")
    try:
        for page in PAGES:
            print(f"\n=== {page} ===")
            # 注入错误捕获后导航
            cdp.cmd("Page.navigate", {"url": "about:blank"})
            cdp.eval("window.__errs = []; window.addEventListener('error', e => window.__errs.push(e.message));")
            cdp.goto(BASE + page)
            time.sleep(2.2)

            title = cdp.eval("document.title") or ""
            check(page, "页面有标题", len(title) > 3, title)

            errs = cdp.eval("window.__errs || []") or []
            if page == "/change.html":
                has_patch = cdp.eval("!!document.getElementById('patchList')")
                check(page, "存在变化斑块区块", bool(has_patch), "")
            check(page, "无 JS 运行时错误", len(errs) == 0, "; ".join(errs[:3]))

            # 导航：5 个入口都在且当前页高亮
            if page == "/dashboard.html":
                # 首页是 hub 入口页，刻意无全局导航；检查 4 个入口卡片可点
                tiles = cdp.eval("""[...document.querySelectorAll('.tile')].map(a => a.getAttribute('href'))""") or []
                check(page, "6 个入口卡片齐全", all(
                    h in tiles for h in ["/workbench.html", "/analysis.html", "/check.html", "/tasks.html", "/results.html", "/change.html"]),
                    f"n={len(tiles)}")
            else:
                nav = cdp.eval("""[...document.querySelectorAll('.mainnav a')].map(a => ({
                    href: a.getAttribute('href'), active: a.classList.contains('active')}))""") or []
                hrefs = [n["href"] for n in nav]
                check(page, "导航 7 入口齐全", len(nav) >= 7 and all(
                    h in hrefs for h in ["/dashboard.html", "/workbench.html", "/analysis.html",
                                         "/check.html", "/tasks.html", "/results.html", "/change.html"]),
                    f"n={len(nav)}")
                active = [n["href"] for n in nav if n["active"]]
                # "/" 是入口跳转页，实际落地在 /workbench.html
                expect_active = "/workbench.html" if page == "/" else page
                check(page, "当前导航高亮正确", expect_active in active,
                      f"active={active} expect={expect_active}")

            # 页面主体有内容（非空白）
            body_len = cdp.eval("document.body.innerText.trim().length") or 0
            check(page, "页面主体非空", body_len > 50, f"chars={body_len}")

            # 加载/空状态：异步页面应有 loading 或已渲染数据（不能永久空白）
            has_table = cdp.eval("document.querySelectorAll('tbody tr').length") or 0
            has_kpi = cdp.eval("document.querySelectorAll('.kpi-card, .kpi, [class*=kpi]').length") or 0
            has_canvas = cdp.eval("document.querySelectorAll('canvas').length") or 0
            print(f"    渲染统计: 表格行={has_table} KPI={has_kpi} canvas={has_canvas}")

            # 控制台网络失败（404 静态资源等）
            failed = cdp.eval("""performance.getEntriesByType('resource')
                .filter(r => r.responseStatus >= 400).map(r => r.name)""") or []
            check(page, "无资源 404", len(failed) == 0, "; ".join(failed[:2]))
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
    print("全站 UI 巡检通过")


if __name__ == "__main__":
    main()
