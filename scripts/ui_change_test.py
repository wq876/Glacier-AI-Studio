# -*- coding: utf-8 -*-
"""变化监测页真实浏览器验收：年份校验 + 已有成果分析 + 图表渲染 + 截图。"""
import base64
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
        cdp.goto(BASE + "/change.html")
        time.sleep(2.0)
        print("=== 变化监测页 UI 验收 ===")
        check("页面标题", "变化监测" in (cdp.eval("document.title") or ""))

        years = cdp.eval("""({
          y1: document.getElementById('yearT1').value,
          y2: document.getElementById('yearT2').value,
          opts: document.getElementById('yearT1').options.length
        })""")
        check("年份下拉 2016 起", years["opts"] >= 10 and years["y1"] >= "2016", str(years))

        results = cdp.eval("document.getElementById('resT1').options.length")
        check("成果下拉已加载", results >= 7, f"n={results}")

        # 1 年间距：警告但仍可提交
        cdp.eval("""(() => { const a=document.getElementById('yearT2');
          a.value=String(Number(document.getElementById('yearT1').value)+1);
          a.dispatchEvent(new Event('change')); })()""")
        note1 = cdp.eval("document.getElementById('gapNote').textContent")
        check("1年间距给出警告", "1 年间距" in note1 and "影像不全" in note1, note1[:60])
        disabled1 = cdp.eval("document.getElementById('btnRun').disabled")
        check("1年间距允许提交", disabled1 is False, f"disabled={disabled1}")

        # 同年：禁止提交
        cdp.eval("""(() => { const a=document.getElementById('yearT2');
          a.value=document.getElementById('yearT1').value;
          a.dispatchEvent(new Event('change')); })()""")
        disabled2 = cdp.eval("document.getElementById('btnRun').disabled")
        check("同年份禁止提交", disabled2 is True, f"disabled={disabled2}")

        # 用已有成果跑真实变化分析（T1=24,T2=30）
        cdp.eval("""(() => {
          document.getElementById('resT1').value='24';
          document.getElementById('resT2').value='30';
          document.getElementById('btnFromResults').click();
        })()""")
        time.sleep(4)
        shown = cdp.eval("document.getElementById('resultArea').style.display")
        check("结果区已显示", shown == "block", f"display={shown}")

        kpi = cdp.eval("document.getElementById('kGlacier').textContent")
        check("KPI 有真实数值", "km²" in kpi and "—" not in kpi, kpi)

        charts = cdp.eval("""({
          matrix: document.querySelectorAll('#chartMatrix canvas').length,
          bar: document.querySelectorAll('#chartBar canvas').length
        })""")
        check("ECharts 两图渲染", charts["matrix"] > 0 and charts["bar"] > 0, str(charts))

        detail = cdp.eval("document.getElementById('detail').innerText")
        check("变化明细含真实数据", "裸冰" in detail and "表碛" in detail, detail[:80].replace("\n", " "))

        shot = DATA / "_shot_change.png"
        png = cdp.cmd("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": True})
        shot.write_bytes(base64.b64decode(png["data"]))
        print(f"  截图：{shot}")
    finally:
        if cdp.ws:
            cdp.ws.close()
        if cdp.proc:
            cdp.proc.terminate()

    print("\n" + "=" * 55)
    if issues:
        print(f"发现 {len(issues)} 个问题：" + "、".join(issues))
        raise SystemExit(1)
    print("变化监测前端验收全部通过")


if __name__ == "__main__":
    main()
