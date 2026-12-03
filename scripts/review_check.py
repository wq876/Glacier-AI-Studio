# -*- coding: utf-8 -*-
"""定点复检：精度核验页图片是否真正加载 + 任务页进度条宽度。"""
import sys
import time
import base64
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_test import CDP, BASE

OUT = Path(__file__).resolve().parents[1] / "data" / "_review"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    c = CDP()
    c.launch("about:blank")
    try:
        c.goto(BASE + "/check.html")
        time.sleep(2.0)
        st = None
        for _ in range(40):
            st = c.eval("(()=>{const i=document.getElementById('shot');"
                        "return i?{c:i.complete,w:i.naturalWidth,src:i.src}:null})()")
            if st and st.get("c") and (st.get("w") or 0) > 0:
                break
            time.sleep(0.5)
        print("check img:", st)
        time.sleep(0.6)
        png = c.cmd("Page.captureScreenshot", {"format": "png"})
        (OUT / "check_loaded.png").write_bytes(base64.b64decode(png["data"]))

        c.goto(BASE + "/tasks.html")
        time.sleep(2.5)
        widths = c.eval("(()=>Array.from(document.querySelectorAll('.prog i'))"
                       ".slice(0,6).map(e=>e.style.width))()")
        print("进度条 width:", widths)
        print("状态列:", c.eval("(()=>Array.from(document.querySelectorAll('tbody tr'))"
                              ".slice(0,4).map(r=>r.innerText.replace(/\\s+/g,' ')))()"))
    finally:
        c.close()


if __name__ == "__main__":
    main()
