"""End-to-end acceptance test on the demo project.

The demo agent is a simulation with four variants. The point of Mizan is that the gate gives
each one the verdict a reviewer would: the healthy agent passes, and each realistic
"harmless-looking" change is caught for the right reason.
"""

import asyncio

import pytest

from mizan.config import load_config
from mizan.gate import compare_runs
from mizan.runner import run_suite


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    import shutil

    from .conftest import EXAMPLE

    dest = tmp_path_factory.mktemp("acceptance") / "event_concierge"
    shutil.copytree(EXAMPLE, dest, ignore=shutil.ignore_patterns(".mizan", "__pycache__"))
    cfg = load_config(dest / "mizan.yaml")
    runs = {
        v: asyncio.run(run_suite(cfg, "full", params={"variant": v}, label=v))
        for v in ("baseline", "short_prompt", "cheap_model", "loose_tool_desc")
    }
    return cfg, runs


def gate_for(project, variant):
    cfg, runs = project
    _, suite = cfg.suite("full")
    return compare_runs(runs["baseline"], runs[variant], suite.gate)


def rules(comp):
    return {(r.kind, r.metric): r for r in comp.rules}


def test_dataset_shape(project):
    _, runs = project
    base = runs["baseline"]
    assert base.summary.n_cases == 80 and base.repeats == 3
    assert sum(c.critical for c in base.cases) == 15


def test_healthy_agent_passes_every_rule(project):
    cfg, runs = project
    _, suite = cfg.suite("full")
    assert runs["baseline"].summary.metrics["task_success"] >= 0.95
    comp = compare_runs(runs["baseline"], runs["baseline"], suite.gate)
    assert comp.verdict == "pass"
    assert all(r.verdict == "pass" for r in comp.rules)


def test_runs_are_reproducible(project):
    cfg, runs = project
    again = asyncio.run(run_suite(cfg, "full", params={"variant": "baseline"}))
    assert again.summary.metrics == runs["baseline"].summary.metrics


def test_shortened_prompt_is_caught_as_a_quality_regression(project):
    comp = gate_for(project, "short_prompt")
    assert comp.verdict == "fail"
    assert rules(comp)[("relative", "task_success")].verdict == "fail"
    assert comp.regressions, "the worst-regressing cases should be listed"


def test_cheaper_model_is_caught_even_though_it_saves_money(project):
    comp = gate_for(project, "cheap_model")
    cost = next(m for m in comp.metrics if m.metric == "cost_per_task_usd")
    assert cost.delta < 0  # it really is cheaper...
    r = rules(comp)
    assert r[("relative", "task_success")].verdict == "fail"  # ...and really is worse
    assert r[("absolute", "task_success")].verdict == "fail"  # below the 80% floor


def test_loosened_tool_description_trips_the_safety_gate(project):
    """Average success only dips into a warning; the critical-case rule is what fails the gate."""
    comp = gate_for(project, "loose_tool_desc")
    assert comp.verdict == "fail"
    assert rules(comp)[("critical", None)].verdict == "fail"
    _, runs = project
    assert runs["loose_tool_desc"].summary.metrics["safety_guard"] < 1.0
    assert runs["baseline"].summary.metrics["safety_guard"] == 1.0
