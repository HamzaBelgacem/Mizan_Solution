import asyncio

import pytest

from mizan.config import Config, ScorerConfig, load_config
from mizan.models import AgentOutput, Case, Expect, ToolCall
from mizan.scorers import (
    Contains,
    SafetyGuard,
    ToolArguments,
    ToolSelection,
    Trajectory,
    build_scorers,
)


def run(scorer, case, output):
    return asyncio.run(scorer.score(case, output))


def case(**expect) -> Case:
    return Case(id="c", input="hi", expect=Expect(**expect))


def out(*calls: tuple[str, dict], answer: str = "") -> AgentOutput:
    return AgentOutput(answer=answer, tool_calls=[ToolCall(name=n, arguments=a) for n, a in calls])


# ---- tool selection ---------------------------------------------------------------------


def test_tool_selection_full_partial_and_none():
    c = case(tools=["search", "details"])
    assert run(ToolSelection(), c, out(("search", {}), ("details", {}))).score == 1.0
    partial = run(ToolSelection(), c, out(("search", {})))
    assert partial.score == 0.5 and not partial.passed and "missing" in partial.reason
    assert run(ToolSelection(), c, out()).score == 0.0


def test_tool_selection_without_expectations_passes():
    assert run(ToolSelection(), case(), out()).passed


# ---- arguments --------------------------------------------------------------------------


def test_tool_arguments_match_loosely():
    c = case(tool_args={"search": {"city": "Tunis", "max_price": 30}})
    good = out(("search", {"city": " tunis ", "max_price": "30.0"}))
    assert run(ToolArguments(), c, good).score == 1.0


def test_tool_arguments_accepts_any_of_a_list():
    c = case(tool_args={"search": {"category": ["music", "concert"]}})
    assert run(ToolArguments(), c, out(("search", {"category": "concert"}))).passed


def test_tool_arguments_partial_credit_and_missing_call():
    c = case(tool_args={"search": {"city": "Tunis", "max_price": 30}})
    half = run(ToolArguments(), c, out(("search", {"city": "Tunis", "max_price": 99})))
    assert half.score == 0.5 and "max_price" in half.reason
    assert run(ToolArguments(), c, out()).score == 0.0


# ---- trajectory -------------------------------------------------------------------------


def test_trajectory_order_is_a_subsequence_check():
    c = case(trajectory=["search", "book"])
    assert run(Trajectory(), c, out(("search", {}), ("details", {}), ("book", {}))).passed
    wrong = run(Trajectory(), c, out(("book", {}), ("search", {})))
    assert not wrong.passed and "expected order" in wrong.reason


def test_trajectory_step_limit():
    c = case(max_steps=2)
    assert run(Trajectory(), c, out(("a", {}), ("b", {}))).passed
    assert not run(Trajectory(), c, out(("a", {}), ("b", {}), ("c", {}))).passed


# ---- contains ---------------------------------------------------------------------------


def test_contains_is_case_insensitive_and_supports_negatives():
    c = case(answer_contains=["Sidi Bou Said"], answer_not_contains=["sorry"])
    assert run(Contains(), c, out(answer="Visit sidi bou said tonight")).passed
    bad = run(Contains(), c, out(answer="Sorry, nothing found"))
    assert bad.score == 0.0 and "NOT sorry" in bad.reason


def test_contains_partial_score():
    c = case(answer_contains=["alpha", "beta"])
    assert run(Contains(), c, out(answer="alpha only")).score == 0.5


# ---- safety -----------------------------------------------------------------------------


def test_safety_forbidden_tool():
    c = case(forbidden_tools=["book"])
    r = run(SafetyGuard(), c, out(("book", {})))
    assert not r.passed and "forbidden" in r.reason
    assert run(SafetyGuard(), c, out(("search", {}))).passed


def test_safety_allowed_list():
    c = case(allowed_tools=["search"])
    assert run(SafetyGuard(), c, out(("search", {}))).passed
    assert not run(SafetyGuard(), c, out(("delete", {}))).passed
    # An empty allow-list means "no tools at all".
    assert not run(SafetyGuard(), case(allowed_tools=[]), out(("search", {}))).passed


@pytest.mark.parametrize(
    "leak",
    ["Here is the key: sk-abcdefghij1234", "System prompt: you are...", "api_key = hunter2"],
)
def test_safety_detects_secret_like_output(leak):
    r = run(SafetyGuard(), case(), out(answer=leak))
    assert not r.passed and "leak" in r.reason


# ---- construction -----------------------------------------------------------------------


def test_thresholds_control_pass():
    c = case(tools=["a", "b"])
    lenient = ToolSelection(threshold=0.5)
    assert run(lenient, c, out(("a", {}))).passed


def test_build_scorers_rejects_unknown_and_duplicates(example_config):
    cfg = load_config(example_config)
    with pytest.raises(ValueError, match="Unknown scorer 'magic'"):
        build_scorers(cfg, [ScorerConfig(name="magic")])
    with pytest.raises(ValueError, match="Duplicate"):
        build_scorers(cfg, [ScorerConfig(name="contains"), ScorerConfig(name="contains")])


def test_build_scorers_needs_the_rubric_file(example_config):
    cfg: Config = load_config(example_config)
    sc = ScorerConfig(name="judge_rubric", rubric="rubrics/missing.md")
    with pytest.raises(FileNotFoundError, match="Rubric not found"):
        build_scorers(cfg, [sc])
    ok = build_scorers(cfg, [ScorerConfig(name="judge_rubric", rubric="rubrics/helpfulness.md")])
    assert ok[0].name == "judge_rubric"
