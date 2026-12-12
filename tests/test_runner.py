"""Runner, adapter, dataset and config tests using a tiny fake agent (no example project)."""

import asyncio
import json
import textwrap
from pathlib import Path

import pytest

from mizan.adapters import TargetError
from mizan.config import load_config, parse_params
from mizan.dataset import DatasetError, load_dataset
from mizan.runner import run_suite

AGENT = '''
import asyncio, time
from mizan.models import AgentOutput, ToolCall


def agent(prompt, mode="ok", attempt=0):
    if mode == "boom" and "boom" in prompt:
        raise RuntimeError("model exploded")
    if mode == "slow" and "slow" in prompt:
        time.sleep(0.5)
    if mode == "flaky":
        # fails on the first attempt of every case, passes afterwards
        return AgentOutput(answer="fine" if attempt else "nope", cost_usd=0.01, tokens_in=10, tokens_out=5)
    return AgentOutput(
        answer=f"echo {prompt}",
        tool_calls=[ToolCall(name="search", arguments={"q": prompt})],
        cost_usd=0.02,
        tokens_in=100,
        tokens_out=20,
        latency_s=1.5,
    )


async def async_agent(case, attempt=0):
    await asyncio.sleep(0)
    return {"answer": case.id}


def string_agent(prompt):
    return "just a string"
'''

CASES = [
    {
        "id": "a", "input": "alpha", "tags": ["critical"],
        "expect": {"answer_contains": ["echo alpha"], "tools": ["search"]},
    },
    {"id": "b", "input": "boom please", "expect": {"answer_contains": ["echo"]}},
    {"id": "c", "input": "slow one", "expect": {"answer_contains": ["echo"]}},
    {"id": "d", "input": "delta", "expect": {"answer_contains": ["fine"]}},
]


def write_project(tmp_path: Path, *, entrypoint="agent:agent", suite_extra="", timeout=0.2) -> Path:
    (tmp_path / "agent.py").write_text(textwrap.dedent(AGENT), encoding="utf-8")
    (tmp_path / "data.jsonl").write_text("\n".join(json.dumps(c) for c in CASES), encoding="utf-8")
    cfg = tmp_path / "mizan.yaml"
    cfg.write_text(
        textwrap.dedent(
            f"""
            target:
              entrypoint: {entrypoint}
              timeout_s: {timeout}
            store:
              path: out/db.sqlite
            suites:
              t:
                dataset: data.jsonl
                repeats: 2
                concurrency: 2
                {suite_extra}
                scorers: [tool_selection, contains, safety_guard]
            """
        ),
        encoding="utf-8",
    )
    return cfg


def go(cfg_path: Path, **kw):
    return asyncio.run(run_suite(load_config(cfg_path), "t", **kw))


def test_run_scores_every_attempt_and_aggregates(tmp_path):
    result = go(write_project(tmp_path), params={"mode": "ok"})
    a = next(c for c in result.cases if c.case_id == "a")
    assert len(a.attempts) == 2 and all(x.passed for x in a.attempts)
    assert a.metrics["task_success"] == 1.0
    assert a.critical is True  # tagged "critical", which is the default critical_tag
    assert a.metrics["cost_per_task_usd"] == pytest.approx(0.02)
    assert a.metrics["tokens_per_task"] == 120
    assert a.metrics["latency_s"] == 1.5  # the agent reported its own latency
    m = result.summary.metrics
    assert result.summary.n_cases == 4 and result.summary.n_attempts == 8
    assert set(m) >= {"task_success", "tool_selection", "contains", "safety_guard",
                      "cost_per_task_usd", "p50_latency_s", "p95_latency_s"}


def test_agent_exceptions_and_timeouts_are_results_not_crashes(tmp_path):
    cfg = write_project(tmp_path, timeout=0.2)
    result = go(cfg, params={"mode": "boom"})
    b = next(c for c in result.cases if c.case_id == "b")
    assert all(a.error and "RuntimeError: model exploded" in a.error for a in b.attempts)
    assert b.metrics["task_success"] == 0.0
    assert all(s.passed is False and "agent error" in s.reason for s in b.attempts[0].scores)
    assert result.summary.n_errors == 2

    slow = go(cfg, params={"mode": "slow"})
    c = next(c for c in slow.cases if c.case_id == "c")
    assert all("timeout" in (a.error or "") for a in c.attempts)


def test_repeats_expose_flakiness(tmp_path):
    result = go(write_project(tmp_path), params={"mode": "flaky"})
    d = next(c for c in result.cases if c.case_id == "d")
    assert [a.passed for a in d.attempts] == [False, True]
    assert d.metrics["task_success"] == 0.5


def test_repeats_override(tmp_path):
    result = go(write_project(tmp_path), params={"mode": "ok"}, repeats=1)
    assert result.repeats == 1 and result.summary.n_attempts == 4


def test_spend_cap_aborts_the_run(tmp_path):
    cfg = write_project(tmp_path, suite_extra="max_spend_usd: 0.03")
    result = asyncio.run(run_suite(load_config(cfg), "t", params={"mode": "ok"}, repeats=5))
    assert result.summary.aborted
    assert "spend cap" in (result.summary.abort_reason or "")
    assert result.summary.n_attempts < 20


def test_unknown_parameter_is_rejected_with_the_accepted_list(tmp_path):
    with pytest.raises(TargetError, match="does not accept parameter"):
        go(write_project(tmp_path), params={"colour": "red"})


def test_adapter_accepts_case_objects_dicts_and_strings(tmp_path):
    res = go(write_project(tmp_path, entrypoint="agent:async_agent"))
    assert next(c for c in res.cases if c.case_id == "a").attempts[0].output.answer == "a"
    res = go(write_project(tmp_path, entrypoint="agent:string_agent"))
    assert res.cases[0].attempts[0].output.answer == "just a string"


def test_bad_entrypoints(tmp_path):
    with pytest.raises(TargetError, match="module:function"):
        go(write_project(tmp_path, entrypoint="agent"))
    with pytest.raises(TargetError, match="not found in module"):
        go(write_project(tmp_path, entrypoint="agent:missing"))
    with pytest.raises(TargetError, match="cannot import"):
        go(write_project(tmp_path, entrypoint="nowhere:agent"))


def test_same_inputs_give_identical_results_apart_from_ids(tmp_path):
    cfg = write_project(tmp_path)
    one = go(cfg, params={"mode": "ok"})
    two = go(cfg, params={"mode": "ok"})
    assert one.summary.metrics == two.summary.metrics
    assert one.dataset_hash == two.dataset_hash


# ---- dataset ----------------------------------------------------------------------------


def test_dataset_hash_changes_with_content(tmp_path):
    p = tmp_path / "d.jsonl"
    p.write_text('{"id": "a", "input": "x"}\n', encoding="utf-8")
    _, h1 = load_dataset(p)
    p.write_text('{"id": "a", "input": "y"}\n', encoding="utf-8")
    _, h2 = load_dataset(p)
    assert h1 != h2 and len(h1) == 12


def test_dataset_errors_point_at_the_line(tmp_path):
    p = tmp_path / "d.jsonl"
    p.write_text('{"id": "a", "input": "x"}\n{"id": "a", "input": "dup"}\n', encoding="utf-8")
    with pytest.raises(DatasetError, match=r"d\.jsonl:2: duplicate case id 'a'"):
        load_dataset(p)
    p.write_text('{"id": "a", "input": "x"}\n{"input": "no id"}\n', encoding="utf-8")
    with pytest.raises(DatasetError, match=r"d\.jsonl:2"):
        load_dataset(p)
    p.write_text("# only a comment\n\n", encoding="utf-8")
    with pytest.raises(DatasetError, match="empty"):
        load_dataset(p)
    with pytest.raises(DatasetError, match="not found"):
        load_dataset(tmp_path / "missing.jsonl")


# ---- config -----------------------------------------------------------------------------


def test_parse_params_types_values():
    assert parse_params(["a=1", "b=0.5", "c=true", "d=text", "e=x=y"]) == {
        "a": 1, "b": 0.5, "c": True, "d": "text", "e": "x=y",
    }
    with pytest.raises(ValueError, match="key=value"):
        parse_params(["oops"])


def test_suite_selection_rules(tmp_path):
    cfg = load_config(write_project(tmp_path))
    assert cfg.suite(None)[0] == "t"  # a single suite needs no name
    with pytest.raises(KeyError, match="Unknown suite 'zzz'"):
        cfg.suite("zzz")
    cfg.suites["u"] = cfg.suites["t"]
    with pytest.raises(KeyError, match="choose one"):
        cfg.suite(None)
    cfg.default_suite = "u"
    assert cfg.suite(None)[0] == "u"
