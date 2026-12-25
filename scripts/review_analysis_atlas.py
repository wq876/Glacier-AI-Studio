# -*- coding: utf-8 -*-
"""分析图版桌面端交互审查：联动筛选、双分辨率布局与预览图版。"""
import base64
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_test import BASE, CDP, wait_val

OUT = Path(__file__).resolve().parents[1] / "data" / "_review" / "analysis_atlas"


def shot(cdp, name):
    metrics = cdp.cmd("Page.getLayoutMetrics")
    size = metrics.get("cssContentSize", {})
    width = size.get("width", 1680)
    height = min(size.get("height", 950), 3200)
    png = cdp.cmd("Page.captureScreenshot", {
        "format": "png", "captureBeyondViewport": True,
        "clip": {"x": 0, "y": 0, "width": width, "height": height, "scale": 1},
    })
    path = OUT / name
    path.write_bytes(base64.b64decode(png["data"]))
    return {"path": str(path), "width": round(width), "height": round(height)}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    review_rid = os.environ.get("GLACIER_REVIEW_RID", "").strip()
    page_url = f"{BASE}/analysis.html" + (f"?rid={review_rid}" if review_rid else "")
    cdp = CDP()
    cdp.launch("about:blank")
    report = {"errors": [], "screens": []}
    try:
        cdp.cmd("Page.addScriptToEvaluateOnNewDocument", {
            "source": """window.__errs=[];
              addEventListener('error',e=>__errs.push('ERR:'+e.message));
              addEventListener('unhandledrejection',e=>__errs.push('REJ:'+String(e.reason)));"""
        })
        for width, height, name in [
            (1680, 950, "analysis_1680.png"),
            (1440, 900, "analysis_1440.png"),
        ]:
            cdp.cmd("Emulation.setDeviceMetricsOverride", {
                "width": width, "height": height,
                "deviceScaleFactor": 1, "mobile": False,
            })
            cdp.goto(page_url)
            ready = wait_val(
                cdp,
                "!!(window.AnalysisApp && AnalysisApp.reviewState().mapLoaded)",
                lambda value: value is True,
                timeout=60,
                interval=0.5,
            )
            if not ready:
                raise RuntimeError("分析图版未完成初始化")
            wait_val(
                cdp,
                "document.getElementById('mapLoading').classList.contains('hidden')",
                lambda value: value is True,
                timeout=20,
                interval=0.5,
            )
            time.sleep(8)
            design = json.loads(cdp.eval("""JSON.stringify({
              titleSize: parseFloat(getComputedStyle(document.querySelector('.page-head h1')).fontSize),
              panelSize: parseFloat(getComputedStyle(document.querySelector('.rail-head h2')).fontSize),
              legendRows: document.querySelectorAll('#compositionLegend .composition-item').length,
              compositionSeries: (echarts.getInstanceByDom(
                document.getElementById('chartComposition'))?.getOption().series?.[0]?.data || []).length,
              overflowX: document.documentElement.scrollWidth > innerWidth + 1
            })"""))
            if design["titleSize"] < 28 or design["panelSize"] < 15:
                raise RuntimeError(f"分析页字号层级不足: {design}")
            if design["legendRows"] != 3 or design["compositionSeries"] < 2:
                raise RuntimeError(f"分类构成图数据不完整: {design}")
            if design["overflowX"]:
                raise RuntimeError("分析页出现横向溢出")
            report[f"design_{width}"] = design
            report["screens"].append(shot(cdp, name))
            report[f"state_{width}"] = json.loads(
                cdp.eval("JSON.stringify(AnalysisApp.reviewState())"))

        cdp.cmd("Emulation.setDeviceMetricsOverride", {
            "width": 1680, "height": 950, "deviceScaleFactor": 1, "mobile": False,
        })
        cdp.goto(page_url)
        wait_val(cdp, "!!(window.AnalysisApp && AnalysisApp.reviewState().mapLoaded)",
                 lambda value: value is True, timeout=60, interval=0.5)
        cdp.eval(
            "document.getElementById('chartZone').scrollIntoView({block:'center'})")
        time.sleep(0.4)
        bar_point = cdp.eval("""(() => {
          const chart = echarts.getInstanceByDom(document.getElementById('chartZone'));
          const option = chart.getOption();
          const debris = option.series?.[1]?.data || [];
          const ice = option.series?.[0]?.data || [];
          const index = debris.findIndex((v, i) =>
            Number(v) > 0 || Number(ice[i]) > 0);
          if (index < 0) return null;
          const value = Number(option.series[0].data[index] || 0) + Number(debris[index] || 0);
          const horizontal = option.yAxis?.[0]?.type === 'category';
          const px = chart.convertToPixel(
            {seriesIndex: 0},
            horizontal ? [value * 0.45, index] : [index, value * 0.45]
          );
          const rect = document.getElementById('chartZone').getBoundingClientRect();
          return {index, x: rect.left + px[0], y: rect.top + px[1]};
        })()""")
        if not bar_point:
            raise RuntimeError("没有可用于联动的非空地形分带")
        cdp.mouse("mousePressed", bar_point["x"], bar_point["y"])
        cdp.mouse("mouseReleased", bar_point["x"], bar_point["y"])
        time.sleep(2)
        report["filter_state"] = json.loads(
            cdp.eval("JSON.stringify(AnalysisApp.reviewState())"))
        report["screens"].append(shot(cdp, "analysis_filtered.png"))

        cdp.eval("AnalysisApp.clearFilter()")
        cdp.eval("AnalysisApp.showTab('uncertainty')")
        time.sleep(1)
        report["screens"].append(shot(cdp, "analysis_uncertainty.png"))
        cdp.eval("AnalysisApp.showTab('terrain')")

        # 条件图版在真实小区域不会出现，用同一渲染函数注入样例检查布局。
        cdp.eval("""AnalysisApp.renderAspectPreview({
          area_km2: 268.4, relief_m: 1260, aspect_enabled: true,
          thresholds: {min_area_km2: 100, min_relief_m: 300},
          aspect_zones: ['北','东北','东','东南','南','西南','西','西北'].map((s,i) => ({
            sector:s, lower:i*45, upper:(i+1)*45,
            bare_ice_km2: [12,18,26,20,15,19,24,16][i],
            debris_km2: [3,5,7,6,4,5,6,4][i],
            glacier_km2: [15,23,33,26,19,24,30,20][i]
          }))
        }); AnalysisApp.showTab('terrain');""")
        time.sleep(1)
        report["screens"].append(shot(cdp, "analysis_aspect_preview.png"))

        cdp.eval("""AnalysisApp.renderSeriesPreview({
          common_area_km2: 9.78,
          series: [
            {result_id:1,label:'2020-07',timestamp:'2020-07-01',glacier_area_km2:10.82,bare_ice_area_km2:8.63,debris_area_km2:2.19,debris_ratio:0.2024},
            {result_id:2,label:'2022-07',timestamp:'2022-07-01',glacier_area_km2:10.54,bare_ice_area_km2:8.20,debris_area_km2:2.34,debris_ratio:0.2220},
            {result_id:3,label:'2024-07',timestamp:'2024-07-01',glacier_area_km2:10.21,bare_ice_area_km2:7.79,debris_area_km2:2.42,debris_ratio:0.2370},
            {result_id:4,label:'2026-07',timestamp:'2026-07-01',glacier_area_km2:9.88,bare_ice_area_km2:7.47,debris_area_km2:2.41,debris_ratio:0.2439}
          ]
        }); AnalysisApp.showTab('series');""")
        time.sleep(1)
        report["screens"].append(shot(cdp, "analysis_series_preview.png"))
        report["errors"] = json.loads(cdp.eval("JSON.stringify(window.__errs || [])"))
        bad_resources = json.loads(cdp.eval("""JSON.stringify(
          performance.getEntriesByType('resource')
            .filter(r => r.responseStatus >= 400).map(r => r.name))"""))
        report["bad_resources"] = bad_resources
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if (report["errors"] or bad_resources
                or not report["filter_state"]["filterVisible"]):
            raise SystemExit(1)
    finally:
        cdp.close()


if __name__ == "__main__":
    main()
