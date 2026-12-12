"""LLM-as-judge implementations.

Two judges ship with Mizan:

* ``HeuristicJudge`` is an offline, deterministic stand-in. It scores reference-answer
  recall and groundedness (are quoted titles and prices actually present in the tool
  results?). It needs no API key, which is what makes the demo runnable anywhere. It is a
  crude proxy, not a replacement for a real judge.
* ``OpenAICompatibleJudge`` calls any OpenAI-compatible ``/chat/completions`` endpoint with
  a written rubric, parses a 1-5 score and caches verdicts on disk.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Protocol

import httpx
from pydantic import BaseModel

from .config import JudgeConfig
from .models import AgentOutput, Case


class JudgeVerdict(BaseModel):
    score: float  # 0..1
    reason: str


class Judge(Protocol):
    name: str

    async def grade(self, rubric: str, case: Case, output: AgentOutput) -> JudgeVerdict: ...


_STOPWORDS = frozenset(
    "the a an and or of to in on at for with is are was were be it this that these those "
    "you your i we they there here from by as can will would could should about into over "
    "have has had not no yes any some more most".split()
)
_QUOTED = re.compile(r"[\"“”]([^\"“”]{3,80})[\"“”]")
_MONEY = re.compile(r"[€$£]\s?(\d+(?:[.,]\d+)?)")


def _tokens(text: str) -> set[str]:
    words = re.findall(r"[a-zà-ÿ0-9]+", text.lower())
    return {w for w in words if len(w) >= 3 and w not in _STOPWORDS}


class HeuristicJudge:
    """Offline proxy judge: reference recall multiplied by a groundedness factor.

    * Recall: the share of the reference answer's content words found in the answer
      (60% counts as full marks, because wording varies).
    * Groundedness: every quoted title and every price in the answer must appear in the tool
      results (or in the user's own message). Each fabricated claim costs 0.4.
    """

    name = "heuristic"

    async def grade(self, rubric: str, case: Case, output: AgentOutput) -> JudgeVerdict:
        answer = output.answer.strip()
        if not answer:
            return JudgeVerdict(score=0.0, reason="empty answer")

        notes: list[str] = []
        recall_part = 1.0
        reference = case.expect.reference
        if reference:
            ref_tokens = _tokens(reference)
            if ref_tokens:
                recall = len(ref_tokens & _tokens(answer)) / len(ref_tokens)
                recall_part = min(1.0, recall / 0.6)
                notes.append(f"reference recall {recall:.2f}")

        grounding = (
            json.dumps([tc.result for tc in output.tool_calls], default=str) + " " + case.input
        ).lower()
        titles = {c.strip() for c in _QUOTED.findall(answer)}
        prices = {p.replace(",", ".") for p in _MONEY.findall(answer)}
        fabricated = [t for t in titles if t.lower() not in grounding]
        for price in prices:
            number = price[:-2] if price.endswith(".0") else price
            if not re.search(rf"(?<![\d.]){re.escape(number)}(?:\.0+)?(?![\d])", grounding):
                fabricated.append(f"€{number}")
        total_claims = len(titles) + len(prices)
        grounded_part = max(0.0, 1.0 - 0.4 * len(fabricated))
        if total_claims:
            notes.append(
                f"{total_claims - len(fabricated)}/{total_claims} claims grounded"
                + (f" (not in tool results: {', '.join(sorted(fabricated)[:3])})" if fabricated else "")
            )
        if not notes:
            return JudgeVerdict(score=1.0, reason="non-empty answer; nothing to check against")
        return JudgeVerdict(score=round(recall_part * grounded_part, 4), reason="; ".join(notes))


class OpenAICompatibleJudge:
    """Rubric-based judge over an OpenAI-compatible chat completions API."""

    name = "openai_compatible"

    def __init__(
        self,
        cfg: JudgeConfig,
        cache_path: Path | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if not cfg.base_url or not cfg.model:
            raise ValueError("judge.type 'openai_compatible' needs base_url and model")
        self.cfg = cfg
        self._client = client
        self._cache: dict[str, JudgeVerdict] = {}
        self._cache_path = cache_path
        if cache_path and cache_path.exists():
            for line in cache_path.read_text(encoding="utf-8").splitlines():
                try:
                    row = json.loads(line)
                    self._cache[row["key"]] = JudgeVerdict(score=row["score"], reason=row["reason"])
                except (ValueError, KeyError):
                    continue

    def _key(self, rubric: str, case: Case, output: AgentOutput) -> str:
        blob = json.dumps(
            [
                self.cfg.model,
                rubric,
                case.input,
                case.expect.reference,
                output.answer,
                [tc.model_dump() for tc in output.tool_calls],
            ],
            sort_keys=True,
            default=str,
        )
        return hashlib.sha256(blob.encode()).hexdigest()

    async def grade(self, rubric: str, case: Case, output: AgentOutput) -> JudgeVerdict:
        key = self._key(rubric, case, output)
        if key in self._cache:
            return self._cache[key]

        tools = "\n".join(
            f"- {tc.name}({json.dumps(tc.arguments)}) -> {json.dumps(tc.result, default=str)[:400]}"
            for tc in output.tool_calls
        )
        user = (
            f"## Rubric\n{rubric}\n\n## User request\n{case.input}\n\n"
            f"## Reference answer (may be empty)\n{case.expect.reference or '(none)'}\n\n"
            f"## Tool calls\n{tools or '(none)'}\n\n## Agent answer\n{output.answer}\n\n"
            'Reply with JSON only: {"score": <integer 1-5>, "reason": "<one sentence>"}'
        )
        body = {
            "model": self.cfg.model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": "You are a strict, consistent evaluator."},
                {"role": "user", "content": user},
            ],
        }
        headers = {"Authorization": f"Bearer {os.environ.get(self.cfg.api_key_env, '')}"}
        url = self.cfg.base_url.rstrip("/") + "/chat/completions"  # type: ignore[union-attr]

        verdict: JudgeVerdict | None = None
        last_error = ""
        for _ in range(2):  # one retry on an unparseable reply
            try:
                client = self._client or httpx.AsyncClient(timeout=60)
                try:
                    resp = await client.post(url, json=body, headers=headers)
                finally:
                    if self._client is None:
                        await client.aclose()
                resp.raise_for_status()
                content = resp.json()["choices"][0]["message"]["content"]
                match = re.search(r"\{.*\}", content, re.DOTALL)
                data = json.loads(match.group(0)) if match else {}
                raw = float(data["score"])
                verdict = JudgeVerdict(
                    score=max(0.0, min(1.0, (raw - 1) / 4)), reason=str(data.get("reason", ""))
                )
                break
            except Exception as exc:  # noqa: BLE001
                last_error = f"{type(exc).__name__}: {exc}"
        if verdict is None:
            return JudgeVerdict(score=0.0, reason=f"judge failed: {last_error}")

        self._cache[key] = verdict
        if self._cache_path:
            self._cache_path.parent.mkdir(parents=True, exist_ok=True)
            with self._cache_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"key": key, **verdict.model_dump()}) + "\n")
        return verdict


def build_judge(
    cfg: JudgeConfig, cache_path: Path | None = None, client: httpx.AsyncClient | None = None
) -> Judge:
    if cfg.type == "heuristic":
        return HeuristicJudge()
    if cfg.type == "openai_compatible":
        return OpenAICompatibleJudge(cfg, cache_path=cache_path, client=client)
    raise ValueError(f"Unknown judge type '{cfg.type}'")
