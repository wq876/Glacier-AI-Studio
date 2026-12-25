# -*- coding: utf-8 -*-
"""公开展示页真实成果图集、桌面与手机扫码布局验收。"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_test import CDP

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parents[1]
URL = (ROOT / "docs" / "index.html").as_uri()
OUT = Path(r"E:\Codex\projects\Glacier_AI_Studio_design_review\phase5_showcase")


def inspect(cdp, width, height, name):
    cdp.cmd("Emulation.setDeviceMetricsOverride", {
        "width": width, "height": height,
        "deviceScaleFactor": 1, "mobile": width < 600,
    })
    cdp.goto(URL)
    time.sleep(2)
    cdp.eval("""(async () => {
      for (const card of document.querySelectorAll('.result-card')) {
        card.scrollIntoView({ block: 'center' });
        await new Promise((resolve) => setTimeout(resolve, 550));
      }
      document.querySelector('.result-gallery')?.scrollIntoView({ block: 'start' });
      await new Promise((resolve) => setTimeout(resolve, 300));
    })()""")
    report = json.loads(cdp.eval("""JSON.stringify((() => {
      const gallery = document.querySelector('.result-gallery');
      const cards = [...document.querySelectorAll('.result-card')];
      return {
        gallery: !!gallery,
        cards: cards.length,
        columns: gallery ? getComputedStyle(gallery).gridTemplateColumns : '',
        imagesLoaded: cards.every((card) => card.querySelector('img')?.naturalWidth > 0),
        tags: cards.map((card) => card.querySelectorAll('.result-tags span').length),
        text: cards.map((card) => card.innerText),
        overflowX: document.documentElement.scrollWidth > innerWidth + 1,
        videoPreload: document.getElementById('projectVideo')?.getAttribute('preload'),
      };
    })())"""))
    assert report["gallery"] and report["cards"] == 3, report
    assert report["imagesLoaded"], report
    assert all(count >= 3 for count in report["tags"]), report["tags"]
    assert all("mIoU" in text for text in report["text"]), report["text"]
    assert report["overflowX"] is False, report
    assert report["videoPreload"] == "none", report
    if width >= 1000:
        assert len(report["columns"].split()) == 3, report["columns"]
    else:
        assert len(report["columns"].split()) == 1, report["columns"]
    cdp.shot(OUT / f"showcase_{name}.png")
    return report


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    cdp = CDP()
    report = {}
    try:
        cdp.launch("about:blank")
        report["desktop"] = inspect(cdp, 1440, 900, "1440")
        report["mobile"] = inspect(cdp, 390, 844, "390")
        print(json.dumps({
            "desktop": {k: v for k, v in report["desktop"].items() if k != "text"},
            "mobile": {k: v for k, v in report["mobile"].items() if k != "text"},
        }, ensure_ascii=False, indent=2))
    finally:
        cdp.close()


if __name__ == "__main__":
    main()
