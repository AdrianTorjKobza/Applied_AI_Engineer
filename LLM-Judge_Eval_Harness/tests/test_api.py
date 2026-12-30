import time

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from eval_harness.api.app import create_app  # noqa: E402

from .conftest import fake_ollama  # noqa: E402


def test_run_lifecycle(settings) -> None:
    app = create_app(settings, transport=fake_ollama())
    with TestClient(app) as client:
        assert client.get("/health").json()["sut_model_available"] is True

        started = client.post("/runs", json={"tags": ["refunds"]})
        assert started.status_code == 202
        run_id = started.json()["run_id"]

        for _ in range(100):
            body = client.get(f"/runs/{run_id}").json()
            if body["status"] in ("completed", "failed"):
                break
            time.sleep(0.05)
        assert body["status"] == "completed", body
        assert body["report"]["total"] == 2 and body["gate"]["passed"] is True
        assert client.get("/runs").json()[0]["run_id"] == run_id
        assert client.get("/runs/unknown").status_code == 404
