"""T-A3: real pipeline through the API (network + GPU, ~5 min)."""

import time

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

pytestmark = pytest.mark.gpu

VIDEO_ID = "OPZCQk8jF-I"
URL = f"https://www.youtube.com/watch?v={VIDEO_ID}"
TIMEOUT_SECONDS = 15 * 60


def test_api_real_video(tmp_path):
    data_dir = tmp_path / "data"
    with TestClient(create_app(data_dir)) as client:
        t0 = time.time()
        r = client.post("/api/videos", json={"url": URL})
        assert r.status_code == 200
        transitions: list[tuple[float, str, float]] = []
        last = None
        video = r.json()
        while True:
            key = (video["status"], video["progress"])
            if key != last:
                last = key
                transitions.append((time.time() - t0, *key))
                label = f"{key[0]:<13} {key[1]:.1f}%"
                print(f"[{time.time() - t0:7.1f}s] {label}  title={video['title']!r}")
            assert video["status"] != "failed", video["error"]
            if video["status"] == "ready":
                break
            assert time.time() - t0 < TIMEOUT_SECONDS, f"timeout; last={video}"
            time.sleep(1)
            video = client.get("/api/videos").json()["videos"][0]
        elapsed = time.time() - t0

        detail = client.get(f"/api/videos/{VIDEO_ID}").json()
        n = len(detail["sentences"])
        print(f"elapsed {elapsed:.1f}s, {len(transitions)} status/progress transitions")
        print(f"title={detail['title']!r} duration={detail['duration']} sentences={n}")
        stages = []
        for _, st, _ in transitions:
            if not stages or stages[-1] != st:
                stages.append(st)
        print("stage order:", " -> ".join(stages))
        assert detail["title"]
        assert 340 <= n <= 416  # ±10% of 378, see test_pipeline_gpu.py
        assert detail["size_bytes"] > 0
