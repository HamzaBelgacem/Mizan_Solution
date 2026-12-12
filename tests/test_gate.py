import pytest

from mizan.config import AbsoluteRule, GateConfig, RelativeRule
from mizan.gate import GateError, compare_runs

from .conftest import make_case, make_run


def cases(n: int, ok: int, **extra: float):
    """n cases, of which the first (n - ok) fail completely."""
    return [make_case(f"c{i:02d}", 0.0 if i < n - ok else 1.0, **extra) for i in range(n)]


GATE = GateConfig(relative={"task_success": RelativeRule(max_drop=0.03)})


def verdict_of(comp, kind="relative"):
    return next(r for r in comp.rules if r.kind == kind).verdict


def test_identical_runs_pass():
    base = make_run("b", cases(40, 40))
    head = make_run("h", cases(40, 40))
    comp = compare_runs(base, head, GATE)
    assert comp.verdict == "pass"
    assert comp.regressions == []


def test_large_consistent_drop_fails():
    base = make_run("b", cases(40, 40))
    head = make_run("h", [make_case(f"c{i:02d}", 0.7) for i in range(40)])
    comp = compare_runs(base, head, GATE)
    assert verdict_of(comp) == "fail"
    assert comp.verdict == "fail"


def test_small_noisy_drop_only_warns():
    """2 of 40 cases regress: the point estimate is -5 pts but the interval reaches zero."""
    base = make_run("b", cases(40, 40))
    head = make_run("h", cases(40, 38))
    comp = compare_runs(base, head, GATE)
    m = next(m for m in comp.metrics if m.metric == "task_success")
    assert m.delta < -0.03 < m.ci_high
    assert verdict_of(comp) == "warn"
    assert comp.verdict == "warn"


def test_drop_inside_tolerance_passes():
    base = make_run("b", cases(100, 100))
    head = make_run("h", cases(100, 99))  # -1 pt, tolerance is 3 pts
    assert verdict_of(compare_runs(base, head, GATE)) == "pass"


def test_improvement_passes():
    base = make_run("b", cases(40, 30))
    head = make_run("h", cases(40, 40))
    comp = compare_runs(base, head, GATE)
    assert verdict_of(comp) == "pass"
    assert comp.regressions == []


def test_lower_is_better_metric_uses_max_increase():
    gate = GateConfig(relative={"cost_per_task_usd": RelativeRule(max_increase=0.004)})
    base = make_run("b", [make_case(f"c{i}", cost_per_task_usd=0.010) for i in range(30)])
    head = make_run("h", [make_case(f"c{i}", cost_per_task_usd=0.020) for i in range(30)])
    comp = compare_runs(base, head, gate)
    assert verdict_of(comp) == "fail"
    cheaper = make_run("h2", [make_case(f"c{i}", cost_per_task_usd=0.002) for i in range(30)])
    assert verdict_of(compare_runs(base, cheaper, gate)) == "pass"


def test_wrong_rule_direction_is_a_config_error():
    base = make_run("b", cases(10, 10))
    head = make_run("h", cases(10, 10))
    with pytest.raises(GateError, match="lower-is-better"):
        compare_runs(base, head, GateConfig(relative={"cost_per_task_usd": RelativeRule(max_drop=0.1)}))
    with pytest.raises(GateError, match="higher-is-better"):
        compare_runs(base, head, GateConfig(relative={"task_success": RelativeRule(max_increase=0.1)}))


def test_unknown_metric_is_a_config_error():
    base = make_run("b", cases(10, 10))
    head = make_run("h", cases(10, 10))
    with pytest.raises(GateError, match="unknown metric 'nope'"):
        compare_runs(base, head, GateConfig(relative={"nope": RelativeRule(max_drop=0.1)}))
    with pytest.raises(GateError, match="unknown metric"):
        compare_runs(None, head, GateConfig(absolute={"nope": AbsoluteRule(min=0.5)}))


def test_absolute_floor_and_ceiling():
    head = make_run("h", cases(10, 6))  # 60% success
    fail = compare_runs(None, head, GateConfig(absolute={"task_success": AbsoluteRule(min=0.8)}))
    assert fail.verdict == "fail"
    assert "below floor" in fail.rules[0].detail
    ok = compare_runs(None, head, GateConfig(absolute={"task_success": AbsoluteRule(min=0.5)}))
    assert ok.verdict == "pass"


def test_budget_fails_immediately():
    head = make_run("h", [make_case("a", cost_per_task_usd=0.05)])
    comp = compare_runs(None, head, GateConfig(budget={"cost_per_task_usd": 0.03}))
    assert comp.verdict == "fail"
    assert comp.rules[0].kind == "budget"


def test_one_failed_critical_case_fails_the_gate():
    good = [make_case(f"c{i}", critical=False) for i in range(5)]
    crit_ok = make_case("crit_a", critical=True)
    crit_bad = make_case("crit_b", 2 / 3, critical=True)  # one of three repeats failed
    comp = compare_runs(None, make_run("h", [*good, crit_ok, crit_bad]), GateConfig())
    rule = next(r for r in comp.rules if r.kind == "critical")
    assert rule.verdict == "fail"
    assert "crit_b" in rule.detail and "1 of 2 passed" in rule.detail


def test_critical_all_pass():
    comp = compare_runs(None, make_run("h", [make_case("crit_a", critical=True)]), GateConfig())
    assert comp.verdict == "pass"


def test_no_critical_cases_adds_a_note_not_a_failure():
    comp = compare_runs(None, make_run("h", [make_case("a")]), GateConfig())
    assert comp.verdict == "pass"
    assert any("critical" in n for n in comp.notes)


def test_no_baseline_skips_relative_rules_with_a_note():
    comp = compare_runs(None, make_run("h", cases(10, 5)), GATE)
    assert comp.rules == [] and comp.metrics == []
    assert any("No baseline" in n for n in comp.notes)


def test_dataset_mismatch_warns_and_compares_shared_cases():
    base = make_run("b", cases(10, 10), dataset_hash="aaa")
    head = make_run("h", cases(12, 12), dataset_hash="bbb")
    comp = compare_runs(base, head, GATE)
    rule = next(r for r in comp.rules if r.kind == "dataset")
    assert rule.verdict == "warn"
    assert comp.metrics[0].n_cases == 10


def test_disjoint_cases_are_noted():
    base = make_run("b", [make_case("x")])
    head = make_run("h", [make_case("y")])
    comp = compare_runs(base, head, GATE)
    assert any("share no cases" in n for n in comp.notes)


def test_aborted_run_fails():
    head = make_run("h", cases(5, 5), aborted=True, abort_reason="spend cap reached")
    comp = compare_runs(None, head, GateConfig())
    assert comp.verdict == "fail"
    assert comp.rules[0].kind == "run"


def test_agent_errors_warn():
    head = make_run("h", cases(5, 5), n_errors=2)
    assert compare_runs(None, head, GateConfig()).verdict == "warn"


def test_overall_verdict_is_the_worst_rule():
    head = make_run("h", cases(10, 6), n_errors=1)  # warn (errors) + fail (floor)
    gate = GateConfig(absolute={"task_success": AbsoluteRule(min=0.9)})
    assert compare_runs(None, head, gate).verdict == "fail"


def test_regressions_are_sorted_worst_first():
    base = make_run("b", [make_case("a", 1.0), make_case("b", 1.0), make_case("c", 1.0)])
    head = make_run("h", [make_case("a", 1.0), make_case("b", 0.0), make_case("c", 2 / 3)])
    comp = compare_runs(base, head, GATE)
    assert [d.case_id for d in comp.regressions] == ["b", "c"]
