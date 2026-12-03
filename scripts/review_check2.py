# -*- coding: utf-8 -*-
"""确认精度核验页在选择已保存成果时显示加权 OA。"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_test import CDP, BASE

OUT = Path(__file__).resolve().parents[1] / "data" / "_review"


def main():
    c = CDP()
    c.launch("about:blank")
    try:
        c.goto(BASE + "/check.html")
        time.sleep(3.0)
        # 选 993004 并触发 change
        c.eval("(()=>{const s=document.getElementById('resSel');"
               "s.value='993004'; s.dispatchEvent(new Event('change'));})()")
        time.sleep(3.0)
        info = c.eval("""(()=>({oa:document.getElementById('rOa').textContent,
          oaW:document.getElementById('rOaW').textContent,
          kappa:document.getElementById('rKappa').textContent,
          n:document.getElementById('rN').textContent}))()""")
        print("已保存成果 #993004 指标:", info)
        c.shot(str(OUT / "fix_check_saved.png"))
    finally:
        c.close()


if __name__ == "__main__":
    main()
