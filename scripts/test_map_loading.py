# -*- coding: utf-8 -*-
"""T1 地图加载指示器 + T2 进度条测试（CDP 红-绿）。

运行：D:/Miniconda_3/envs/gee/python.exe scripts/test_map_loading.py
"""
import time
from pathlib import Path

from ui_test import CDP, BASE

ROOT = Path(__file__).resolve().parents[1]
issues = []


def check(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + (("  → " + detail) if detail else ""))
    if not ok:
        issues.append(name)


def main():
    cdp = CDP()
    cdp.launch("about:blank")
    try:
        cdp.goto(BASE + "/workbench.html")
        # 页面加载后立即检查（瓦片尚未完成）
        time.sleep(0.6)
        early = cdp.eval("""(() => {
          const m = document.querySelector('.map-loading');
          return {exists: !!m, visible: m ? getComputedStyle(m).display !== 'none' : false,
                  text: m ? m.innerText.trim() : ''};
        })()""")
        check("加载遮罩 DOM 存在", early["exists"], str(early))
        check("加载初期遮罩可见", early["visible"], str(early))
        check("遮罩有提示文字", "加载" in early["text"], early["text"])

        # 等待影像瓦片完成（实测约 8 秒，给 15 秒余量）
        time.sleep(14)
        late = cdp.eval("""(() => {
          const m = document.querySelector('.map-loading');
          return {visible: m ? getComputedStyle(m).display !== 'none' : false};
        })()""")
        check("加载完成后遮罩消失", not late["visible"], str(late))

        # T2 进度条 DOM（任务卡片隐藏时也应在 DOM 中）
        bar = cdp.eval("""(() => {
          const b = document.querySelector('.progress-bar');
          return {exists: !!b};
        })()""")
        check("进度条 DOM 存在", bar["exists"], str(bar))
    finally:
        if cdp.ws:
            cdp.ws.close()
        if cdp.proc:
            cdp.proc.terminate()

    if issues:
        print("\n失败：" + "、".join(issues))
        raise SystemExit(1)
    print("\n地图加载指示器 + 进度条测试通过")


if __name__ == "__main__":
    main()
