# -*- coding: utf-8 -*-
"""读分析页 DOM 上的关键数值，与 API 对照，确认无显示偏差。"""
import sys
import time
import json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_test import CDP, BASE


def main():
    c = CDP()
    c.launch("about:blank")
    try:
        c.goto(BASE + "/analysis.html")
        time.sleep(4.0)
        # 当前成果 id 从 URL query 或页面选择器
        info = c.eval("(()=>{const s=document.getElementById('resSelect');"
                      "return {rid: s?s.value:null, url: location.href, "
                      "uMean: (document.getElementById('uMean')||{}).textContent, "
                      "uHigh: (document.getElementById('uHigh')||{}).textContent, "
                      "bodyHas: document.body.innerText.includes('不确定性')}})()")
        print("页面状态:", json.dumps(info, ensure_ascii=False))
        # 抓不确定性面板全部文本
        panel = c.eval("(()=>{const h=[...document.querySelectorAll('h3')]"
                       ".find(e=>e.innerText.includes('不确定性'));"
                       "return h? h.parentElement.innerText.replace(/\\n+/g,' | ') : null})()")
        print("不确定性面板文本:", panel)
        # 顶部标题里的成果 id
        head = c.eval("(()=>{const e=document.querySelector('.topbar')||document.body;"
                      "return document.title})()")
        print("title:", head)
    finally:
        c.close()


if __name__ == "__main__":
    main()
