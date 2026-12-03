# -*- coding: utf-8 -*-
"""量化首屏可见性：框选按钮相对视口位置。"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_test import CDP, BASE


def main():
    c = CDP()
    c.launch("about:blank")
    try:
        c.goto(BASE + "/workbench.html")
        time.sleep(3.5)
        r = c.eval("""(()=>{
          const vh=window.innerHeight, vw=window.innerWidth;
          const ids=['btnDraw','btnPoly','btnBboxGee','btnGeeRun','imagerySelect'];
          const o={vh,vw};
          for(const id of ids){const e=document.getElementById(id); if(!e){o[id]=null;continue;}
            const b=e.getBoundingClientRect(); o[id]={top:Math.round(b.top),bottom:Math.round(b.bottom),visible:b.top>=0&&b.bottom<=vh};}
          const sc=document.querySelector('.side-scroll');
          if(sc){o.sideScroll={client:sc.clientHeight,scroll:sc.scrollHeight};}
          return o;})()""")
        import json
        print(json.dumps(r, ensure_ascii=False, indent=1))
    finally:
        c.close()


if __name__ == "__main__":
    main()
