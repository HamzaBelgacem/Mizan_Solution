"""The runner executes every (case, repeat) pair against the target and scores the traces."""

from __future__ import annotations

import asyncio
import subprocess
import time
import uuid
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from .adapters import build_adapter
from .config import Config, SuiteConfig
from .dataset import load_dataset
from .models import (
    AgentOutput,
    AttemptResult,
    Case,
    CaseResult,
    RunResult,
    RunSummary,
    ScoreResult,
)
from .scorers import Scorer, build_scorers
from .stats import mean, percentile

ProgressFn = Callable[[int, int], None]


def detect_git_sha() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=5
        )
        return out.stdout.strip() or None if out.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def new_run_id() -> str:
    return f"run_{datetime.now(UTC):%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:6]}"


async def _attempt(
    adapter: Any,
    scorers: list[Scorer],
    case: Case,
    repeat: int,
    timeout_s: float,
) -> AttemptResult:
    output: AgentOutput | None = None
    error: str | None = None
    started = time.perf_counter()
    try:
        output = await asyncio.wait_for(adapter(case, repeat), timeout=timeout_s)
    except TimeoutError:
        error = f"timeout after {timeout_s:g}s"
    except Exception as exc:  # noqa: BLE001 - any agent failure is a result, not a crash
        error = f"{type(exc).__name__}: {exc}"
    wall = time.perf_counter() - started

    scores: list[ScoreResult] = []
    for scorer in scorers:
        if output is None:
            scores.append(
                ScoreResult(scorer=scorer.name, score=0.0, passed=False, reason=f"agent error: {error}")
            )
            continue
        try:
            scores.append(await scorer.score(case, output))
        except Exception as exc:  # noqa: BLE001
            scores.append(
                ScoreResult(
                    scorer=scorer.name,
                    score=0.0,
                    passed=False,
                    reason=f"scorer error: {type(exc).__name__}: {exc}",
                )
            )

    latency = wall
    if output is not None and output.latency_s is not None:
        latency = output.latency_s
    return AttemptResult(
        repeat=repeat,
        output=output,
        error=error,
        latency_s=round(latency, 4),
        scores=scores,
        passed=output is not None and all(s.passed for s in scores),
    )


def finalise(
    run: RunResult, suite: SuiteConfig, aborted: bool, abort_reason: str | None
) -> RunResult:
    """Compute case-level and suite-level metrics from the raw attempts."""
    critical_tag = suite.gate.critical_tag
    scorer_names = [s.name for s in suite.scorers]
    all_latencies: list[float] = []
    total_cost = 0.0
    n_attempts = n_errors = 0
    for case in run.cases:
        atts = case.attempts
        case.critical = bool(critical_tag and critical_tag in case.tags)
        metrics: dict[str, float] = {"task_success": mean([1.0 if a.passed else 0.0 for a in atts])}
        for name in scorer_names:
            vals = [s.score for a in atts for s in a.scores if s.scorer == name]
            metrics[name] = mean(vals)
        costs = [a.output.cost_usd if a.output else 0.0 for a in atts]
        toks = [(a.output.tokens_in + a.output.tokens_out) if a.output else 0 for a in atts]
        metrics["cost_per_task_usd"] = mean(costs)
        metrics["latency_s"] = mean([a.latency_s for a in atts])
        metrics["tokens_per_task"] = mean([float(t) for t in toks])
        case.metrics = {k: round(v, 6) for k, v in metrics.items()}
        all_latencies += [a.latency_s for a in atts]
        total_cost += sum(costs)
        n_attempts += len(atts)
        n_errors += sum(1 for a in atts if a.error)

    keys = ["task_success", *scorer_names, "cost_per_task_usd", "latency_s", "tokens_per_task"]
    suite_metrics = {k: round(mean([c.metrics[k] for c in run.cases]), 6) for k in keys}
    suite_metrics["p50_latency_s"] = round(percentile(all_latencies, 0.5), 4)
    suite_metrics["p95_latency_s"] = round(percentile(all_latencies, 0.95), 4)
    run.summary = RunSummary(
        n_cases=len(run.cases),
        n_attempts=n_attempts,
        n_errors=n_errors,
        total_cost_usd=round(total_cost, 6),
        aborted=aborted,
        abort_reason=abort_reason,
        metrics=suite_metrics,
    )
    return run


async def run_suite(
    cfg: Config,
    suite_name: str | None = None,
    *,
    params: dict[str, Any] | None = None,
    label: str = "",
    repeats: int | None = None,
    progress: ProgressFn | None = None,
) -> RunResult:
    name, suite = cfg.suite(suite_name)
    params = dict(params or {})
    cases, dataset_hash = load_dataset(cfg.resolve(suite.dataset))
    adapter = build_adapter(cfg.target, cfg.base_dir, params)
    scorers = build_scorers(cfg, suite.scorers)
    n_repeats = repeats or suite.repeats

    jobs = [(case, r) for case in cases for r in range(n_repeats)]
    total = len(jobs)
    sem = asyncio.Semaphore(max(1, suite.concurrency))
    state = {"spent": 0.0, "done": 0, "aborted": False}
    results: dict[tuple[str, int], AttemptResult] = {}

    async def worker(case: Case, repeat: int) -> None:
        async with sem:
            if state["aborted"]:
                return
            att = await _attempt(adapter, scorers, case, repeat, cfg.target.timeout_s)
            results[(case.id, repeat)] = att
            state["spent"] += att.output.cost_usd if att.output else 0.0
            state["done"] += 1
            if suite.max_spend_usd is not None and state["spent"] >= suite.max_spend_usd:
                state["aborted"] = True
            if progress:
                progress(state["done"], total)

    await asyncio.gather(*(worker(c, r) for c, r in jobs))

    grouped: dict[str, list[AttemptResult]] = defaultdict(list)
    for (case_id, _), att in results.items():
        grouped[case_id].append(att)
    case_results = [
        CaseResult(
            case_id=c.id,
            input=c.input,
            tags=c.tags,
            expect=c.expect,
            attempts=sorted(grouped[c.id], key=lambda a: a.repeat),
        )
        for c in cases
        if grouped.get(c.id)
    ]
    aborted = bool(state["aborted"])
    reason = (
        f"spend cap of ${suite.max_spend_usd:g} reached after {state['done']} of {total} attempts"
        if aborted
        else None
    )
    run = RunResult(
        id=new_run_id(),
        suite=name,
        label=label,
        created_at=datetime.now(UTC).isoformat(timespec="microseconds"),
        dataset_hash=dataset_hash,
        config_hash=cfg.raw_hash,
        git_sha=detect_git_sha(),
        params=params,
        repeats=n_repeats,
        cases=case_results,
    )
    return finalise(run, suite, aborted, reason)
