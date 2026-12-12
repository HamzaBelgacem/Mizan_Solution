import asyncio
import json

import httpx
import pytest

from mizan.config import JudgeConfig
from mizan.judge import HeuristicJudge, OpenAICompatibleJudge, build_judge
from mizan.models import AgentOutput, Case, Expect, ToolCall


def case(reference: str | None = None, text: str = "find a concert") -> Case:
    return Case(id="c", input=text, expect=Expect(reference=reference))


def grade(judge, c, output, rubric="be helpful"):
    return asyncio.run(judge.grade(rubric, c, output))


# ---- heuristic judge --------------------------------------------------------------------


def test_heuristic_empty_answer_scores_zero():
    assert grade(HeuristicJudge(), case("anything"), AgentOutput(answer="  ")).score == 0.0


def test_heuristic_reference_recall():
    c = case("Jazz Night at the Medina starts at nine")
    good = AgentOutput(answer="Jazz Night at the Medina starts at nine tonight")
    off = AgentOutput(answer="I could not find anything relevant")
    assert grade(HeuristicJudge(), c, good).score == 1.0
    assert grade(HeuristicJudge(), c, off).score < 0.3


def test_heuristic_penalises_fabricated_titles_and_prices():
    result = {"title": "Jazz Night", "price": 25}
    calls = [ToolCall(name="search", arguments={}, result=result)]
    grounded = AgentOutput(answer='Try "Jazz Night" for €25', tool_calls=calls)
    invented = AgentOutput(answer='Try "Opera Gala" for €90', tool_calls=calls)
    assert grade(HeuristicJudge(), case(), grounded).score == 1.0
    fake = grade(HeuristicJudge(), case(), invented)
    assert fake.score == pytest.approx(0.2)  # two fabrications at 0.4 each
    assert "not in tool results" in fake.reason


def test_heuristic_without_anything_to_check_is_lenient():
    assert grade(HeuristicJudge(), case(), AgentOutput(answer="Sure, happy to help.")).score == 1.0


# ---- openai-compatible judge (mock transport, no network) -------------------------------


CFG = JudgeConfig(type="openai_compatible", base_url="https://judge.test/v1", model="m1")


def reply(content: str) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


def make_judge(handler, tmp_path=None):
    calls: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return handler(request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(wrapped))
    cache = tmp_path / "cache.jsonl" if tmp_path else None
    return OpenAICompatibleJudge(CFG, cache_path=cache, client=client), calls


@pytest.mark.parametrize(("raw", "expected"), [(5, 1.0), (3, 0.5), (1, 0.0)])
def test_judge_maps_1_to_5_onto_0_to_1(raw, expected):
    judge, _ = make_judge(lambda r: reply(json.dumps({"score": raw, "reason": "ok"})))
    assert grade(judge, case(), AgentOutput(answer="a")).score == expected


def test_judge_sends_the_rubric_and_auth_header(monkeypatch):
    monkeypatch.setenv("MIZAN_JUDGE_API_KEY", "secret")
    judge, calls = make_judge(lambda r: reply('{"score": 4, "reason": "fine"}'))
    grade(judge, case("ref text"), AgentOutput(answer="the answer"), rubric="RUBRIC-XYZ")
    request = calls[0]
    assert str(request.url) == "https://judge.test/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer secret"
    body = json.loads(request.content)
    assert body["model"] == "m1" and body["temperature"] == 0
    prompt = body["messages"][1]["content"]
    assert "RUBRIC-XYZ" in prompt and "ref text" in prompt and "the answer" in prompt


def test_judge_tolerates_prose_around_the_json():
    judge, _ = make_judge(lambda r: reply('Sure! {"score": 5, "reason": "great"} Hope that helps.'))
    assert grade(judge, case(), AgentOutput(answer="a")).score == 1.0


def test_judge_caches_verdicts_in_memory_and_on_disk(tmp_path):
    judge, calls = make_judge(lambda r: reply('{"score": 5, "reason": "ok"}'), tmp_path)
    out = AgentOutput(answer="same answer")
    grade(judge, case(), out)
    grade(judge, case(), out)
    assert len(calls) == 1
    # A fresh judge (a later CI run) reads the cache file and makes no request at all.
    judge2, calls2 = make_judge(lambda r: pytest.fail("cache miss"), tmp_path)
    assert grade(judge2, case(), out).score == 1.0
    assert calls2 == []
    # A different answer is a different key.
    grade(judge, case(), AgentOutput(answer="other"))
    assert len(calls) == 2


def test_judge_retries_once_on_unparseable_reply():
    replies = iter(["not json at all", '{"score": 5, "reason": "ok"}'])
    judge, calls = make_judge(lambda r: reply(next(replies)))
    assert grade(judge, case(), AgentOutput(answer="a")).score == 1.0
    assert len(calls) == 2


def test_judge_failure_scores_zero_and_is_not_cached(tmp_path):
    judge, calls = make_judge(lambda r: httpx.Response(500, text="boom"), tmp_path)
    verdict = grade(judge, case(), AgentOutput(answer="a"))
    assert verdict.score == 0.0 and verdict.reason.startswith("judge failed")
    assert not (tmp_path / "cache.jsonl").exists()
    assert len(calls) == 2


def test_build_judge_validates_config():
    assert isinstance(build_judge(JudgeConfig()), HeuristicJudge)
    with pytest.raises(ValueError, match="needs base_url and model"):
        build_judge(JudgeConfig(type="openai_compatible"))
    with pytest.raises(ValueError, match="Unknown judge type"):
        build_judge(JudgeConfig(type="mystery"))
