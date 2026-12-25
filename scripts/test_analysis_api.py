# -*- coding: utf-8 -*-
"""分析图版 API 契约测试：摘要、地形筛选 PNG、条件地形与多期序列。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    from fastapi.testclient import TestClient
    from app.main import app

    client = TestClient(app)
    results = client.get("/api/results?limit=50").json()
    singles = [
        r for r in results
        if r.get("task_type") != "change" and not r.get("change_tif")
    ]
    assert singles, "需要至少一个单期成果用于 API 测试"
    rid = singles[0]["id"]
    task_result = client.get(f"/api/tasks/{singles[0]['task_id']}/result")
    assert task_result.status_code == 200, task_result.text
    task_body = task_result.json()
    assert len(task_body.get("bounds") or []) == 4
    assert len(task_body.get("output_shape") or []) == 2
    if task_body.get("requested_bounds"):
        assert len(task_body["requested_bounds"]) == 4
        assert max(
            abs(float(a) - float(b))
            for a, b in zip(task_body["requested_bounds"], task_body["bounds"])
        ) < 2e-4
    assert client.get(f"/api/results/{rid}/objects").status_code == 404

    summary = client.get(f"/api/results/{rid}/analysis-summary")
    assert summary.status_code == 200, summary.text
    body = summary.json()
    assert body["result_id"] == rid
    assert body["headline"]
    assert isinstance(body["facts"], list)

    overlay = client.get(
        f"/api/results/{rid}/terrain-overlay.png"
        "?kind=elevation&lower=3000&upper=6000")
    assert overlay.status_code == 200, overlay.text
    assert overlay.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert len(overlay.headers.get("x-image-bounds", "").split(",")) == 4

    terrain = client.get(f"/api/results/{rid}/terrain-context")
    assert terrain.status_code == 200, terrain.text
    terrain_body = terrain.json()
    assert "aspect_enabled" in terrain_body
    assert "relief_m" in terrain_body

    series = client.get(f"/api/analysis/series?result_id={rid}&max_points=5")
    assert series.status_code == 200, series.text
    series_body = series.json()
    assert series_body["seed_result_id"] == rid
    assert isinstance(series_body["series"], list)
    print("PASS analysis api")


if __name__ == "__main__":
    main()
