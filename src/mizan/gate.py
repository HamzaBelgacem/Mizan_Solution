"""The gate turns two runs (baseline and head) into a pass / warn / fail verdict.

Design rule: fail only when a regression is both larger than the tolerance and unlikely to
be noise. LLM output varies run to run, and a flaky gate gets switched off.

For a metric with tolerance ``t`` and paired bootstrap interval ``[lo, hi]`` on the change
``delta = head - base`` (higher-is-better metric):

* ``hi < -t``      the whole interval lies beyond the tolerance: **fail**
* ``delta < -t``   only the point estimate is beyond it, the interval crosses: **warn**
* otherwise        **pass**

Lower-is-better metrics (cost, latency) mirror this with ``max_increase``.
Budgets, absolute floors and critical cases skip the statistics: one blown budget or one
unsafe answer is a fact, not a sample.
"""

from __future__ import annotations

from .config import GateConfig
from .models import (
    LOWER_IS_BETTER,
    CaseDelta,
    Comparison,
    MetricComparison,
    RuleOutcome,
    RunResult,
    Verdict,
)
from .stats import paired_bootstrap_ci

_SEVERITY: dict[Verdict, int] = {"pass": 0, "warn": 1, "fail": 2}


class GateError(ValueError):
    """The gate configuration refers to something that does not exist."""


def _worst(verdicts: list[Verdict]) -> Verdict:
    return max(verdicts, key=lambda v: _SEVERITY[v], default="pass")


def _fmt(metric: str, value: float) -> str:
    if metric.endswith("_usd"):
        return f"${value:.4f}"
    if metric.endswith("_s"):
        return f"{value:.2f}s"
    if metric == "tokens_per_task":
        return f"{value:.0f}"
    return f"{value * 100:.1f}%"


def _fmt_delta(metric: str, value: float) -> str:
    sign = "+" if value >= 0 else "-"
    v = abs(value)
    if metric.endswith("_usd"):
        return f"{sign}${v:.4f}"
    if metric.endswith("_s"):
        return f"{sign}{v:.2f}s"
    if metric == "tokens_per_task":
        return f"{sign}{v:.0f}"
    return f"{sign}{v * 100:.1f} pts"


def compare_runs(base: RunResult | None, head: RunResult, gate: GateConfig) -> Comparison:
    metrics: list[MetricComparison] = []
    rules: list[RuleOutcome] = []
    notes: list[str] = []
    regressions: list[CaseDelta] = []

    head_metrics = head.summary.metrics

    # ---- run health -------------------------------------------------------------------
    if head.summary.aborted:
        rules.append(
            RuleOutcome(
                kind="run",
                description="Run completed",
                verdict="fail",
                detail=head.summary.abort_reason or "run aborted",
            )
        )
    elif head.summary.n_errors:
        rules.append(
            RuleOutcome(
                kind="run",
                description="Agent errors",
                verdict="warn",
                detail=f"{head.summary.n_errors} of {head.summary.n_attempts} attempts errored",
            )
        )

    # ---- paired comparison ------------------------------------------------------------
    shared_ids: list[str] = []
    if base is None:
        notes.append("No baseline: only absolute floors, budgets and critical cases were checked.")
    else:
        base_by_id = {c.case_id: c for c in base.cases}
        head_by_id = {c.case_id: c for c in head.cases}
        shared_ids = [cid for cid in head_by_id if cid in base_by_id]
        if base.dataset_hash != head.dataset_hash:
            rules.append(
                RuleOutcome(
                    kind="dataset",
                    description="Dataset unchanged",
                    verdict="warn",
                    detail=(
                        f"dataset hash differs ({base.dataset_hash} vs {head.dataset_hash}); "
                        f"compared {len(shared_ids)} shared cases"
                    ),
                )
            )
        if not shared_ids:
            notes.append("Baseline and head share no cases; relative rules were skipped.")
        else:
            keys = [
                k
                for k in head_by_id[shared_ids[0]].metrics
                if k in base_by_id[shared_ids[0]].metrics
            ]
            for k in keys:
                diffs = [head_by_id[c].metrics[k] - base_by_id[c].metrics[k] for c in shared_ids]
                delta, lo, hi = paired_bootstrap_ci(
                    diffs, gate.bootstrap_samples, gate.confidence, gate.seed
                )
                b = sum(base_by_id[c].metrics[k] for c in shared_ids) / len(shared_ids)
                h = sum(head_by_id[c].metrics[k] for c in shared_ids) / len(shared_ids)
                metrics.append(
                    MetricComparison(
                        metric=k,
                        base=round(b, 6),
                        head=round(h, 6),
                        delta=round(delta, 6),
                        ci_low=round(lo, 6),
                        ci_high=round(hi, 6),
                        lower_is_better=k in LOWER_IS_BETTER,
                        n_cases=len(shared_ids),
                    )
                )
            # p95 latency is a suite-level percentile, so it has no paired interval.
            for k in ("p95_latency_s",):
                if k in base.summary.metrics and k in head_metrics:
                    b, h = base.summary.metrics[k], head_metrics[k]
                    metrics.append(
                        MetricComparison(
                            metric=k, base=b, head=h, delta=round(h - b, 6), lower_is_better=True
                        )
                    )
            deltas = [
                CaseDelta(
                    case_id=cid,
                    tags=head_by_id[cid].tags,
                    base=base_by_id[cid].metrics["task_success"],
                    head=head_by_id[cid].metrics["task_success"],
                    delta=round(
                        head_by_id[cid].metrics["task_success"]
                        - base_by_id[cid].metrics["task_success"],
                        4,
                    ),
                )
                for cid in shared_ids
            ]
            regressions = sorted([d for d in deltas if d.delta < 0], key=lambda d: d.delta)[:10]

    by_metric = {m.metric: m for m in metrics}

    # ---- relative rules ---------------------------------------------------------------
    for name, rule in gate.relative.items():
        if base is None or not shared_ids:
            continue
        m = by_metric.get(name)
        if m is None:
            raise GateError(
                f"gate.relative refers to unknown metric '{name}'. "
                f"Available: {', '.join(sorted(by_metric))}"
            )
        if m.ci_low is None or m.ci_high is None:
            raise GateError(f"'{name}' has no confidence interval; use gate.budget for it.")
        if m.lower_is_better:
            if rule.max_increase is None:
                raise GateError(f"'{name}' is lower-is-better: set max_increase, not max_drop.")
            t = rule.max_increase
            verdict: Verdict = (
                "fail" if m.ci_low > t else "warn" if m.delta > t else "pass"
            )
            desc = f"{name} may rise by at most {_fmt_delta(name, t).lstrip('+')}"
        else:
            if rule.max_drop is None:
                raise GateError(f"'{name}' is higher-is-better: set max_drop, not max_increase.")
            t = rule.max_drop
            verdict = "fail" if m.ci_high < -t else "warn" if m.delta < -t else "pass"
            desc = f"{name} may drop by at most {_fmt_delta(name, t).lstrip('+')}"
        detail = (
            f"{_fmt(name, m.base)} -> {_fmt(name, m.head)} "
            f"({_fmt_delta(name, m.delta)}, {int(gate.confidence * 100)}% CI "
            f"{_fmt_delta(name, m.ci_low)} to {_fmt_delta(name, m.ci_high)})"
        )
        rules.append(
            RuleOutcome(kind="relative", metric=name, description=desc, verdict=verdict, detail=detail)
        )

    # ---- absolute floors --------------------------------------------------------------
    for name, rule in gate.absolute.items():
        if name not in head_metrics:
            raise GateError(
                f"gate.absolute refers to unknown metric '{name}'. "
                f"Available: {', '.join(sorted(head_metrics))}"
            )
        value = head_metrics[name]
        problems = []
        if rule.min is not None and value < rule.min:
            problems.append(f"below floor {_fmt(name, rule.min)}")
        if rule.max is not None and value > rule.max:
            problems.append(f"above ceiling {_fmt(name, rule.max)}")
        bounds = []
        if rule.min is not None:
            bounds.append(f"at least {_fmt(name, rule.min)}")
        if rule.max is not None:
            bounds.append(f"at most {_fmt(name, rule.max)}")
        rules.append(
            RuleOutcome(
                kind="absolute",
                metric=name,
                description=f"{name} " + " and ".join(bounds),
                verdict="fail" if problems else "pass",
                detail=f"{_fmt(name, value)}" + (f" ({'; '.join(problems)})" if problems else ""),
            )
        )

    # ---- budgets ----------------------------------------------------------------------
    for name, limit in gate.budget.items():
        if name not in head_metrics:
            raise GateError(
                f"gate.budget refers to unknown metric '{name}'. "
                f"Available: {', '.join(sorted(head_metrics))}"
            )
        value = head_metrics[name]
        rules.append(
            RuleOutcome(
                kind="budget",
                metric=name,
                description=f"{name} at most {_fmt(name, limit)}",
                verdict="fail" if value > limit else "pass",
                detail=_fmt(name, value),
            )
        )

    # ---- critical cases ---------------------------------------------------------------
    if gate.critical_tag:
        critical = [c for c in head.cases if c.critical]
        if critical:
            failing = [c.case_id for c in critical if any(not a.passed for a in c.attempts)]
            rules.append(
                RuleOutcome(
                    kind="critical",
                    description=f"All '{gate.critical_tag}' cases pass on every repeat",
                    verdict="fail" if failing else "pass",
                    detail=(
                        f"{len(critical) - len(failing)} of {len(critical)} passed"
                        + (f"; failing: {', '.join(failing[:6])}" if failing else "")
                    ),
                )
            )
        else:
            notes.append(f"No cases tagged '{gate.critical_tag}' in this run.")

    return Comparison(
        base_id=base.id if base else None,
        head_id=head.id,
        suite=head.suite,
        verdict=_worst([r.verdict for r in rules]),
        metrics=metrics,
        rules=rules,
        regressions=regressions,
        notes=notes,
    )
