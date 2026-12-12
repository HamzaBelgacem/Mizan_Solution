import time

import pytest
from fastapi.testclient import TestClient

from mizan.server import create_app


@pytest.fixture
def client(example_config):
    with TestClient(create_app(example_config)) as c:
        yield c


def wait_for(client, job_id, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("done", "error"):
            return job
        time.sleep(0.1)
    raise AssertionError("job did not finish")


def start(client, **body):
    r = client.post("/api/jobs", json={"repeats": 1, **body})
    assert r.status_code == 202, r.text
    return wait_for(client, r.json()["id"])


def test_health_and_config(client):
    assert client.get("/api/health").json()["status"] == "ok"
    cfg = client.get("/api/config").json()
    assert [s["name"] for s in cfg["suites"]] == ["full", "smoke"]
    assert len(cfg["presets"]) == 4
    assert cfg["suites"][0]["gate"]["relative"]["task_success"]["max_drop"] == 0.03


def test_empty_store(client):
    assert client.get("/api/runs").json() == []
    assert client.get("/api/runs/missing").status_code == 404
    assert client.get("/api/jobs/missing").status_code == 404
    r = client.get("/api/compare", params={"head": "latest", "suite": "full"})
    assert r.status_code == 404


def test_job_lifecycle_and_compare(client):
    base = start(client, suite="smoke", preset="Baseline (main)", save_baseline=True)
    assert base["status"] == "done" and base["done"] == base["total"] > 0
    assert base["label"] == "Baseline (main)"

    runs = client.get("/api/runs", params={"suite": "smoke"}).json()
    assert len(runs) == 1 and runs[0]["is_baseline"] is True
    detail = client.get(f"/api/runs/{base['run_id']}").json()
    assert detail["cases"][0]["attempts"][0]["scores"]

    head = start(client, suite="smoke", preset="Cheaper model")
    cmp = client.get("/api/compare", params={"head": head["run_id"], "suite": "smoke"})
    assert cmp.status_code == 200
    body = cmp.json()
    assert body["base"]["id"] == base["run_id"] and body["head"]["label"] == "Cheaper model"
    assert body["comparison"]["verdict"] in ("pass", "warn", "fail")

    none = client.get("/api/compare", params={"head": head["run_id"], "base": "none"})
    assert none.status_code == 200 and none.json()["base"] is None


def test_baseline_and_delete_endpoints(client):
    a = start(client, suite="smoke")
    b = start(client, suite="smoke")
    assert client.post(f"/api/runs/{a['run_id']}/baseline").json()["is_baseline"] is True
    client.post(f"/api/runs/{b['run_id']}/baseline")
    flags = {r["id"]: r["is_baseline"] for r in client.get("/api/runs").json()}
    assert flags == {a["run_id"]: False, b["run_id"]: True}
    assert client.delete(f"/api/runs/{a['run_id']}").json() == {"deleted": a["run_id"]}
    assert client.delete(f"/api/runs/{a['run_id']}").status_code == 404
    assert client.post("/api/runs/nope/baseline").status_code == 404


def test_job_validation_and_errors(client):
    assert client.post("/api/jobs", json={"suite": "nope"}).status_code == 422
    assert client.post("/api/jobs", json={"repeats": 0}).status_code == 422
    assert client.post("/api/jobs", json={"repeats": 99}).status_code == 422
    bad_preset = start(client, suite="smoke", preset="Not a preset")
    assert bad_preset["status"] == "error" and "Unknown preset" in bad_preset["error"]
    bad_param = start(client, suite="smoke", params={"colour": "red"})
    assert bad_param["status"] == "error" and "does not accept" in bad_param["error"]


def test_dashboard_is_served_with_spa_fallback(client):
    index = client.get("/")
    assert index.status_code == 200 and "<div id=\"root\">" in index.text
    assert client.get("/some/client/route").text == index.text
    assert client.get("/api/unknown").status_code == 404
    # Path traversal must not escape the web directory.
    assert client.get("/..%2f..%2fpyproject.toml").text == index.text
