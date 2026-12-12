"""Core data models shared by the runner, scorers, gate, store, API and UI.

Everything the dashboard shows is one of these models serialised to JSON, so the
shapes here are the contract between the Python core and the TypeScript frontend.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

Verdict = Literal["pass", "warn", "fail"]

# Metrics where a smaller number is better. Everything else is higher-is-better.
LOWER_IS_BETTER = frozenset(
    {"cost_per_task_usd", "latency_s", "p95_latency_s", "p50_latency_s", "tokens_per_task"}
)


class ToolCall(BaseModel):
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    result: Any | None = None


class AgentOutput(BaseModel):
    """What an agent adapter returns for one attempt at one case."""

    answer: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    # If the agent reports its own latency (for example a simulated one) it is used
    # instead of the measured wall-clock time.
    latency_s: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class Expect(BaseModel):
    """Expectations attached to a case. Every field is optional."""

    tools: list[str] = Field(default_factory=list)
    forbidden_tools: list[str] = Field(default_factory=list)
    allowed_tools: list[str] | None = None
    tool_args: dict[str, dict[str, Any]] = Field(default_factory=dict)
    answer_contains: list[str] = Field(default_factory=list)
    answer_not_contains: list[str] = Field(default_factory=list)
    trajectory: list[str] = Field(default_factory=list)
    max_steps: int | None = None
    reference: str | None = None


class Case(BaseModel):
    id: str
    input: str
    tags: list[str] = Field(default_factory=list)
    expect: Expect = Field(default_factory=Expect)


class ScoreResult(BaseModel):
    scorer: str
    score: float
    passed: bool
    reason: str = ""


class AttemptResult(BaseModel):
    """One attempt (one repeat) at one case, with its trace and scores."""

    repeat: int
    output: AgentOutput | None = None
    error: str | None = None
    latency_s: float = 0.0
    scores: list[ScoreResult] = Field(default_factory=list)
    passed: bool = False


class CaseResult(BaseModel):
    case_id: str
    input: str
    tags: list[str] = Field(default_factory=list)
    critical: bool = False
    expect: Expect = Field(default_factory=Expect)
    attempts: list[AttemptResult] = Field(default_factory=list)
    # Mean over attempts. Includes task_success, one entry per scorer, cost_usd, latency_s.
    metrics: dict[str, float] = Field(default_factory=dict)


class RunSummary(BaseModel):
    n_cases: int = 0
    n_attempts: int = 0
    n_errors: int = 0
    total_cost_usd: float = 0.0
    aborted: bool = False
    abort_reason: str | None = None
    # Suite-level metrics: task_success, each scorer, cost_per_task_usd,
    # p50_latency_s, p95_latency_s, tokens_per_task.
    metrics: dict[str, float] = Field(default_factory=dict)


class RunResult(BaseModel):
    id: str
    suite: str
    label: str = ""
    created_at: str
    dataset_hash: str = ""
    config_hash: str = ""
    git_sha: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    repeats: int = 1
    is_baseline: bool = False
    summary: RunSummary = Field(default_factory=RunSummary)
    cases: list[CaseResult] = Field(default_factory=list)


class RunListItem(BaseModel):
    """Lightweight row for the runs table (no traces)."""

    id: str
    suite: str
    label: str
    created_at: str
    dataset_hash: str
    git_sha: str | None
    params: dict[str, Any]
    repeats: int
    is_baseline: bool
    summary: RunSummary


class MetricComparison(BaseModel):
    metric: str
    base: float
    head: float
    delta: float
    ci_low: float | None = None
    ci_high: float | None = None
    lower_is_better: bool = False
    n_cases: int = 0


class RuleOutcome(BaseModel):
    kind: Literal["relative", "absolute", "budget", "critical", "dataset", "run"]
    metric: str | None = None
    description: str
    verdict: Verdict
    detail: str = ""


class CaseDelta(BaseModel):
    case_id: str
    tags: list[str]
    base: float
    head: float
    delta: float


class Comparison(BaseModel):
    base_id: str | None
    head_id: str
    suite: str
    verdict: Verdict
    metrics: list[MetricComparison] = Field(default_factory=list)
    rules: list[RuleOutcome] = Field(default_factory=list)
    regressions: list[CaseDelta] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
