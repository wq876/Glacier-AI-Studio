# -*- coding: utf-8 -*-
"""智能解译工作台步骤化侧栏的桌面端验收。"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_test import BASE, CDP

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"E:\Codex\projects\Glacier_AI_Studio_design_review\phase1_workbench")


def inspect_desktop(cdp, width, height):
    OUT.mkdir(parents=True, exist_ok=True)
    cdp.cmd("Emulation.setDeviceMetricsOverride", {
        "width": width, "height": height,
        "deviceScaleFactor": 1, "mobile": False,
    })
    cdp.goto(f"{BASE}/workbench.html")
    time.sleep(4)
    state = json.loads(cdp.eval("""JSON.stringify((() => {
      const map = document.getElementById('map');
      const side = document.querySelector('aside.side');
      const nav = document.querySelector('.side-step-nav');
      const panels = [...document.querySelectorAll('[data-step-panel]')];
      return {
        mapWidth: map?.getBoundingClientRect().width || 0,
        sideWidth: side?.getBoundingClientRect().width || 0,
        steps: nav?.querySelectorAll('button[data-step]').length || 0,
        visiblePanels: panels.filter((el) => !el.hidden).length,
        activePanels: panels.filter((el) => !el.hidden).length,
        dockVisible: !!document.querySelector('.side-dock')?.offsetParent,
        overflowX: document.documentElement.scrollWidth > innerWidth + 1,
      };
    })())"""))
    assert state["steps"] == 4, state
    assert state["visiblePanels"] == 1, state
    assert state["dockVisible"], state
    assert state["mapWidth"] / width >= 0.69, state
    assert state["overflowX"] is False, state
    cdp.shot(OUT / f"workbench_scope_{width}.png")

    # 四步必须都能切换，且原有控件在对应步骤内可见。
    checks = {
        "scope": ["imagerySelect", "btnDraw", "btnPoly", "btnRun"],
        "imagery": ["geeYear", "geeMonths", "btnGeeSearch", "btnGeeRun"],
        "run": ["taskCard", "statsCard"],
        "layers": ["layImg", "btnGlobalBase", "layCls", "opacity"],
    }
    for step, ids in checks.items():
        clicked = cdp.eval(f"""(() => {{
          const btn = document.querySelector('.side-step-nav button[data-step="{step}"]');
          if (!btn) return false;
          btn.click();
          return true;
        }})()""")
        assert clicked, step
        time.sleep(0.2)
        visible = json.loads(cdp.eval("""JSON.stringify((() => {
          const panel = [...document.querySelectorAll('[data-step-panel]')]
            .find((el) => !el.hidden);
          return {
            step: panel?.dataset.stepPanel || '',
            sideWidth: document.querySelector('aside.side')?.getBoundingClientRect().width || 0,
          };
        })())"""))
        assert visible["step"] == step, (step, visible)
        assert visible["sideWidth"] >= 360, visible
        if width == 1680:
            cdp.shot(OUT / f"workbench_{step}_1680.png")
        for control_id in ids:
            # 运行结果卡默认隐藏，但必须仍在运行步骤面板里。
            exists = cdp.eval(f"""(() => {{
              const el = document.getElementById('{control_id}');
              return !!el && !!el.closest('[data-step-panel="{step}"]');
            }})()""")
            assert exists, (step, control_id)

    return state


def main():
    cdp = CDP()
    report = {}
    try:
        cdp.launch("about:blank")
        report["desktop1680"] = inspect_desktop(cdp, 1680, 950)
        report["desktop1440"] = inspect_desktop(cdp, 1440, 900)
        print(json.dumps(report, ensure_ascii=False, indent=2))
    finally:
        cdp.close()


if __name__ == "__main__":
    main()
