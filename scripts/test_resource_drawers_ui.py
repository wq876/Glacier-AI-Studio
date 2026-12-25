# -*- coding: utf-8 -*-
"""任务中心与成果中心的统一工具条、属性抽屉和导出菜单验收。"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_test import BASE, CDP, wait_val

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

OUT = Path(r"E:\Codex\projects\Glacier_AI_Studio_design_review\phase4_resources")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    cdp = CDP()
    report = {}
    try:
        cdp.launch("about:blank")
        cdp.cmd("Emulation.setDeviceMetricsOverride", {
            "width": 1680, "height": 950, "deviceScaleFactor": 1, "mobile": False,
        })

        cdp.goto(f"{BASE}/results.html")
        wait_val(cdp, "document.querySelectorAll('#rows tr').length",
                 lambda value: isinstance(value, (int, float)) and value > 0)
        time.sleep(1)
        results = json.loads(cdp.eval("""JSON.stringify((() => {
          const first = document.querySelector('#rows tr');
          const menu = first.querySelector('.export-menu');
          menu.querySelector('summary').click();
          return {
            toolbar: !!document.querySelector('.page-toolbar'),
            rowActions: first.querySelectorAll('.row-actions > a, .row-actions > button, .row-actions > details').length,
            exportLinks: menu.querySelectorAll('.export-pop a').length,
            detailButton: !!first.querySelector('[data-result-detail]'),
            overflowX: document.documentElement.scrollWidth > innerWidth + 1,
          };
        })())"""))
        report["results"] = results
        assert results["toolbar"] and results["detailButton"], results
        assert results["rowActions"] == 3 and results["exportLinks"] == 4, results
        assert results["overflowX"] is False
        cdp.eval("document.querySelector('[data-result-detail]').click()")
        wait_val(cdp, "document.getElementById('resourceDrawer').getAttribute('aria-hidden')",
                 lambda value: value == "false")
        time.sleep(1.2)
        drawer = json.loads(cdp.eval("""JSON.stringify((() => ({
          visible: (() => {
            const el = document.getElementById('resourceDrawer');
            return !!el && !el.hidden && getComputedStyle(el).display !== 'none'
              && el.getBoundingClientRect().width > 0;
          })(),
          title: document.getElementById('drawerTitle')?.textContent || '',
          body: document.getElementById('drawerBody')?.innerText || '',
          report: document.querySelector('#drawerFoot a[href$="report.pdf"]') ? true : false,
        }))())"""))
        report["resultDrawer"] = drawer
        assert drawer["visible"] and "成果" in drawer["title"], drawer
        assert all(token in drawer["body"] for token in ["模型", "mIoU", "质量"]), drawer
        assert drawer["report"], drawer
        cdp.shot(OUT / "results_drawer.png")
        cdp.cmd("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Escape", "code": "Escape"})
        cdp.cmd("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Escape", "code": "Escape"})
        time.sleep(0.4)
        assert cdp.eval(
            "document.getElementById('resourceDrawer').getAttribute('aria-hidden')"
        ) == "true"

        cdp.goto(f"{BASE}/tasks.html")
        wait_val(cdp, "document.querySelectorAll('#rows tr').length",
                 lambda value: isinstance(value, (int, float)) and value > 0)
        time.sleep(1)
        tasks = json.loads(cdp.eval("""JSON.stringify((() => {
          const first = document.querySelector('#rows tr');
          return {
            toolbar: !!document.querySelector('.page-toolbar'),
            detailButton: !!first.querySelector('[data-task-detail]'),
            rowButtons: first.querySelectorAll('td:last-child button').length,
            newTask: !!document.querySelector('.page-toolbar a[href="/workbench.html"]'),
            overflowX: document.documentElement.scrollWidth > innerWidth + 1,
          };
        })())"""))
        report["tasks"] = tasks
        assert tasks["toolbar"] and tasks["detailButton"] and tasks["newTask"], tasks
        assert tasks["rowButtons"] == 2, tasks
        assert tasks["overflowX"] is False
        cdp.eval("document.querySelector('[data-task-detail]').click()")
        time.sleep(0.5)
        task_drawer = json.loads(cdp.eval("""JSON.stringify((() => ({
          visible: (() => {
            const el = document.getElementById('resourceDrawer');
            return !!el && !el.hidden && getComputedStyle(el).display !== 'none'
              && el.getBoundingClientRect().width > 0;
          })(),
          title: document.getElementById('drawerTitle')?.textContent || '',
          body: document.getElementById('drawerBody')?.innerText || '',
          hasRerun: !!document.querySelector('[data-drawer-rerun]'),
        }))())"""))
        report["taskDrawer"] = task_drawer
        assert task_drawer["visible"] and "任务" in task_drawer["title"], task_drawer
        assert all(token in task_drawer["body"] for token in ["状态", "类型", "创建"]), task_drawer
        assert task_drawer["hasRerun"], task_drawer
        cdp.shot(OUT / "tasks_drawer.png")

        cdp.cmd("Emulation.setDeviceMetricsOverride", {
            "width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False,
        })
        time.sleep(0.5)
        assert cdp.eval(
            "document.documentElement.scrollWidth > innerWidth + 1"
        ) is False
        print(json.dumps(report, ensure_ascii=False, indent=2))
    finally:
        cdp.close()


if __name__ == "__main__":
    main()
