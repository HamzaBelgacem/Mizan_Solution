"""Shared fixtures and builders for the Mizan test suite."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from mizan.models import (
    AgentOutput,
    AttemptResult,
    CaseResult,
    RunResult,
    RunSummary,
)

REPO = Path(__file__).resolve().parents[1]
EXAMPLE = REPO / "examples" / "event_concierge"


def make_case(
    case_id: str,
    task_success: float = 1.0,
    *,
    critical: bool = False,
    tags: list[str] | None = None,
    repeats: int = 3,
    **metrics: float,
) -> CaseResult:
    """A case result with the given per-case metrics and matching attempts."""
    n_pass = round(task_success * repeats)
    attempts = [
        AttemptResult(repeat=i, output=AgentOutput(answer="x"), passed=i < n_pass)
        for i in range(repeats)
    ]
    base_metrics = {"task_success": task_success, "cost_per_task_usd": 0.01, "latency_s": 1.0}
    return CaseResult(
        case_id=case_id,
        input=f"input {case_id}",
        tags=tags or [],
        critical=critical,
        attempts=attempts,
        metrics={**base_metrics, **metrics},
    )


def make_run(
    run_id: str,
    cases: list[CaseResult],
    *,
    suite: str = "s",
    dataset_hash: str = "abc",
    summary_extra: dict[str, float] | None = None,
    **summary_kwargs: object,
) -> RunResult:
    """A run whose suite metrics are the plain mean of the case metrics."""
    keys = cases[0].metrics.keys() if cases else []
    suite_metrics = {k: sum(c.metrics[k] for c in cases) / len(cases) for k in keys}
    suite_metrics["p95_latency_s"] = 2.0
    suite_metrics.update(summary_extra or {})
    return RunResult(
        id=run_id,
        suite=suite,
        created_at=f"2026-01-01T00:00:00.{abs(hash(run_id)) % 999999:06d}+00:00",
        dataset_hash=dataset_hash,
        repeats=3,
        summary=RunSummary(
            n_cases=len(cases),
            n_attempts=sum(len(c.attempts) for c in cases),
            metrics=suite_metrics,
            **summary_kwargs,  # type: ignore[arg-type]
        ),
        cases=cases,
    )


@pytest.fixture
def example_dir(tmp_path: Path) -> Path:
    """A private copy of the demo project, so tests never write into the repo."""
    dest = tmp_path / "event_concierge"
    shutil.copytree(EXAMPLE, dest, ignore=shutil.ignore_patterns(".mizan", "__pycache__"))
    return dest


@pytest.fixture
def example_config(example_dir: Path) -> Path:
    return example_dir / "mizan.yaml"
