"""SQLite run store. One row per run; the full traces live in a JSON payload column."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from .models import RunListItem, RunResult, RunSummary

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id           TEXT PRIMARY KEY,
    suite        TEXT NOT NULL,
    label        TEXT NOT NULL DEFAULT '',
    created_at   TEXT NOT NULL,
    dataset_hash TEXT NOT NULL DEFAULT '',
    git_sha      TEXT,
    params       TEXT NOT NULL DEFAULT '{}',
    repeats      INTEGER NOT NULL DEFAULT 1,
    is_baseline  INTEGER NOT NULL DEFAULT 0,
    summary      TEXT NOT NULL,
    payload      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_runs_suite_created ON runs (suite, created_at DESC);
"""


class RunNotFound(LookupError):
    pass


class Store:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as conn:
            conn.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        return conn

    def save(self, run: RunResult) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "INSERT OR REPLACE INTO runs (id, suite, label, created_at, dataset_hash, git_sha,"
                " params, repeats, is_baseline, summary, payload) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    run.id,
                    run.suite,
                    run.label,
                    run.created_at,
                    run.dataset_hash,
                    run.git_sha,
                    json.dumps(run.params),
                    run.repeats,
                    int(run.is_baseline),
                    run.summary.model_dump_json(),
                    run.model_dump_json(),
                ),
            )

    def get(self, run_id: str) -> RunResult:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT payload, is_baseline FROM runs WHERE id = ?", (run_id,)
            ).fetchone()
        if row is None:
            raise RunNotFound(f"Run '{run_id}' not found")
        run = RunResult.model_validate_json(row["payload"])
        run.is_baseline = bool(row["is_baseline"])
        return run

    def list(self, suite: str | None = None, limit: int = 200) -> list[RunListItem]:
        sql = (
            "SELECT id, suite, label, created_at, dataset_hash, git_sha, params, repeats,"
            " is_baseline, summary FROM runs"
        )
        args: list[object] = []
        if suite:
            sql += " WHERE suite = ?"
            args.append(suite)
        sql += " ORDER BY created_at DESC, id DESC LIMIT ?"
        args.append(limit)
        with closing(self._connect()) as conn:
            rows = conn.execute(sql, args).fetchall()
        return [
            RunListItem(
                id=r["id"],
                suite=r["suite"],
                label=r["label"],
                created_at=r["created_at"],
                dataset_hash=r["dataset_hash"],
                git_sha=r["git_sha"],
                params=json.loads(r["params"]),
                repeats=r["repeats"],
                is_baseline=bool(r["is_baseline"]),
                summary=RunSummary.model_validate_json(r["summary"]),
            )
            for r in rows
        ]

    def set_baseline(self, run_id: str) -> RunResult:
        run = self.get(run_id)
        with closing(self._connect()) as conn, conn:
            conn.execute("UPDATE runs SET is_baseline = 0 WHERE suite = ?", (run.suite,))
            conn.execute("UPDATE runs SET is_baseline = 1 WHERE id = ?", (run_id,))
        run.is_baseline = True
        return run

    def baseline(self, suite: str) -> RunResult | None:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT id FROM runs WHERE suite = ? AND is_baseline = 1"
                " ORDER BY created_at DESC LIMIT 1",
                (suite,),
            ).fetchone()
        return self.get(row["id"]) if row else None

    def latest(self, suite: str | None = None, exclude_id: str | None = None) -> RunResult | None:
        sql = "SELECT id FROM runs"
        clauses: list[str] = []
        args: list[object] = []
        if suite:
            clauses.append("suite = ?")
            args.append(suite)
        if exclude_id:
            clauses.append("id != ?")
            args.append(exclude_id)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY created_at DESC, id DESC LIMIT 1"
        with closing(self._connect()) as conn:
            row = conn.execute(sql, args).fetchone()
        return self.get(row["id"]) if row else None

    def delete(self, run_id: str) -> None:
        with closing(self._connect()) as conn, conn:
            cur = conn.execute("DELETE FROM runs WHERE id = ?", (run_id,))
        if cur.rowcount == 0:
            raise RunNotFound(f"Run '{run_id}' not found")

    def seed_from_dir(self, directory: Path) -> int:
        """Import every exported run JSON in ``directory`` that is not stored yet.

        Used by the read-only demo: the runs ship with the repository and are loaded into a
        scratch database on start-up. Returns how many runs were imported.
        """
        imported = 0
        for path in sorted(Path(directory).glob("*.json")):
            run = RunResult.model_validate_json(path.read_text(encoding="utf-8"))
            try:
                self.get(run.id)
                continue
            except RunNotFound:
                pass
            self.save(run)
            if run.is_baseline:
                self.set_baseline(run.id)
            imported += 1
        return imported

    def resolve(self, ref: str, suite: str | None = None) -> RunResult:
        """Find a run from ``latest``, ``baseline``, a run id, or a path to an exported JSON."""
        if ref == "latest":
            run = self.latest(suite)
            if run is None:
                raise RunNotFound("No runs stored yet. Run `mizan run` first.")
            return run
        if ref == "baseline":
            if suite is None:
                raise RunNotFound("A suite is needed to look up its baseline")
            run = self.baseline(suite)
            if run is None:
                raise RunNotFound(
                    f"No baseline set for suite '{suite}'. Run `mizan run --save-baseline` "
                    "on your main branch, or `mizan baseline <run-id>`."
                )
            return run
        path = Path(ref)
        if path.suffix == ".json" and path.exists():
            return RunResult.model_validate_json(path.read_text(encoding="utf-8"))
        return self.get(ref)
