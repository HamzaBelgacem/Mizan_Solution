"""Reporters: terminal (Rich) and GitHub pull-request comment (Markdown)."""

from __future__ import annotations

from rich import box
from rich.console import Console
from rich.table import Table

from .gate import _fmt, _fmt_delta
from .models import Comparison, MetricComparison, RunResult, Verdict

COMMENT_MARKER = "<!-- mizan-comment -->"
_STYLE = {"pass": "green", "warn": "yellow", "fail": "red"}
_LABEL = {"pass": "PASS", "warn": "WARN", "fail": "FAIL"}

# Order and friendly names for the metrics shown in reports.
_DISPLAY = {
    "task_success": "Task success",
    "tool_selection": "Tool selection",
    "tool_arguments": "Tool arguments",
    "trajectory": "Trajectory",
    "contains": "Answer contains",
    "safety_guard": "Safety guard",
    "judge_rubric": "Judge rubric",
    "cost_per_task_usd": "Cost per task",
    "latency_s": "Mean latency",
    "p50_latency_s": "p50 latency",
    "p95_latency_s": "p95 latency",
    "tokens_per_task": "Tokens per task",
}


def _name(metric: str) -> str:
    return _DISPLAY.get(metric, metric)


def _ci(m: MetricComparison) -> str:
    if m.ci_low is None or m.ci_high is None:
        return "n/a"
    return f"{_fmt_delta(m.metric, m.ci_low)} to {_fmt_delta(m.metric, m.ci_high)}"


def print_run(run: RunResult, console: Console | None = None) -> None:
    console = console or Console()
    s = run.summary
    title = f"{run.id}  suite={run.suite}  cases={s.n_cases}  repeats={run.repeats}"
    table = Table(title=title, box=box.SIMPLE_HEAVY, title_justify="left")
    table.add_column("Metric")
    table.add_column("Value", justify="right")
    for key, value in s.metrics.items():
        table.add_row(_name(key), _fmt(key, value))
    console.print(table)
    console.print(f"Total cost: ${s.total_cost_usd:.4f}   Errors: {s.n_errors}")
    if s.aborted:
        console.print(f"[red]Run aborted:[/red] {s.abort_reason}")
    failing = [c for c in run.cases if c.metrics.get("task_success", 1) < 1]
    if failing:
        console.print(f"\n{len(failing)} case(s) with at least one failing attempt:")
        for c in sorted(failing, key=lambda c: c.metrics["task_success"])[:8]:
            bad = next((a for a in c.attempts if not a.passed), None)
            why = ""
            if bad:
                why = "; ".join(f"{x.scorer}: {x.reason}" for x in bad.scores if not x.passed)
                why = why or (bad.error or "")
            why = " ".join(why.split())[:110]
            console.print(f"  {c.case_id:28s} {c.metrics['task_success'] * 100:5.1f}%  {why}")


def print_comparison(comp: Comparison, console: Console | None = None) -> None:
    console = console or Console()
    console.print(
        f"\n[bold]Mizan gate: [{_STYLE[comp.verdict]}]{_LABEL[comp.verdict]}[/]"
        f"[/bold]   head={comp.head_id}   base={comp.base_id or 'none'}"
    )
    if comp.metrics:
        t = Table(box=box.SIMPLE_HEAVY)
        for col in ("Metric", "Base", "Head", "Change", "95% CI of change"):
            t.add_column(col, justify="left" if col == "Metric" else "right")
        for m in comp.metrics:
            t.add_row(
                _name(m.metric),
                _fmt(m.metric, m.base),
                _fmt(m.metric, m.head),
                _fmt_delta(m.metric, m.delta),
                _ci(m),
            )
        console.print(t)
    rt = Table(box=box.SIMPLE_HEAVY)
    rt.add_column("Result")
    rt.add_column("Rule")
    rt.add_column("Detail")
    for r in comp.rules:
        rt.add_row(f"[{_STYLE[r.verdict]}]{_LABEL[r.verdict]}[/]", r.description, r.detail)
    console.print(rt)
    if comp.regressions:
        console.print("Worst regressions (task success per case):")
        for d in comp.regressions[:5]:
            console.print(f"  {d.case_id:28s} {d.base * 100:5.1f}% -> {d.head * 100:5.1f}%")
    for note in comp.notes:
        console.print(f"[dim]{note}[/dim]")


def _md_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def comparison_markdown(
    comp: Comparison, head: RunResult | None = None, base: RunResult | None = None
) -> str:
    verdict: Verdict = comp.verdict
    lines = [COMMENT_MARKER, f"### Mizan: {_LABEL[verdict]}", ""]
    if comp.metrics:
        lines += [
            "| Metric | Base | This PR | Change | 95% CI of change |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
        for m in comp.metrics:
            lines.append(
                f"| {_name(m.metric)} | {_fmt(m.metric, m.base)} | {_fmt(m.metric, m.head)} "
                f"| {_fmt_delta(m.metric, m.delta)} | {_ci(m)} |"
            )
        lines.append("")
    lines += ["| Result | Rule | Detail |", "| --- | --- | --- |"]
    for r in comp.rules:
        lines.append(f"| {_LABEL[r.verdict]} | {_md_cell(r.description)} | {_md_cell(r.detail)} |")
    if comp.regressions:
        worst = ", ".join(f"`{d.case_id}`" for d in comp.regressions[:5])
        lines += ["", f"Worst regressions: {worst}"]
    for note in comp.notes:
        lines += ["", f"_{note}_"]
    meta = [f"head `{comp.head_id}`", f"base `{comp.base_id or 'none'}`"]
    if head:
        meta.append(f"dataset `{head.dataset_hash}`")
        if head.git_sha:
            meta.append(f"commit `{head.git_sha}`")
        meta.append(f"{head.summary.n_cases} cases x {head.repeats} repeats")
    lines += ["", "<sub>" + " | ".join(meta) + "</sub>"]
    return "\n".join(lines) + "\n"
