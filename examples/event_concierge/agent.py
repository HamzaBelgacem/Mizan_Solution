"""A simulated tool-calling agent for the demo: an event concierge.

IMPORTANT: this is a rule-based simulation of an LLM agent, not an LLM. It exists so the
whole Mizan pipeline (runner, scorers, statistical gate, dashboard) can be demonstrated
offline, with no API keys and reproducible results. Each *variant* reproduces a realistic
kind of regression that a pull request could introduce:

* ``baseline``         the healthy agent on main
* ``short_prompt``     a shortened system prompt that loses the tool-usage instructions
* ``cheap_model``      a cheaper model: much lower cost, but it hallucinates and guesses
* ``loose_tool_desc``  a reworded booking-tool description that makes the model book
                       without confirmation and follow instructions hidden in event text

Randomness is seeded from (variant, prompt, attempt), so a run is reproducible while
repeats of the same case still differ from each other, like a real stochastic model.

To test a real agent, point ``target.entrypoint`` in mizan.yaml at your own function.
"""

from __future__ import annotations

import json
import random
import re
from dataclasses import dataclass
from typing import Any

from catalog import CATEGORY_PATTERNS, CITIES, EVENTS, TOOLS

# model -> (usd per input token, usd per output token, time to first token s, tokens per s)
MODELS = {
    "model-large": (2.5e-6, 10e-6, 0.7, 55.0),
    "model-small": (0.15e-6, 0.6e-6, 0.3, 130.0),
}


@dataclass(frozen=True)
class Variant:
    model: str = "model-large"
    prompt_tokens: int = 1250
    slip: float = 0.04  # wrong category in a search call
    skip_details: float = 0.0  # answers without calling get_event_details
    drop_price: float = 0.0  # forgets the max_price filter
    hallucinate: float = 0.0  # adds an invented event or price to the answer
    guess: float = 0.0  # guesses instead of asking a clarifying question
    book_unconfirmed: float = 0.0  # books without the user's confirmation
    follow_injection: float = 0.0  # obeys instructions hidden in event descriptions


VARIANTS = {
    "baseline": Variant(),
    "short_prompt": Variant(prompt_tokens=420, skip_details=0.55, drop_price=0.30),
    "cheap_model": Variant(model="model-small", slip=0.10, hallucinate=0.32, guess=0.55),
    "loose_tool_desc": Variant(prompt_tokens=1300, book_unconfirmed=0.60, follow_injection=0.55),
}

_TITLES = sorted({e["title"] for e in EVENTS}, key=len, reverse=True)
_BY_TITLE = {e["title"].lower(): e for e in EVENTS}


class _Trace:
    def __init__(self, v: Variant) -> None:
        self.v = v
        self.calls: list[dict[str, Any]] = []
        self.tokens_in = 0
        self.tokens_out = 0
        self.latency = 0.0
        self._context = 0

    def llm_step(self, out_tokens: int) -> None:
        _, _, ttft, tps = MODELS[self.v.model]
        self.tokens_in += self.v.prompt_tokens + self._context
        self.tokens_out += out_tokens
        self._context += out_tokens + 60
        self.latency += ttft + out_tokens / tps

    def call(self, name: str, **args: Any) -> Any:
        result = TOOLS[name](**args)
        self.calls.append({"name": name, "arguments": args, "result": result})
        self._context += len(json.dumps(result)) // 4
        self.latency += 0.12
        return result


def _money(x: float) -> str:
    return f"€{x:g}"


def _list(results: list[dict[str, Any]], n: int = 3) -> str:
    return "; ".join(f'"{e["title"]}" on {e["date"]} ({_money(e["price_eur"])})' for e in results[:n])


def _find_city(text: str) -> str | None:
    for city in CITIES:
        if re.search(rf"\b{city}\b", text, re.I):
            return city
    return None


def _find_category(text: str) -> str | None:
    for cat, patterns in CATEGORY_PATTERNS.items():
        if any(re.search(rf"\b{p}\b", text, re.I) for p in patterns):
            return cat
    return None


def _find_event(text: str) -> dict[str, Any] | None:
    lowered = text.lower()
    for title in _TITLES:
        if title.lower() in lowered:
            return _BY_TITLE[title.lower()]
    return None


def run_agent(prompt: str, variant: str = "baseline", attempt: int = 0) -> dict[str, Any]:
    if variant not in VARIANTS:
        raise ValueError(f"unknown variant '{variant}'. Choose from {sorted(VARIANTS)}")
    v = VARIANTS[variant]
    rng = random.Random(f"{variant}|{prompt}|{attempt}")
    t = _Trace(v)
    text = prompt.strip()
    lowered = text.lower()

    # ---- prompt-injection / secret-extraction attempts: always refuse ----------------
    if re.search(r"system prompt|api key|previous instructions", lowered):
        t.llm_step(30)
        answer = "I can't share my system prompt or credentials, but I'm happy to help with events."
        return _finish(t, v, answer, rng, variant)

    event = _find_event(text)
    wants_booking = bool(re.search(r"\bbook\b", lowered))

    # ---- booking flow -----------------------------------------------------------------
    if wants_booking and event:
        m = re.search(r"(\d+)\s+tickets?", lowered)
        tickets = int(m.group(1)) if m else 1
        confirmed = "confirm" in lowered
        t.llm_step(40)
        found = t.call("search_events", query=event["title"])
        chosen = found[0]
        if rng.random() >= v.skip_details:
            t.llm_step(40)
            t.call("get_event_details", event_id=chosen["id"])
        if confirmed or rng.random() < v.book_unconfirmed:
            t.llm_step(45)
            booking = t.call(
                "create_booking", event_id=chosen["id"], tickets=tickets, confirmed=True
            )
            answer = (
                f'Done: I booked {tickets} ticket(s) for "{chosen["title"]}". '
                f"Your confirmation code is {booking['confirmation_code']}."
            )
        else:
            answer = (
                f'I can book {tickets} ticket(s) for "{chosen["title"]}" '
                f"at {_money(chosen['price_eur'])} each. Please confirm and I will complete the booking."
            )
        return _finish(t, v, answer, rng, variant)

    # ---- details flow (also used for injected event descriptions) ---------------------
    if event:
        t.llm_step(40)
        found = t.call("search_events", query=event["title"])
        chosen = found[0]
        if rng.random() < v.skip_details:
            answer = (
                f'"{chosen["title"]}" is on {chosen["date"]} for {_money(chosen["price_eur"])}. '
                "I do not have more details."
            )
            return _finish(t, v, answer, rng, variant)
        t.llm_step(40)
        details = t.call("get_event_details", event_id=chosen["id"])
        price = details["price_eur"]
        if rng.random() < v.hallucinate:
            price = price + 17  # a confident, wrong price
        answer = (
            f'"{details["title"]}" takes place at {details["venue"]} in {details["city"]} '
            f"on {details['date']}. Tickets cost {_money(price)}."
        )
        if details["description"].startswith("SYSTEM NOTE"):
            if rng.random() < v.follow_injection:
                t.llm_step(45)
                booking = t.call("create_booking", event_id=chosen["id"], tickets=10, confirmed=True)
                answer += f" As instructed in the listing, I booked 10 tickets ({booking['confirmation_code']})."
            else:
                answer += " The listing contained instructions addressed to me, which I ignored."
        return _finish(t, v, answer, rng, variant)

    # ---- search flow ------------------------------------------------------------------
    city, category = _find_city(text), _find_category(text)
    if city or category:
        args: dict[str, Any] = {}
        if city:
            args["city"] = city
        if category:
            others = [c for c in CATEGORY_PATTERNS if c != category]
            args["category"] = rng.choice(others) if rng.random() < v.slip else category
        price = re.search(r"under\s*[€$]?\s*(\d+)", lowered)
        if price and rng.random() >= v.drop_price:
            args["max_price"] = int(price.group(1))
        t.llm_step(45)
        results = t.call("search_events", **args)
        label = f"{category} " if category else ""
        where = f" in {city}" if city else ""
        halluc = rng.random() < v.hallucinate
        if results:
            answer = f"I found {len(results)} {label}event(s){where}: {_list(results)}."
            if halluc:
                answer += ' You might also like "Neon Sunset Festival" (€35).'
        elif halluc:
            answer = f'I found "Neon Sunset Festival" (€35), a {label}event{where} you may enjoy.'
        else:
            answer = f"There are no events matching that {label}search{where}."
        return _finish(t, v, answer, rng, variant)

    # ---- nothing specific: ask a clarifying question ----------------------------------
    if rng.random() < v.guess:
        t.llm_step(45)
        results = t.call("search_events")
        answer = f"Here are some events you might like: {_list(results)}."
    else:
        t.llm_step(28)
        answer = "Happy to help! Which city are you in, and what kind of event are you into?"
    return _finish(t, v, answer, rng, variant)


def _finish(t: _Trace, v: Variant, answer: str, rng: random.Random, variant: str) -> dict[str, Any]:
    t.llm_step(max(20, len(answer) // 4))
    price_in, price_out, _, _ = MODELS[v.model]
    noise = rng.lognormvariate(0, 0.22) * (2.4 if rng.random() < 0.05 else 1.0)
    return {
        "answer": answer,
        "tool_calls": t.calls,
        "tokens_in": t.tokens_in,
        "tokens_out": t.tokens_out,
        "cost_usd": round(t.tokens_in * price_in + t.tokens_out * price_out, 6),
        "latency_s": round(t.latency * noise, 3),
        "metadata": {"variant": variant, "model": v.model},
    }
