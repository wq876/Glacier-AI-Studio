# -*- coding: utf-8 -*-
"""专题分析章节导航、地形分带构成与键盘切换验收。"""
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_test import BASE, CDP, wait_val

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"E:\Codex\projects\Glacier_AI_Studio_design_review\phase3_analysis")
RID = os.environ.get("GLACIER_REVIEW_RID", "993061").strip()


def visible_panel(cdp):
    return json.loads(cdp.eval("""JSON.stringify((() => {
      const panels = [...document.querySelectorAll('.chapter-panel')];
      const visible = panels.filter((panel) => !panel.hidden);
      const active = document.querySelector('#atlasTabs button.on');
      return {
        panel: visible[0]?.id || '',
        count: visible.length,
        tab: active?.dataset.tab || '',
        overflowX: document.documentElement.scrollWidth > innerWidth + 1,
      };
    })())"""))


def open_analysis(cdp, width, height):
    cdp.cmd("Emulation.setDeviceMetricsOverride", {
        "width": width, "height": height,
        "deviceScaleFactor": 1, "mobile": False,
    })
    cdp.goto(f"{BASE}/analysis.html?rid={RID}")
    loaded = wait_val(
        cdp,
        "!!(window.AnalysisApp && AnalysisApp.reviewState().mapLoaded)",
        lambda value: value is True,
        timeout=60,
        interval=0.5,
    )
    assert loaded, "专题页未完成初始化"
    time.sleep(2)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    cdp = CDP()
    report = {}
    try:
        cdp.launch("about:blank")
        open_analysis(cdp, 1680, 950)

        report["initial"] = visible_panel(cdp)
        assert report["initial"] == {
            "panel": "panel-overview", "count": 1, "tab": "overview", "overflowX": False,
        }, report["initial"]
        tabs = json.loads(cdp.eval("""JSON.stringify(
          [...document.querySelectorAll('#atlasTabs button')]
            .filter((button) => !button.hidden)
            .map((button) => button.dataset.tab))"""))
        report["tabs"] = tabs
        assert tabs == ["overview", "composition", "terrain", "slope", "uncertainty", "trace"], tabs
        assert cdp.eval(
            "getComputedStyle(document.getElementById('tabSeries')).display"
        ) == "none", "无多期数据时隐藏按钮不得显示"
        report["elevationStep"] = json.loads(cdp.eval(
            "JSON.stringify(AnalysisApp.reviewState().elevationStep)"))
        assert report["elevationStep"] == 100, report["elevationStep"]
        cdp.eval(
            "document.getElementById('chartZone').scrollIntoView({block:'center'})")
        time.sleep(0.35)
        bar_point = json.loads(cdp.eval("""JSON.stringify((() => {
          const chart = echarts.getInstanceByDom(document.getElementById('chartZone'));
          const option = chart.getOption();
          const ice = option.series?.[0]?.data || [];
          const debris = option.series?.[1]?.data || [];
          const index = ice.findIndex((v, i) => Number(v) > 0 || Number(debris[i]) > 0);
          if (index < 0) return null;
          const value = Number(ice[index]) + Number(debris[index]);
          const px = chart.convertToPixel({ seriesIndex: 0 }, [value * 0.45, index]);
          const rect = document.getElementById('chartZone').getBoundingClientRect();
          return { index, x: rect.left + px[0], y: rect.top + px[1] };
        })())"""))
        assert bar_point, "100m 高程图没有可点击分带"
        cdp.mouse("mousePressed", bar_point["x"], bar_point["y"])
        cdp.mouse("mouseReleased", bar_point["x"], bar_point["y"])
        time.sleep(1.2)
        clicked = json.loads(cdp.eval(
            "JSON.stringify(AnalysisApp.reviewState().activeZone)"))
        report["clickedZone"] = clicked
        assert clicked, ("点击 100m 高程分带后没有触发地图筛选", bar_point)
        assert clicked["zone"]["upper"] - clicked["zone"]["lower"] == 100, clicked
        cdp.eval("AnalysisApp.clearFilter()")
        cdp.eval("window.scrollTo(0, 0)")
        time.sleep(0.35)
        cdp.shot(OUT / "analysis_overview_1680.png")

        cdp.eval("document.querySelector('#atlasTabs button[data-tab=composition]').click()")
        time.sleep(0.8)
        report["composition"] = visible_panel(cdp)
        assert report["composition"]["panel"] == "panel-composition", report["composition"]
        band = json.loads(cdp.eval("""JSON.stringify((() => {
          const chart = echarts.getInstanceByDom(document.getElementById('chartBandComposition'));
          return {
            canvas: !!document.querySelector('#chartBandComposition canvas'),
            series: chart?.getOption().series?.length || 0,
            width: document.getElementById('chartBandComposition').getBoundingClientRect().width,
          };
        })())"""))
        report["band"] = band
        assert band["canvas"] and band["series"] >= 2 and band["width"] >= 600, band
        cdp.shot(OUT / "analysis_composition_1680.png")

        # 真实方向键从“分类”进入下一章“地形”。
        cdp.cmd("Input.dispatchKeyEvent", {"type": "keyDown", "key": "ArrowRight", "code": "ArrowRight"})
        cdp.cmd("Input.dispatchKeyEvent", {"type": "keyUp", "key": "ArrowRight", "code": "ArrowRight"})
        time.sleep(0.8)
        report["keyboard"] = visible_panel(cdp)
        assert report["keyboard"]["panel"] == "panel-terrain", report["keyboard"]
        terrain = json.loads(cdp.eval("""JSON.stringify({
          profile: !!document.querySelector('#chartTerrainProfile canvas'),
          hypso: !!document.querySelector('#chartHypso canvas'),
          slopeInTerrain: !!document.querySelector('#panel-terrain #chartSlopeAtlas')
        })"""))
        report["terrain"] = terrain
        assert terrain == {"profile": True, "hypso": True, "slopeInTerrain": False}, terrain
        cdp.shot(OUT / "analysis_terrain_1680.png")

        cdp.eval("document.querySelector('#atlasTabs button[data-tab=slope]').click()")
        time.sleep(0.8)
        slope = json.loads(cdp.eval("""JSON.stringify((() => {
          const el = document.getElementById('chartSlopeAtlas');
          const chart = echarts.getInstanceByDom(el);
          return {
            panel: [...document.querySelectorAll('.chapter-panel')].find((p) => !p.hidden)?.id,
            width: el.getBoundingClientRect().width,
            type: chart?.getOption().series?.[0]?.type,
            insight: document.getElementById('slopeInsights')?.innerText || '',
          };
        })())"""))
        report["slope"] = slope
        assert slope["panel"] == "panel-slope", slope
        assert slope["width"] >= 760 and slope["type"] == "custom", slope
        assert "中位坡度" in slope["insight"], slope
        cdp.shot(OUT / "analysis_slope_1680.png")

        cdp.eval("AnalysisApp.showTab('uncertainty')")
        time.sleep(0.6)
        assert visible_panel(cdp)["panel"] == "panel-uncertainty"
        cdp.eval("AnalysisApp.showTab('trace')")
        time.sleep(0.4)
        assert visible_panel(cdp)["panel"] == "panel-trace"

        cdp.cmd("Emulation.setDeviceMetricsOverride", {
            "width": 1440, "height": 900,
            "deviceScaleFactor": 1, "mobile": False,
        })
        time.sleep(0.8)
        report["desktop1440"] = visible_panel(cdp)
        assert report["desktop1440"]["overflowX"] is False, report["desktop1440"]

        print(json.dumps(report, ensure_ascii=False, indent=2))
    finally:
        cdp.close()


if __name__ == "__main__":
    main()
