# -*- coding: utf-8 -*-
"""成果中心 GeoJSON 下载链路的真实浏览器验收（CDP）。

验证：页面渲染 → GeoJSON 按钮存在 → 点击后 fetch 响应是合法 FeatureCollection
      → 截图留证。不下载到磁盘（避免污染），直接在页面里 fetch + JSON.parse。

运行：D:/Miniconda_3/envs/gee/python.exe scripts/ui_vector_test.py
"""
import json
import time
from pathlib import Path

from ui_test import CDP, BASE

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
issues = []


def check(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + (("  → " + detail) if detail else ""))
    if not ok:
        issues.append(name)


def main():
    cdp = CDP()
    cdp.launch("about:blank")
    try:
        cdp.goto(BASE + "/results.html")
        time.sleep(2.5)
        title = cdp.eval("document.title")
        print("\n=== 成果中心 UI 验收 ===")
        check("页面标题正确", "成果中心" in (title or ""), title or "")

        rows = cdp.eval("document.querySelectorAll('#rows tr').length")
        check("成果表格已渲染", isinstance(rows, int) and rows >= 7, f"rows={rows}")

        btns = cdp.eval("""[...document.querySelectorAll('#rows a')]
            .filter(a => a.textContent.trim() === 'GeoJSON').length""")
        check("每行都有 GeoJSON 按钮", btns == rows, f"buttons={btns} rows={rows}")

        # 真实 fetch 下载链路（第一个成果）
        res = cdp.eval("""(async () => {
            const a = [...document.querySelectorAll('#rows a')]
                .find(a => a.textContent.trim() === 'GeoJSON');
            if (!a) return {err: 'no button'};
            const r = await fetch(a.href);
            const txt = await r.text();
            let fc = null, parseErr = null;
            try { fc = JSON.parse(txt); } catch (e) { parseErr = String(e); }
            return {status: r.status, type: r.headers.get('content-type'),
                    disp: r.headers.get('content-disposition'),
                    bytes: txt.length, fcType: fc && fc.type,
                    n: fc && fc.features && fc.features.length, parseErr};
        })()""")
        check("HTTP 200", res.get("status") == 200, json.dumps(res, ensure_ascii=False))
        check("Content-Type 正确", "geo+json" in (res.get("type") or ""), res.get("type") or "")
        check("下载文件名正确", "glacier_task" in (res.get("disp") or ""), res.get("disp") or "")
        check("响应是合法 GeoJSON", res.get("fcType") == "FeatureCollection" and res.get("n", 0) > 0,
              f"features={res.get('n')} parseErr={res.get('parseErr')}")

        # 先在成果中心截图留证（跳转前）
        shot = DATA / "_shot_results_vector.png"
        png = cdp.cmd("Page.captureScreenshot", {"format": "png"})
        import base64
        shot.write_bytes(base64.b64decode(png["data"]))
        print(f"\n  截图：{shot}")

        # 点击“分析”深链验证（顺带回归 analysis 页）
        cdp.eval("""(() => { const a = [...document.querySelectorAll('#rows a')]
            .find(a => (a.getAttribute('href') || '').includes('analysis'));
            if (a) a.click(); })()""")
        time.sleep(1.5)
        url = cdp.eval("location.href")
        check("分析深链跳转", "analysis.html?rid=" in (url or ""), url or "")
    finally:
        if cdp.ws:
            cdp.ws.close()
        if cdp.proc:
            cdp.proc.terminate()

    print("\n" + "=" * 50)
    if issues:
        print(f"发现 {len(issues)} 个问题：" + "、".join(issues))
        raise SystemExit(1)
    print("前端 UI 验收全部通过")


if __name__ == "__main__":
    main()
