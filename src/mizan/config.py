"""Configuration models and loader for ``mizan.yaml``."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, model_validator


class TargetConfig(BaseModel):
    type: str = "python"
    entrypoint: str
    kwargs: dict[str, Any] = Field(default_factory=dict)
    timeout_s: float = 60.0


class JudgeConfig(BaseModel):
    type: str = "heuristic"  # "heuristic" (offline) or "openai_compatible"
    base_url: str | None = None
    model: str | None = None
    api_key_env: str = "MIZAN_JUDGE_API_KEY"


class ScorerConfig(BaseModel):
    name: str
    pass_threshold: float | None = None
    rubric: str | None = None
    judge: JudgeConfig = Field(default_factory=JudgeConfig)

    @model_validator(mode="before")
    @classmethod
    def _allow_bare_string(cls, value: Any) -> Any:
        if isinstance(value, str):
            return {"name": value}
        return value


class RelativeRule(BaseModel):
    max_drop: float | None = None  # for higher-is-better metrics
    max_increase: float | None = None  # for lower-is-better metrics


class AbsoluteRule(BaseModel):
    min: float | None = None
    max: float | None = None


class GateConfig(BaseModel):
    relative: dict[str, RelativeRule] = Field(default_factory=dict)
    absolute: dict[str, AbsoluteRule] = Field(default_factory=dict)
    budget: dict[str, float] = Field(default_factory=dict)
    critical_tag: str | None = "critical"
    confidence: float = 0.95
    bootstrap_samples: int = 1000
    seed: int = 7


class SuiteConfig(BaseModel):
    dataset: str
    description: str = ""
    repeats: int = 3
    concurrency: int = 8
    max_spend_usd: float | None = None
    scorers: list[ScorerConfig]
    gate: GateConfig = Field(default_factory=GateConfig)


class PresetConfig(BaseModel):
    """A named set of parameters the dashboard offers as a one-click run."""

    name: str
    description: str = ""
    params: dict[str, Any] = Field(default_factory=dict)


class StoreConfig(BaseModel):
    path: str = ".mizan/mizan.db"


class Config(BaseModel):
    version: int = 1
    target: TargetConfig
    suites: dict[str, SuiteConfig]
    default_suite: str | None = None
    presets: list[PresetConfig] = Field(default_factory=list)
    store: StoreConfig = Field(default_factory=StoreConfig)
    # Filled in by load_config; not part of the YAML.
    base_dir: Path = Field(default=Path("."), exclude=True)
    raw_hash: str = Field(default="", exclude=True)

    def suite(self, name: str | None) -> tuple[str, SuiteConfig]:
        if name is None and self.default_suite:
            name = self.default_suite
        if name is None:
            if len(self.suites) != 1:
                names = ", ".join(self.suites)
                raise KeyError(f"Several suites are defined ({names}); choose one with --suite.")
            name = next(iter(self.suites))
        if name not in self.suites:
            raise KeyError(f"Unknown suite '{name}'. Available: {', '.join(self.suites)}")
        return name, self.suites[name]

    def resolve(self, relative: str) -> Path:
        p = Path(relative)
        return p if p.is_absolute() else (self.base_dir / p).resolve()

    @property
    def store_path(self) -> Path:
        return self.resolve(self.store.path)


def load_config(path: str | Path) -> Config:
    path = Path(path).resolve()
    text = path.read_text(encoding="utf-8")
    data = yaml.safe_load(text) or {}
    cfg = Config.model_validate(data)
    cfg.base_dir = path.parent
    cfg.raw_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
    return cfg


def parse_params(pairs: list[str]) -> dict[str, Any]:
    """Turn ``["variant=cheap_model", "temperature=0.2"]`` into a dict with light typing."""
    out: dict[str, Any] = {}
    for pair in pairs:
        if "=" not in pair:
            raise ValueError(f"Parameter '{pair}' must look like key=value")
        key, raw = pair.split("=", 1)
        out[key.strip()] = yaml.safe_load(raw)
    return out
