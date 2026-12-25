# -*- coding: utf-8 -*-
"""行政区三级联动与常驻选区操作区测试。"""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))


def check(name, ok, detail=""):
    print(("  PASS " if ok else "  FAIL ") + name + (("  -> " + detail) if detail else ""))
    if not ok:
        raise AssertionError(name)


def test_children():
    from app import regions

    provinces = regions.children(100000)
    check("省级列表可读取", len(provinces) >= 30, str(len(provinces)))
    check("省级列表含新疆", any(x["adcode"] == 650000 for x in provinces))
    cities = regions.children(650000)
    check("新疆城市列表含乌鲁木齐", any(x["adcode"] == 650100 for x in cities))
    districts = regions.children(650100)
    check("乌鲁木齐区县列表含天山区", any(x["adcode"] == 650102 for x in districts))


def test_ui():
    from ui_test import BASE, CDP

    c = CDP()
    try:
        c.launch("about:blank")
        c.cmd(
            "Page.addScriptToEvaluateOnNewDocument",
            {"source": "window.__errs=[];addEventListener('error',e=>__errs.push(e.message));"},
        )
        c.goto(BASE + "/workbench.html")
        for _ in range(30):
            time.sleep(1)
            if c.eval("!!document.getElementById('regionProvince')"):
                break
        check("三级行政区控件存在",
              all(bool(c.eval(f"!!document.getElementById('{i}')"))
                  for i in ("regionProvince", "regionCity", "regionDistrict")))
        check("省份列表已加载",
              c.eval("document.querySelectorAll('#regionProvince option').length") >= 30)

        c.eval("(()=>{const s=document.getElementById('regionProvince');"
               "s.value='650000';s.dispatchEvent(new Event('change'));})()")
        time.sleep(2)
        check("选择省份后加载城市",
              c.eval("[...document.querySelectorAll('#regionCity option')].some(o=>o.value==='650100')"))

        c.eval("(()=>{const s=document.getElementById('regionCity');"
               "s.value='650100';s.dispatchEvent(new Event('change'));})()")
        time.sleep(2)
        check("选择城市后加载区县",
              c.eval("[...document.querySelectorAll('#regionDistrict option')].some(o=>o.value==='650102')"))

        c.eval("(()=>{const s=document.getElementById('regionDistrict');"
               "s.value='650102';s.dispatchEvent(new Event('change'));})()")
        time.sleep(3)
        check("选择区县后名称正确",
              "天山区" in (c.eval("document.getElementById('regionPicked').innerText") or ""),
              c.eval("document.getElementById('regionPicked').innerText") or "")
        check("未选影像时常驻摘要保留行政区",
              "天山区" in (c.eval("document.getElementById('dockSummary').textContent") or ""),
              c.eval("document.getElementById('dockSummary').textContent") or "")
        c.eval("(()=>{const s=document.getElementById('imagerySelect');"
               "s.value='9';s.dispatchEvent(new Event('change'));})()")
        time.sleep(4)
        check("先选区后选影像会自动复核重叠",
              "无重叠" in (c.eval("document.getElementById('regionPicked').innerText") or ""),
              c.eval("document.getElementById('regionPicked').innerText") or "")

        # 常驻操作区：构造影像 #9 内的有效多边形
        c.eval("""(()=>{
          state.current={id:9,name:'研究区 2025 年 Sentinel-2',bounds:[80.053456,42.133233,80.099720,42.179406],res:0.00009,band_count:8};
          state.polygon={type:'Polygon',coordinates:[[
            [80.055,42.135],[80.095,42.136],[80.092,42.177],
            [80.057,42.175],[80.055,42.135]
          ]]};
          state.bbox=[80.055,42.135,80.095,42.177];
          document.getElementById('btnRun').disabled=false;
          updateBboxInfo(state.bbox);
          updateSideDock();
        })()""")
        time.sleep(1)
        rect = c.eval("JSON.stringify(document.getElementById('sideDock').getBoundingClientRect())")
        rect = json.loads(rect)
        check("常驻操作区位于桌面视口内",
              rect["bottom"] <= 950 and rect["height"] > 40,
              json.dumps(rect))
        summary = c.eval("document.getElementById('dockSummary').textContent")
        check("常驻摘要显示面积", "13.862" in summary, summary)
        check("常驻主操作可用", c.eval("document.getElementById('btnDockRun').disabled") is False)

        c.eval("""window.__dockPayload=null;
          window.fetch=function(u,o){
            if(String(u)==='/api/tasks'){
              window.__dockPayload=JSON.parse(o.body);
              return new Promise(()=>{});
            }
            return Promise.reject(new Error('blocked'));
          };""")
        c.eval("document.getElementById('btnDockRun').click()")
        time.sleep(1)
        payload = c.eval("window.__dockPayload")
        check("常驻操作区可提交任务 payload",
              payload and payload.get("imagery_id") == 9 and payload.get("polygon") is not None,
              json.dumps(payload, ensure_ascii=False))
        check("页面无脚本错误", c.eval("(window.__errs||[]).length") == 0,
              str(c.eval("window.__errs||[]")))
    finally:
        c.close()


def main():
    test_children()
    test_ui()
    print("\n行政区三级联动与常驻操作区测试通过")


if __name__ == "__main__":
    main()
