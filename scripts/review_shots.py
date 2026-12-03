# -*- coding: utf-8 -*-
"""全站巡检截图：8 页逐页截图 + 控制台错误 + 4xx 资源 + 关键 DOM 状态。
仅用于人工视觉审查，写入 data/_review/。"""
import base64
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_test import CDP, BASE

OUT = Path(__file__).resolve().parents[1] / "data" / "_review"
PAGES = [
    ("workbench", "/workbench.html"),
    ("dashboard", "/dashboard.html"),
    ("analysis", "/analysis.html"),
    ("change", "/change.html"),
    ("check", "/check.html"),
    ("tasks", "/tasks.html"),
    ("results", "/results.html"),
    ("index", "/"),
]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    cdp = CDP()
    cdp.launch("about:blank")
    summary = []
    try:
        for name, path in PAGES:
            cdp.eval("window.__errs=[]")
            cdp.goto(BASE + path)
            # 安装错误收集（导航后需重新注入，用 addScriptToEvaluateOnNewDocument 更佳，
            # 这里简单起见：导航后再注入，主要抓异步渲染期错误）
            cdp.eval("""window.__errs=[];window.addEventListener('error',e=>__errs.push('ERR:'+e.message));
                window.addEventListener('unhandledrejection',e=>__errs.push('REJ:'+String(e.reason)));""")
            time.sleep(3.0)
            # 滚动到底触发懒加载/图表动画，再回顶
            cdp.eval("window.scrollTo(0, document.body.scrollHeight)")
            time.sleep(1.5)
            cdp.eval("window.scrollTo(0,0)")
            time.sleep(0.8)
            # 全页截图
            metrics = cdp.cmd("Page.getLayoutMetrics")
            ch = metrics.get("cssContentSize", {}).get("height", 950)
            w = metrics.get("cssContentSize", {}).get("width", 1680)
            clip = {"x": 0, "y": 0, "width": w, "height": min(ch, 4000), "scale": 1}
            png = cdp.cmd("Page.captureScreenshot",
                          {"format": "png", "captureBeyondViewport": True, "clip": clip})
            (OUT / f"{name}.png").write_bytes(base64.b64decode(png["data"]))
            errs = cdp.eval("JSON.stringify(window.__errs||[])")
            bad = cdp.eval("""JSON.stringify(performance.getEntriesByType('resource')
                .filter(r => r.responseStatus >= 400).map(r => r.name))""")
            title = cdp.eval("document.title")
            summary.append({"page": name, "h": round(ch), "title": title,
                            "errs": errs, "bad_res": bad})
            print(f"{name:10} h={round(ch):5} title={title} errs={errs} 4xx={bad}")
    finally:
        cdp.close()
    print("\n=== SUMMARY ===")
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
