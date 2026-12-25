# -*- coding: utf-8 -*-
"""桌面端设计改版回归：统一壳层、纸面图版和总览布局。"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_test import BASE, CDP, wait_val

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def inspect(cdp, url, expression):
    cdp.goto(url)
    time.sleep(5)
    return json.loads(cdp.eval(f"JSON.stringify(({expression})())"))


def main():
    cdp = CDP()
    report = {}
    try:
        cdp.launch("about:blank")
        cdp.cmd("Emulation.setDeviceMetricsOverride", {
            "width": 1680, "height": 950,
            "deviceScaleFactor": 1, "mobile": False,
        })
        cdp.goto(f"{BASE}/")
        time.sleep(3)
        report["entry"] = json.loads(cdp.eval("""JSON.stringify({
          path: location.pathname,
          heading: document.querySelector('h1')?.textContent.trim() || ''
        })"""))
        assert report["entry"]["path"] == "/workbench.html", report["entry"]
        assert "智能解译" in report["entry"]["heading"], report["entry"]

        pages = {
            "tasks": f"{BASE}/tasks.html",
            "results": f"{BASE}/results.html",
            "change": f"{BASE}/change.html",
            "check": f"{BASE}/check.html",
        }
        for name, url in pages.items():
            report[name] = inspect(cdp, url, """() => {
              const h1 = document.querySelector('h1');
              const card = document.querySelector('.card');
              return {
                titleSize: h1 ? parseFloat(getComputedStyle(h1).fontSize) : null,
                cardRadius: card ? parseFloat(getComputedStyle(card).borderRadius) : null,
                overflowX: document.documentElement.scrollWidth > innerWidth + 1
              };
            }""")
            assert report[name]["titleSize"] >= 26, (name, report[name])
            assert report[name]["cardRadius"] <= 8, (name, report[name])
            assert report[name]["overflowX"] is False, (name, report[name])

        cdp.goto(f"{BASE}/dashboard.html")
        time.sleep(7)
        report["dashboard"] = json.loads(cdp.eval("""JSON.stringify((() => {
          const main = document.querySelector('.main');
          const map = document.querySelector('.mapcard');
          const side = document.querySelector('.side');
          const elev = echarts.getInstanceByDom(document.getElementById('elevMini'))
            ?.getOption();
          const slope = echarts.getInstanceByDom(document.getElementById('slopeMini'))
            ?.getOption();
          return {
            columns: getComputedStyle(main).gridTemplateColumns,
            mapWidth: map?.getBoundingClientRect().width || 0,
            sideWidth: side?.getBoundingClientRect().width || 0,
            heading: document.querySelector('h1')?.textContent.trim() || '',
            elevationBins: elev?.xAxis?.[0]?.data?.length || 0,
            slopeBins: slope?.xAxis?.[0]?.data?.length || 0,
            brief: document.getElementById('briefHeadline')?.textContent || '',
            overflowX: document.documentElement.scrollWidth > innerWidth + 1
          };
        })())"""))
        assert report["dashboard"]["mapWidth"] <= 650, report["dashboard"]
        assert report["dashboard"]["sideWidth"] > report["dashboard"]["mapWidth"], report["dashboard"]
        assert report["dashboard"]["heading"] == "分析结果总览", report["dashboard"]
        assert report["dashboard"]["elevationBins"] >= 5, report["dashboard"]
        assert report["dashboard"]["slopeBins"] >= 5, report["dashboard"]
        assert "正在整理" not in report["dashboard"]["brief"], report["dashboard"]
        assert report["dashboard"]["overflowX"] is False

        cdp.goto(f"{BASE}/results.html")
        time.sleep(5)
        export_check = json.loads(cdp.eval("""JSON.stringify((() => {
          const menu = document.querySelector('.export-menu');
          const summary = menu?.querySelector('summary');
          summary?.click();
          const pop = menu?.querySelector('.export-pop');
          return {
            opened: !!menu?.open,
            visible: !!pop && getComputedStyle(pop).display !== 'none',
            links: pop?.querySelectorAll('a').length || 0
          };
        })())"""))
        report["resultsExport"] = export_check
        assert export_check["opened"] and export_check["visible"], export_check
        assert export_check["links"] == 4, export_check

        cdp.cmd("Emulation.setDeviceMetricsOverride", {
            "width": 1440, "height": 900,
            "deviceScaleFactor": 1, "mobile": False,
        })
        report["desktop1440"] = {}
        for name, url in pages.items():
            report["desktop1440"][name] = inspect(cdp, url, """() => ({
              overflowX: document.documentElement.scrollWidth > innerWidth + 1,
              titleSize: parseFloat(getComputedStyle(document.querySelector('h1')).fontSize)
            })""")
            assert report["desktop1440"][name]["overflowX"] is False, (
                name, report["desktop1440"][name])
            assert report["desktop1440"][name]["titleSize"] >= 26, (
                name, report["desktop1440"][name])
        cdp.cmd("Emulation.setDeviceMetricsOverride", {
            "width": 1680, "height": 950,
            "deviceScaleFactor": 1, "mobile": False,
        })

        cdp.goto(f"{BASE}/analysis.html?rid=993061")
        loaded = wait_val(
            cdp,
            "!!(window.AnalysisApp && AnalysisApp.reviewState().mapLoaded)",
            lambda value: value is True,
            timeout=60,
            interval=0.5,
        )
        assert loaded, "专题页未完成加载"
        report["analysis"] = json.loads(cdp.eval("""JSON.stringify((() => {
          const band = document.querySelector('.atlas-band');
          const title = document.querySelector('.atlas-band .figure-head h3');
          const note = document.querySelector('.atlas-band .chart-note');
          return {
            bandBg: getComputedStyle(band).backgroundColor,
            titleColor: getComputedStyle(title).color,
            noteColor: getComputedStyle(note).color,
            overflowX: document.documentElement.scrollWidth > innerWidth + 1
          };
        })())"""))
        assert report["analysis"]["bandBg"] != "rgba(0, 0, 0, 0)", report["analysis"]
        assert report["analysis"]["titleColor"] != "rgb(237, 245, 252)", report["analysis"]
        assert report["analysis"]["noteColor"] != "rgb(145, 165, 188)", report["analysis"]
        assert report["analysis"]["overflowX"] is False

        cdp.cmd("Emulation.setEmulatedMedia", {
            "features": [{"name": "prefers-reduced-motion", "value": "reduce"}],
        })
        cdp.goto(f"{BASE}/tasks.html")
        time.sleep(2)
        report["reducedMotion"] = json.loads(cdp.eval("""JSON.stringify((() => ({
          matches: matchMedia('(prefers-reduced-motion: reduce)').matches,
          duration: parseFloat(getComputedStyle(
            document.querySelector('.btn-xs')).transitionDuration)
        }))())"""))
        assert report["reducedMotion"]["matches"] is True
        assert report["reducedMotion"]["duration"] <= 0.001, report["reducedMotion"]
        cdp.cmd("Emulation.setEmulatedMedia", {
            "features": [{"name": "prefers-reduced-motion", "value": "no-preference"}],
        })

        print(json.dumps(report, ensure_ascii=False, indent=2))
    finally:
        cdp.close()


if __name__ == "__main__":
    main()
