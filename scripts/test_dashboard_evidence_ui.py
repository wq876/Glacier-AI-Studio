# -*- coding: utf-8 -*-
"""分析总览证据地图联动与桌面端布局验收。"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_test import BASE, CDP

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"E:\Codex\projects\Glacier_AI_Studio_design_review\phase2_dashboard")


def wait_until(cdp, expression, predicate, timeout=25):
    end = time.time() + timeout
    value = None
    while time.time() < end:
        value = cdp.eval(expression)
        if predicate(value):
            return value
        time.sleep(0.35)
    return value


def inspect_layout(cdp, width, height):
    cdp.cmd("Emulation.setDeviceMetricsOverride", {
        "width": width, "height": height,
        "deviceScaleFactor": 1, "mobile": False,
    })
    cdp.goto(f"{BASE}/dashboard.html")
    wait_until(
        cdp,
        "document.querySelectorAll('#elevMini canvas, #slopeMini canvas').length",
        lambda value: value == 2,
    )
    wait_until(cdp, "!!(window.map && map.getLayer('cls'))", lambda value: value is True)
    time.sleep(1.5)
    state = json.loads(cdp.eval("""JSON.stringify((() => {
      const main = document.querySelector('.main');
      const mapCard = document.querySelector('.mapcard');
      const side = document.querySelector('.side');
      const cards = [...document.querySelectorAll('.evidence-card')];
      return {
        mainWidth: main?.getBoundingClientRect().width || 0,
        mapWidth: mapCard?.getBoundingClientRect().width || 0,
        mapHeight: mapCard?.getBoundingClientRect().height || 0,
        sideWidth: side?.getBoundingClientRect().width || 0,
        evidenceCards: cards.length,
        evidenceColumns: getComputedStyle(side).gridTemplateColumns,
        evidenceBg: cards[0] ? getComputedStyle(cards[0]).backgroundColor : '',
        evidenceRadius: cards[0] ? parseFloat(getComputedStyle(cards[0]).borderRadius) : 99,
        overflowX: document.documentElement.scrollWidth > innerWidth + 1,
      };
    })())"""))
    assert state["evidenceCards"] == 4, state
    assert state["mapWidth"] / state["mainWidth"] >= 0.37, state
    assert state["mapWidth"] >= (610 if width > 1500 else 540), state
    assert state["mapHeight"] >= 560, state
    assert state["sideWidth"] >= 760, state
    assert state["evidenceRadius"] <= 8, state
    assert state["evidenceBg"] != "rgb(23, 34, 47)", state
    assert state["overflowX"] is False, state
    cdp.shot(OUT / f"dashboard_{width}.png")
    return state


def click_first_bar(cdp, chart_id):
    point = json.loads(cdp.eval(f"""JSON.stringify((() => {{
      const chart = echarts.getInstanceByDom(document.getElementById('{chart_id}'));
      const values = chart.getOption().series?.[0]?.data || [];
      const index = values.findIndex((v) => Number(v) > 0);
      if (index < 0) return null;
      const px = chart.convertToPixel({{ seriesIndex: 0 }}, [index, Number(values[index]) * 0.42]);
      const rect = document.getElementById('{chart_id}').getBoundingClientRect();
      return {{ index, x: rect.left + px[0], y: rect.top + px[1] }};
    }})())"""))
    assert point, (chart_id, point)
    cdp.mouse("mousePressed", point["x"], point["y"])
    cdp.mouse("mouseReleased", point["x"], point["y"])
    return point


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    cdp = CDP()
    report = {}
    try:
        cdp.launch("about:blank")
        report["desktop1680"] = inspect_layout(cdp, 1680, 950)
        report["desktop1440"] = inspect_layout(cdp, 1440, 900)

        cdp.cmd("Emulation.setDeviceMetricsOverride", {
            "width": 1680, "height": 950,
            "deviceScaleFactor": 1, "mobile": False,
        })
        cdp.goto(f"{BASE}/dashboard.html")
        wait_until(
            cdp,
            "document.querySelectorAll('#elevMini canvas, #slopeMini canvas').length",
            lambda value: value == 2,
        )
        wait_until(cdp, "!!(window.map && map.getLayer('cls'))", lambda value: value is True)
        time.sleep(2)

        report["elevationClick"] = click_first_bar(cdp, "elevMini")
        time.sleep(1.8)
        focus = json.loads(cdp.eval("""JSON.stringify((() => ({
          visible: !!document.getElementById('focusCard')?.offsetParent,
          text: document.getElementById('focusCard')?.innerText || '',
          overlay: !!document.getElementById('map') && !!DashboardApp.reviewState().terrainFocus,
        }))())"""))
        report["focus"] = focus
        assert focus["visible"], focus
        assert "高程" in focus["text"] and "km²" in focus["text"], focus
        assert focus["overlay"], focus
        cdp.shot(OUT / "dashboard_elevation_focus.png")
        cdp.eval("DashboardApp.clearFocus()")
        time.sleep(0.5)
        assert cdp.eval("!!DashboardApp.reviewState().terrainFocus") is False

        cdp.eval("document.querySelector('.chg-row')?.click()")
        time.sleep(1.2)
        patch_focus = json.loads(cdp.eval("""JSON.stringify((() => ({
          visible: !!document.getElementById('focusCard')?.offsetParent,
          text: document.getElementById('focusCard')?.innerText || '',
          patch: DashboardApp.reviewState().patchFocus,
        }))())"""))
        report["patchFocus"] = patch_focus
        assert patch_focus["visible"], patch_focus
        assert "变化斑块" in patch_focus["text"], patch_focus
        assert patch_focus["patch"], patch_focus

        print(json.dumps(report, ensure_ascii=False, indent=2))
    finally:
        cdp.close()


if __name__ == "__main__":
    main()
