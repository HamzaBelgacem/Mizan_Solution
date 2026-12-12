"""Dataset loading. Datasets are JSONL files, one case per line, versioned in the repo."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .models import Case


class DatasetError(ValueError):
    pass


def load_dataset(path: Path) -> tuple[list[Case], str]:
    """Load cases and return them with a short content hash.

    The hash is stored with every run so two runs are only compared like for like.
    """
    if not path.exists():
        raise DatasetError(f"Dataset not found: {path}")
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()[:12]
    cases: list[Case] = []
    seen: set[str] = set()
    for lineno, line in enumerate(raw.decode("utf-8").splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            case = Case.model_validate(json.loads(line))
        except Exception as exc:  # noqa: BLE001 - surface any parse problem with its line
            raise DatasetError(f"{path.name}:{lineno}: {exc}") from exc
        if case.id in seen:
            raise DatasetError(f"{path.name}:{lineno}: duplicate case id '{case.id}'")
        seen.add(case.id)
        cases.append(case)
    if not cases:
        raise DatasetError(f"Dataset is empty: {path}")
    return cases, digest
