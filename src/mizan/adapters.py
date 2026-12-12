"""Adapters turn "the agent under test" into a uniform async callable.

The MVP ships one adapter: a Python callable named by ``module:function``. The function
may be sync or async, may take the whole ``Case`` (parameter named ``case``) or just the
input string, and receives ``attempt`` (0-based repeat index) if it declares that parameter.
It may return an ``AgentOutput``, a dict with the same fields, or a plain string.
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib
import importlib.util
import inspect
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .config import TargetConfig
from .models import AgentOutput, Case


class TargetError(ValueError):
    pass


def load_callable(entrypoint: str, base_dir: Path) -> Callable[..., Any]:
    if ":" not in entrypoint:
        raise TargetError(f"entrypoint '{entrypoint}' must look like 'module:function'")
    module_name, func_name = entrypoint.split(":", 1)
    base = str(base_dir)
    if base not in sys.path:
        sys.path.insert(0, base)

    file_path = base_dir / (module_name.replace(".", "/") + ".py")
    if file_path.exists():
        # Load by path under a unique name so several example directories can each have
        # their own ``agent.py`` without clashing in sys.modules.
        unique = "mizan_target_" + hashlib.sha1(str(file_path).encode()).hexdigest()[:10]
        module = sys.modules.get(unique)
        if module is None:
            spec = importlib.util.spec_from_file_location(unique, file_path)
            if spec is None or spec.loader is None:
                raise TargetError(f"cannot load {file_path}")
            module = importlib.util.module_from_spec(spec)
            sys.modules[unique] = module
            spec.loader.exec_module(module)
    else:
        try:
            module = importlib.import_module(module_name)
        except ImportError as exc:
            raise TargetError(f"cannot import '{module_name}': {exc}") from exc

    fn = getattr(module, func_name, None)
    if fn is None or not callable(fn):
        raise TargetError(f"'{func_name}' not found in module '{module_name}'")
    return fn


class PythonAdapter:
    def __init__(self, fn: Callable[..., Any], kwargs: dict[str, Any]) -> None:
        self.fn = fn
        self.kwargs = dict(kwargs)
        sig = inspect.signature(fn)
        params = sig.parameters
        self._var_kw = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
        self._takes_case = "case" in params
        self._takes_attempt = "attempt" in params or self._var_kw
        unknown = [k for k in self.kwargs if k not in params and not self._var_kw]
        if unknown:
            accepted = [p for p in params if p not in {"case", "attempt"}]
            raise TargetError(
                f"target does not accept parameter(s) {unknown}. "
                f"The function accepts: {accepted or 'no extra parameters'}"
            )
        self._is_async = inspect.iscoroutinefunction(fn)

    async def __call__(self, case: Case, attempt: int) -> AgentOutput:
        kwargs = dict(self.kwargs)
        if self._takes_attempt:
            kwargs["attempt"] = attempt
        arg: Any = case if self._takes_case else case.input
        if self._takes_case:
            kwargs["case"] = arg
            call = lambda: self.fn(**kwargs)  # noqa: E731
        else:
            call = lambda: self.fn(arg, **kwargs)  # noqa: E731
        raw = await call() if self._is_async else await asyncio.to_thread(call)
        return normalise_output(raw)


def normalise_output(raw: Any) -> AgentOutput:
    if isinstance(raw, AgentOutput):
        return raw
    if isinstance(raw, str):
        return AgentOutput(answer=raw)
    if isinstance(raw, dict):
        return AgentOutput.model_validate(raw)
    raise TargetError(
        f"target returned {type(raw).__name__}; expected AgentOutput, dict or str"
    )


def build_adapter(cfg: TargetConfig, base_dir: Path, params: dict[str, Any]) -> PythonAdapter:
    if cfg.type != "python":
        raise TargetError(f"Unsupported target type '{cfg.type}'. The MVP supports 'python'.")
    fn = load_callable(cfg.entrypoint, base_dir)
    return PythonAdapter(fn, {**cfg.kwargs, **params})
