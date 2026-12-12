"""The read-only demo that is deployed to Vercel: recorded runs, no way to change anything."""

import pytest
from fastapi.testclient import TestClient

from mizan.dataset import load_dataset
from mizan.demo import create_demo_app
from mizan.models import RunResult
from mizan.server import READ_ONLY_MESSAGE, create_app

from .conftest import EXAMPLE, REPO


@pytest.fixture
def demo(tmp_path, monkeypatch):
    # The demo keeps its scratch database in the system temp dir; isolate it per test.
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))
    with TestClient(create_demo_app(REPO)) as client:
        yield client


def test_recorded_runs_are_loaded_with_the_baseline_flagged(demo):
    runs = demo.get("/api/runs").json()
    assert sorted(r["label"] for r in runs) == [
        "PR: cheap_model", "PR: loose_tool_desc", "PR: short_prompt", "main",
    ]
    assert [r["label"] for r in runs if r["is_baseline"]] == ["main"]
    assert all(r["suite"] == "full" and r["repeats"] == 3 for r in runs)


@pytest.mark.parametrize("label", ["PR: short_prompt", "PR: cheap_model", "PR: loose_tool_desc"])
def test_each_recorded_regression_fails_the_gate(demo, label):
    run_id = next(r["id"] for r in demo.get("/api/runs").json() if r["label"] == label)
    body = demo.get("/api/compare", params={"head": run_id}).json()
    assert body["comparison"]["verdict"] == "fail"
    assert body["base"]["label"] == "main"


def test_recorded_traces_are_available(demo):
    run_id = demo.get("/api/runs").json()[0]["id"]
    run = demo.get(f"/api/runs/{run_id}").json()
    assert len(run["cases"]) == 80
    assert run["cases"][0]["attempts"][0]["scores"]


def test_nothing_can_be_changed(demo):
    run_id = demo.get("/api/runs").json()[0]["id"]
    for response in (
        demo.post("/api/jobs", json={"preset": "Baseline (main)"}),
        demo.post(f"/api/runs/{run_id}/baseline"),
        demo.delete(f"/api/runs/{run_id}"),
    ):
        assert response.status_code == 403
        assert response.json()["detail"] == READ_ONLY_MESSAGE
    assert len(demo.get("/api/runs").json()) == 4  # untouched


def test_config_reports_read_only_and_hides_the_server_path(demo):
    cfg = demo.get("/api/config").json()
    assert cfg["read_only"] is True
    assert cfg["config_path"] == "mizan.yaml"  # a bare name, not an absolute server path


def test_dashboard_is_served(demo):
    assert '<div id="root">' in demo.get("/").text


def test_seeding_twice_does_not_duplicate_runs(tmp_path):
    for _ in range(2):
        app = create_app(
            EXAMPLE / "mizan.yaml", read_only=True, store_path=tmp_path / "db.sqlite",
            seed_dir=REPO / "demo" / "runs",
        )
    assert len(TestClient(app).get("/api/runs").json()) == 4


def test_a_missing_checkout_gives_a_clear_error(tmp_path):
    with pytest.raises(FileNotFoundError, match="full checkout"):
        create_demo_app(tmp_path)


def test_recorded_runs_still_match_the_current_dataset():
    """If the demo dataset changes, the recorded runs must be re-recorded (see demo/README.md)."""
    _, dataset_hash = load_dataset(EXAMPLE / "dataset.jsonl")
    for path in (REPO / "demo" / "runs").glob("*.json"):
        run = RunResult.model_validate_json(path.read_text(encoding="utf-8"))
        assert run.dataset_hash == dataset_hash, f"{path.name} is stale"


def test_normal_server_is_unchanged_when_not_read_only(example_config):
    with TestClient(create_app(example_config)) as client:
        assert client.get("/api/config").json()["read_only"] is False
