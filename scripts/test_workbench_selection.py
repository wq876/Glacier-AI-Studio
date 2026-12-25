# -*- coding: utf-8 -*-
"""切换影像时的选区保留规则。"""
import sys
import time
import json
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


def check(name, ok, detail=""):
    print(("  PASS " if ok else "  FAIL ") + name + (("  -> " + detail) if detail else ""))
    if not ok:
        raise AssertionError(name)


def main():
    from ui_test import BASE, CDP

    c = CDP()
    try:
        c.launch("about:blank")
        c.goto(BASE + "/workbench.html")
        for _ in range(30):
            time.sleep(1)
            if c.eval("typeof keepSpatialSelectionIfCovered === 'function'"):
                break
        c.eval("(()=>{const s=document.getElementById('imagerySelect');"
               "s.value='9';s.dispatchEvent(new Event('change'));})()")
        time.sleep(3)
        check("测试影像已加载", bool(c.eval("state.current && state.current.id===9")),
              str(c.eval("state.current&&state.current.id")))

        inside = c.eval("JSON.stringify(state.current.bounds)")
        area = c.eval(f"""(()=>{{
          state.polygon=null;
          state.bbox={inside};
          return selectionAreaKm2();
        }})()""")
        check("矩形面积单位正确", area is not None and 18 < area < 21, f"{area:.3f} km²")
        c.eval(f"""(()=>{{
          const b={inside};
          const d=0.002;
          state.polygon={{type:'Polygon',coordinates:[[
            [b[0]+d,b[1]+d],[b[2]-d,b[1]+d],[b[2]-d,b[3]-d],
            [b[0]+d,b[3]-d],[b[0]+d,b[1]+d]
          ]]}};
          state.bbox=[b[0]+d,b[1]+d,b[2]-d,b[3]-d];
          keepSpatialSelectionIfCovered(state.current);
        }})()""")
        check("完整位于影像内的多边形保留", bool(c.eval("!!state.polygon")))

        c.eval(f"""(()=>{{
          const b={inside};
          state.polygon={{type:'Polygon',coordinates:[[
            [b[0]-0.5,b[1]+0.002],[b[0]+0.01,b[1]+0.002],
            [b[0]+0.01,b[1]+0.01],[b[0]-0.5,b[1]+0.01],
            [b[0]-0.5,b[1]+0.002]
          ]]}};
          state.bbox=[b[0]-0.5,b[1]+0.002,b[0]+0.01,b[1]+0.01];
          keepSpatialSelectionIfCovered(state.current);
        }})()""")
        check("部分越界多边形清除", not bool(c.eval("!!state.polygon")))
        toast = c.eval("document.querySelector('.toast')?.textContent || ''")
        check("部分越界给出明确提示", "超出该影像范围" in toast, toast)

        tid = c.eval("Number(document.getElementById('btnLoadHistory').dataset.tid)||null")
        check("存在可加载历史成果", bool(tid), str(tid))
        c.eval("document.getElementById('btnLoadHistory').click()")
        for _ in range(20):
            time.sleep(0.5)
            if c.eval("!!state.resultId"):
                break
        with urllib.request.urlopen(
                f"{BASE}/api/tasks/{int(tid)}/result", timeout=30) as resp:
            result = json.loads(resp.read())
        expected = result.get("bounds")
        center = c.eval("JSON.stringify(map.getCenter())")
        center = json.loads(center)
        if expected:
            check(
                "结果完成后自动定位到输出范围",
                abs(center["lng"] - (expected[0] + expected[2]) / 2) < 0.002
                and abs(center["lat"] - (expected[1] + expected[3]) / 2) < 0.002,
                f"center={center} bounds={expected}",
            )
    finally:
        c.close()
    print("\n工作台选区保留规则测试通过")


if __name__ == "__main__":
    main()
