# -*- coding: utf-8 -*-
"""坡度 5° 扇区指纹图的真实浏览器契约测试。

验收重点：
1. 专题分析页的坡度图使用 5° 分带，而不是粗分带柱状图；
2. 无表碛成果仍能正常显示裸冰扇区，并明确标注表碛未检出；
3. 点击坡度扇区后，主图联动筛选仍然可用。
"""
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_test import BASE, CDP, wait_val

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


OUT = Path(__file__).resolve().parents[1] / "data" / "_review" / "slope_rosette"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rid = os.environ.get("GLACIER_REVIEW_RID", "993062").strip()
    cdp = CDP()
    report = {"errors": []}
    try:
        cdp.launch("about:blank")
        cdp.cmd("Page.addScriptToEvaluateOnNewDocument", {
            "source": """window.__errs=[];
              addEventListener('error',e=>__errs.push('ERR:'+e.message));
              addEventListener('unhandledrejection',e=>__errs.push('REJ:'+String(e.reason)));"""
        })
        cdp.cmd("Emulation.setDeviceMetricsOverride", {
            "width": 1680, "height": 950,
            "deviceScaleFactor": 1, "mobile": False,
        })
        cdp.goto(f"{BASE}/analysis.html?rid={rid}")
        loaded = wait_val(
            cdp,
            "!!(window.AnalysisApp && AnalysisApp.reviewState().mapLoaded)",
            lambda value: value is True,
            timeout=60,
            interval=0.5,
        )
        if not loaded:
            debug = {
                "errors": cdp.eval("JSON.stringify(window.__errs || [])"),
                "empty": cdp.eval(
                    "document.getElementById('empty')?.textContent || ''"),
                "caveat": cdp.eval(
                    "document.getElementById('summaryCaveat')?.textContent || ''"),
                "status": cdp.eval(
                    "document.getElementById('sysText')?.textContent || ''"),
                "state": cdp.eval(
                    "window.AnalysisApp ? JSON.stringify(AnalysisApp.reviewState()) : null"),
            }
            raise RuntimeError(f"分析页未完成加载: {debug}")
        # 坡度独立成章后，先进入坡度章节再检查像素与点击联动。
        cdp.eval("AnalysisApp.showTab('slope')")
        time.sleep(1)

        state = json.loads(cdp.eval(
            "JSON.stringify(AnalysisApp.reviewState())"))
        report["state"] = state
        assert state.get("slopeGranularity") == 5, state
        assert state.get("slopeBands", 0) >= 10, state

        option = json.loads(cdp.eval("""JSON.stringify(
          echarts.getInstanceByDom(document.getElementById('chartSlopeAtlas'))
            ?.getOption() || {})"""))
        report["series_type"] = option.get("series", [{}])[0].get("type")
        assert report["series_type"] == "custom", report["series_type"]

        no_debris = json.loads(cdp.eval("""JSON.stringify({
          flagged: document.getElementById('chartSlopeAtlas').dataset.slopeNoDebris === 'true',
          status: document.getElementById('slopeNoDebris')?.textContent || ''
        })"""))
        report["no_debris"] = no_debris
        if state.get("slopeDebrisTotal", 0) <= 0:
            assert no_debris["flagged"], no_debris
            assert "未检出表碛" in no_debris["status"], no_debris

        pixel = json.loads(cdp.eval("""JSON.stringify((()=>{
          const dom=document.getElementById('chartSlopeAtlas');
          const chart=echarts.getInstanceByDom(dom);
          const width=chart.getWidth(), height=chart.getHeight();
          const showSummary=width>=560;
          const radius=Math.max(86, Math.min(height*0.75,
            showSummary ? width*0.40 : width*0.76));
          const cx=showSummary ? Math.max(58,width*0.10) : Math.max(48,width*0.12);
          const cy=height-60;
          const angle=7.5*Math.PI/180;
          const distance=radius*0.48;
          const x=Math.round(cx+distance*Math.cos(angle));
          const y=Math.round(cy-distance*Math.sin(angle));
          const canvas=chart.getZr().painter.getRenderedCanvas({
            pixelRatio:1, backgroundColor:'#07101d'
          });
          const px=canvas.getContext('2d').getImageData(x,y,1,1).data;
          return {x,y,rgba:[px[0],px[1],px[2],px[3]]};
        })())"""))
        report["pixel"] = pixel
        r, g, b, alpha = pixel["rgba"]
        assert alpha > 0 and (b > 120 or r > 150), pixel
        if state.get("slopeDebrisTotal", 0) <= 0:
            assert b > g > r, pixel

        cdp.eval(
            "document.getElementById('chartSlopeAtlas')"
            ".scrollIntoView({block:'center'})")
        time.sleep(0.8)
        point = json.loads(cdp.eval("""JSON.stringify((()=>{
          const chart=echarts.getInstanceByDom(
            document.getElementById('chartSlopeAtlas'));
          const rect=document.getElementById('chartSlopeAtlas').getBoundingClientRect();
          const width=chart.getWidth(), height=chart.getHeight();
          const showSummary=width>=560;
          const radius=Math.max(86, Math.min(height*0.75,
            showSummary ? width*0.40 : width*0.76));
          const cx=showSummary ? Math.max(58,width*0.10) : Math.max(48,width*0.12);
          const cy=height-60;
          const angle=7.5*Math.PI/180;
          const distance=radius*0.48;
          return {
            x:rect.left+cx+distance*Math.cos(angle),
            y:rect.top+cy-distance*Math.sin(angle)
          };
        })())"""))
        report["click_point"] = point
        cdp.mouse("mousePressed", point["x"], point["y"])
        cdp.mouse("mouseReleased", point["x"], point["y"])
        wait_val(
            cdp,
            "AnalysisApp.reviewState().filterVisible",
            lambda value: value is True,
            timeout=30,
            interval=0.5,
        )
        report["filter_state"] = json.loads(cdp.eval(
            "JSON.stringify(AnalysisApp.reviewState())"))
        assert report["filter_state"].get("filterVisible") is True
        assert report["filter_state"].get("activeZoneKind") == "slope"

        cdp.eval("AnalysisApp.clearFilter()")
        cdp.eval(
            "document.querySelector('#metricSeg button[data-kind=slope]').click()")
        time.sleep(0.8)
        compact = json.loads(cdp.eval("""JSON.stringify((()=>{
          const chart=echarts.getInstanceByDom(document.getElementById('chartZone'));
          return {
            metric: AnalysisApp.reviewState().metric,
            type: chart.getOption().series?.[0]?.type,
            sectors: chart.getZr().storage.getDisplayList()
              .filter(item => item.type === 'sector').length
          };
        })())"""))
        report["compact"] = compact
        assert compact["metric"] == "slope", compact
        assert compact["type"] == "custom", compact
        assert compact["sectors"] >= 1, compact

        cdp.shot(OUT / f"slope_rosette_{rid}.png")
        report["errors"] = json.loads(cdp.eval(
            "JSON.stringify(window.__errs || [])"))
        assert not report["errors"], report["errors"]
        print(json.dumps(report, ensure_ascii=False, indent=2))
    finally:
        cdp.close()


if __name__ == "__main__":
    main()
