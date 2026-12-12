"""FastAPI server: a JSON API over the run store, background jobs, and the built dashboard.

The server binds to localhost by default because triggering a run executes the configured
target (your own code) on this machine.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__
from .auth import COOKIE_NAME, AuthConfig, LoginLimiter, make_token, verify_token
from .config import Config, load_config
from .gate import GateError, compare_runs
from .models import Comparison, RunListItem, RunResult
from .runner import run_suite
from .store import RunNotFound, Store

WEB_DIR = Path(__file__).parent / "web"
READ_ONLY_MESSAGE = (
    "This is a read-only demo: running suites, deleting runs and changing the baseline are disabled. "
    "Install Mizan locally to run your own."
)
MAX_ACTIVE_JOBS = 2  # runs execute your target code and cost money; do not let them pile up
FAIL_DELAY_S = 0.5  # pause after a wrong password, to slow guessing down
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
PUBLIC_API_PATHS = {"/api/health", "/api/auth/login", "/api/auth/logout", "/api/auth/me"}


class JobRequest(BaseModel):
    suite: str | None = None
    preset: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    label: str = ""
    save_baseline: bool = False
    repeats: int | None = Field(default=None, ge=1, le=20)


class LoginRequest(BaseModel):
    username: str = Field(max_length=200)
    password: str = Field(max_length=500)


class JobStatus(BaseModel):
    id: str
    status: str  # queued | running | done | error
    suite: str
    label: str
    done: int = 0
    total: int = 0
    run_id: str | None = None
    error: str | None = None


class CompareResponse(BaseModel):
    comparison: Comparison
    base: RunListItem | None
    head: RunListItem


def _list_item(run: RunResult) -> RunListItem:
    return RunListItem(
        id=run.id,
        suite=run.suite,
        label=run.label,
        created_at=run.created_at,
        dataset_hash=run.dataset_hash,
        git_sha=run.git_sha,
        params=run.params,
        repeats=run.repeats,
        is_baseline=run.is_baseline,
        summary=run.summary,
    )


def create_app(
    config_path: str | Path,
    *,
    read_only: bool = False,
    store_path: str | Path | None = None,
    seed_dir: str | Path | None = None,
    auth: AuthConfig | None = None,
) -> FastAPI:
    """Build the API and dashboard.

    ``read_only`` disables every endpoint that changes anything (start a run, delete, set the
    baseline), which is what makes it safe to put on a public URL. ``store_path`` overrides the
    configured database, and ``seed_dir`` loads exported runs into it on start-up; together they
    let a read-only host with a scratch disk (for example Vercel) show pre-recorded runs.

    With ``auth`` set, every ``/api`` endpoint except the health check and the login calls needs
    a valid session cookie, state-changing requests must come from the same origin, and the
    interactive API docs are switched off.
    """
    config_path = Path(config_path).resolve()
    cfg0 = load_config(config_path)  # fail fast on a broken config
    store = Store(Path(store_path) if store_path else cfg0.store_path)
    if seed_dir:
        store.seed_from_dir(Path(seed_dir))
    jobs: dict[str, JobStatus] = {}
    tasks: set[asyncio.Task[None]] = set()

    limiter = LoginLimiter()
    docs_on = auth is None
    app = FastAPI(
        title="Mizan",
        version=__version__,
        docs_url="/docs" if docs_on else None,
        redoc_url="/redoc" if docs_on else None,
        openapi_url="/openapi.json" if docs_on else None,
    )

    if auth is not None:

        def same_origin(request: Request) -> bool:
            origin = request.headers.get("origin")
            if origin is None:  # not a browser cross-site request; the cookie check still applies
                return True
            return urlsplit(origin).netloc == request.headers.get("host", "")

        @app.middleware("http")
        async def guard(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
            path = request.url.path
            response: Response | None = None
            if path.startswith("/api/"):
                if request.method not in SAFE_METHODS and not same_origin(request):
                    response = JSONResponse({"detail": "Cross-origin request refused"}, status_code=403)
                elif path not in PUBLIC_API_PATHS and not verify_token(auth, request.cookies.get(COOKIE_NAME)):
                    response = JSONResponse({"detail": "Not authenticated"}, status_code=401)
            if response is None:
                response = await call_next(request)
            response.headers.setdefault("X-Content-Type-Options", "nosniff")
            response.headers.setdefault("X-Frame-Options", "DENY")
            response.headers.setdefault("Referrer-Policy", "same-origin")
            if path.startswith("/api/"):
                response.headers.setdefault("Cache-Control", "no-store")
            return response

    def fresh_config() -> Config:
        return load_config(config_path)

    def deny_if_read_only() -> None:
        if read_only:
            raise HTTPException(403, READ_ONLY_MESSAGE)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/api/auth/me")
    def auth_me(request: Request) -> dict[str, Any]:
        if auth is None:
            return {"auth_required": False, "authenticated": True, "username": None}
        user = verify_token(auth, request.cookies.get(COOKIE_NAME))
        return {"auth_required": True, "authenticated": user is not None, "username": user}

    @app.post("/api/auth/login")
    async def auth_login(body: LoginRequest, request: Request, response: Response) -> dict[str, Any]:
        if auth is None:
            return {"auth_required": False, "authenticated": True, "username": None}
        client = request.client.host if request.client else "unknown"
        if limiter.blocked(client):
            raise HTTPException(429, "Too many failed attempts. Wait a few minutes and try again.")
        if not auth.check_credentials(body.username.strip(), body.password):
            limiter.record_failure(client)
            await asyncio.sleep(FAIL_DELAY_S)
            raise HTTPException(401, "Incorrect username or password.")
        limiter.reset(client)
        response.set_cookie(
            COOKIE_NAME,
            make_token(auth),
            max_age=int(auth.session_hours * 3600),
            httponly=True,
            samesite="lax",
            secure=request.url.scheme == "https",
            path="/",
        )
        return {"auth_required": True, "authenticated": True, "username": auth.username}

    @app.post("/api/auth/logout")
    def auth_logout(response: Response) -> dict[str, bool]:
        response.delete_cookie(COOKIE_NAME, path="/")
        return {"authenticated": False}

    @app.get("/api/config")
    def get_config() -> dict[str, Any]:
        cfg = fresh_config()
        return {
            "version": __version__,
            "read_only": read_only,
            "auth_required": auth is not None,
            "config_path": config_path.name if (read_only or auth) else str(config_path),
            "target": {"entrypoint": cfg.target.entrypoint, "kwargs": cfg.target.kwargs},
            "suites": [
                {
                    "name": name,
                    "description": s.description,
                    "dataset": s.dataset,
                    "repeats": s.repeats,
                    "max_spend_usd": s.max_spend_usd,
                    "scorers": [sc.name for sc in s.scorers],
                    "gate": s.gate.model_dump(),
                }
                for name, s in cfg.suites.items()
            ],
            "presets": [p.model_dump() for p in cfg.presets],
        }

    @app.get("/api/runs", response_model=list[RunListItem])
    def list_runs(suite: str | None = None, limit: int = Query(200, le=500)) -> list[RunListItem]:
        return store.list(suite, limit)

    @app.get("/api/runs/{run_id}", response_model=RunResult)
    def get_run(run_id: str) -> RunResult:
        try:
            return store.get(run_id)
        except RunNotFound as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.delete("/api/runs/{run_id}")
    def delete_run(run_id: str) -> dict[str, str]:
        deny_if_read_only()
        try:
            store.delete(run_id)
        except RunNotFound as exc:
            raise HTTPException(404, str(exc)) from exc
        return {"deleted": run_id}

    @app.post("/api/runs/{run_id}/baseline", response_model=RunListItem)
    def set_baseline(run_id: str) -> RunListItem:
        deny_if_read_only()
        try:
            return _list_item(store.set_baseline(run_id))
        except RunNotFound as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.get("/api/compare", response_model=CompareResponse)
    def compare(head: str, base: str = "baseline", suite: str | None = None) -> CompareResponse:
        cfg = fresh_config()
        try:
            head_run = store.resolve(head, suite)
            base_run = None if base == "none" else store.resolve(base, head_run.suite)
            _, suite_cfg = cfg.suite(head_run.suite)
            comparison = compare_runs(base_run, head_run, suite_cfg.gate)
        except RunNotFound as exc:
            raise HTTPException(404, str(exc)) from exc
        except (GateError, KeyError) as exc:
            raise HTTPException(422, str(exc.args[0] if exc.args else exc)) from exc
        return CompareResponse(
            comparison=comparison,
            base=_list_item(base_run) if base_run else None,
            head=_list_item(head_run),
        )

    async def _execute(job: JobStatus, req: JobRequest) -> None:
        job.status = "running"
        try:
            cfg = fresh_config()
            params = dict(req.params)
            if req.preset:
                preset = next((p for p in cfg.presets if p.name == req.preset), None)
                if preset is None:
                    raise KeyError(f"Unknown preset '{req.preset}'")
                params = {**preset.params, **params}
                job.label = job.label or preset.name

            def progress(done: int, total: int) -> None:
                job.done, job.total = done, total

            run = await run_suite(
                cfg, job.suite, params=params, label=job.label, repeats=req.repeats, progress=progress
            )
            store.save(run)
            if req.save_baseline:
                store.set_baseline(run.id)
            job.run_id = run.id
            job.status = "done"
        except Exception as exc:  # noqa: BLE001 - report any failure to the UI
            job.status = "error"
            job.error = f"{type(exc).__name__}: {exc.args[0] if exc.args else exc}"

    @app.post("/api/jobs", response_model=JobStatus, status_code=202)
    async def start_job(req: JobRequest) -> JobStatus:
        deny_if_read_only()
        if sum(j.status in ("queued", "running") for j in jobs.values()) >= MAX_ACTIVE_JOBS:
            raise HTTPException(429, f"{MAX_ACTIVE_JOBS} runs are already in progress. Wait for one to finish.")
        cfg = fresh_config()
        try:
            suite_name, _ = cfg.suite(req.suite)
        except KeyError as exc:
            raise HTTPException(422, str(exc.args[0])) from exc
        job = JobStatus(id=uuid.uuid4().hex[:10], status="queued", suite=suite_name, label=req.label)
        jobs[job.id] = job
        task = asyncio.create_task(_execute(job, req))
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        return job

    @app.get("/api/jobs/{job_id}", response_model=JobStatus)
    def get_job(job_id: str) -> JobStatus:
        if job_id not in jobs:
            raise HTTPException(404, f"Job '{job_id}' not found")
        return jobs[job_id]

    # ---- the built dashboard (single-page app) --------------------------------------
    if (WEB_DIR / "index.html").exists():
        if (WEB_DIR / "assets").exists():
            app.mount("/assets", StaticFiles(directory=WEB_DIR / "assets"), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa(full_path: str) -> FileResponse:
            if full_path.startswith("api/"):
                raise HTTPException(404, "Not found")
            candidate = (WEB_DIR / full_path).resolve()
            if full_path and candidate.is_file() and WEB_DIR.resolve() in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(WEB_DIR / "index.html")

    return app
