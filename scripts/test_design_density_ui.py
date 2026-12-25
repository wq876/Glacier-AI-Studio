# -*- coding: utf-8 -*-
"""三处首屏密度改进：工作台范围优先、专题首屏压缩、总览三 KPI。"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_test import BASE, CDP

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"E:\Codex\projects\Glacier_AI_Studio_design_review\phase6_density")


def viewport(cdp, width, height):
    cdp.cmd("Emulation.setDeviceMetricsOverride", {
        "width": width, "height": height,
        "deviceScaleFactor": 1, "mobile": False,
    })


def workbench(cdp, width, height):
    viewport(cdp, width, height)
    cdp.goto(f"{BASE}/workbench.html")
    time.sleep(3)
    for _ in range(24):
        if cdp.eval(
            "getComputedStyle(document.getElementById('mapLoading')).display === 'none'"
        ):
            break
        time.sleep(0.5)
    state = json.loads(cdp.eval("""JSON.stringify((() => {
      const cards = [...document.querySelectorAll('[data-step-panel="scope"] > .card')];
      const scroller = document.querySelector('.side-scroll').getBoundingClientRect();
      const draw = document.getElementById('btnDraw').getBoundingClientRect();
      const poly = document.getElementById('btnPoly').getBoundingClientRect();
      return {
        firstTitle: cards[0]?.querySelector('h3')?.innerText || '',
        rangeBottom: poly.bottom,
        scrollerBottom: scroller.bottom,
        drawVisible: draw.top >= 0 && draw.bottom <= innerHeight,
        polyVisible: poly.top >= 0 && poly.bottom <= innerHeight,
        overflowX: document.documentElement.scrollWidth > innerWidth + 1,
      };
    })())"""))
    assert "勾画范围" in state["firstTitle"], state
    assert state["drawVisible"] and state["polyVisible"], state
    assert state["overflowX"] is False, state
    cdp.shot(OUT / f"workbench_{width}.png")
    return state


def analysis(cdp, width, height):
    viewport(cdp, width, height)
    cdp.goto(f"{BASE}/analysis.html?rid=993062")
    for _ in range(60):
        if cdp.eval(
            "!!(window.AnalysisApp && AnalysisApp.reviewState().mapLoaded)"
        ):
            break
        time.sleep(0.5)
    time.sleep(1.5)
    state = json.loads(cdp.eval("""JSON.stringify((() => {
      const hero = document.querySelector('.analysis-hero').getBoundingClientRect();
      const lead = document.querySelector('.chapter-context').getBoundingClientRect();
      return {
        heroTop: hero.top,
        leadHeight: lead.height,
        overflowX: document.documentElement.scrollWidth > innerWidth + 1,
      };
    })())"""))
    assert state["heroTop"] <= 270, state
    assert state["leadHeight"] <= 44, state
    assert state["overflowX"] is False, state
    cdp.shot(OUT / f"analysis_{width}.png")
    return state


def dashboard(cdp, width, height):
    viewport(cdp, width, height)
    cdp.goto(f"{BASE}/dashboard.html")
    for _ in range(30):
        if cdp.eval("document.querySelectorAll('.kpi').length >= 3"):
            break
        time.sleep(0.4)
    time.sleep(2.5)
    state = json.loads(cdp.eval("""JSON.stringify((() => {
      const main = document.querySelector('.main').getBoundingClientRect();
      return {
        kpis: document.querySelectorAll('.kpis .kpi').length,
        countInToolbar: !!document.querySelector('.result-toolbar #kResults'),
        mainTop: main.top,
        overflowX: document.documentElement.scrollWidth > innerWidth + 1,
      };
    })())"""))
    assert state["kpis"] == 3, state
    assert state["countInToolbar"], state
    assert state["mainTop"] <= 445, state
    assert state["overflowX"] is False, state
    cdp.shot(OUT / f"dashboard_{width}.png")
    return state


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    cdp = CDP()
    report = {}
    try:
        cdp.launch("about:blank")
        report["workbench1680"] = workbench(cdp, 1680, 950)
        report["workbench1440"] = workbench(cdp, 1440, 900)
        report["analysis1680"] = analysis(cdp, 1680, 950)
        report["analysis1440"] = analysis(cdp, 1440, 900)
        report["dashboard1680"] = dashboard(cdp, 1680, 950)
        report["dashboard1440"] = dashboard(cdp, 1440, 900)
        print(json.dumps(report, ensure_ascii=False, indent=2))
    finally:
        cdp.close()


if __name__ == "__main__":
    main()
