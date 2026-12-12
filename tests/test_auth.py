"""Login for hosted deployments: tokens, the API guard, and the safe defaults of `mizan serve`."""

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from mizan import server
from mizan.auth import (
    COOKIE_NAME,
    AuthConfig,
    AuthConfigError,
    LoginLimiter,
    make_token,
    verify_token,
)
from mizan.cli import app as cli_app
from mizan.server import create_app

PASSWORD = "correct horse battery"
GOOD = {"username": "admin", "password": PASSWORD}


@pytest.fixture(autouse=True)
def fast_failures(monkeypatch):
    monkeypatch.setattr(server, "FAIL_DELAY_S", 0)


@pytest.fixture
def cfg():
    return AuthConfig(username="admin", password=PASSWORD, secret="test-secret")


@pytest.fixture
def client(example_config, cfg):
    with TestClient(create_app(example_config, auth=cfg), base_url="https://mizan.example") as c:
        yield c


# ---- tokens ------------------------------------------------------------------------------------


def test_token_round_trip_and_expiry(cfg):
    token = make_token(cfg, now=1000)
    assert verify_token(cfg, token, now=1000 + 60) == "admin"
    assert verify_token(cfg, token, now=1000 + cfg.session_hours * 3600 + 1) is None


def test_tampered_or_foreign_tokens_are_rejected(cfg):
    token = make_token(cfg)
    body, sig = token.split(".")
    assert verify_token(cfg, f"{body}.{sig[:-2]}xx") is None
    assert verify_token(cfg, f"{body}x.{sig}") is None
    assert verify_token(cfg, None) is None and verify_token(cfg, "") is None
    assert verify_token(cfg, "not-a-token") is None
    other = AuthConfig(username="admin", password=PASSWORD, secret="another-secret")
    assert verify_token(other, token) is None  # signed with a different key


def test_credentials_check(cfg):
    assert cfg.check_credentials("admin", PASSWORD)
    assert not cfg.check_credentials("admin", "wrong")
    assert not cfg.check_credentials("root", PASSWORD)


def test_config_from_env_validates():
    assert AuthConfig.from_env({}) is None
    assert AuthConfig.from_env({"MIZAN_PASSWORD": ""}) is None
    cfg = AuthConfig.from_env({"MIZAN_PASSWORD": PASSWORD, "MIZAN_USERNAME": "hamza"})
    assert cfg is not None and cfg.username == "hamza" and len(cfg.secret) >= 32
    assert AuthConfig.from_env({"MIZAN_PASSWORD": PASSWORD}).username == "admin"
    with pytest.raises(AuthConfigError, match="at least 8"):
        AuthConfig.from_env({"MIZAN_PASSWORD": "short"})
    assert "test-secret" not in repr(AuthConfig("a", PASSWORD, "test-secret"))


def test_limiter_blocks_and_expires():
    lim = LoginLimiter(per_client=3, overall=5, window_s=100)
    for _ in range(3):
        assert not lim.blocked("a", now=0)
        lim.record_failure("a", now=0)
    assert lim.blocked("a", now=1)
    assert not lim.blocked("b", now=1)  # another client is unaffected...
    lim.record_failure("b", now=1)
    lim.record_failure("b", now=1)
    assert lim.blocked("c", now=2)  # ...until the overall limit is reached
    assert not lim.blocked("a", now=500)  # the window slides
    lim.record_failure("d", now=500)
    lim.reset("d")
    assert not lim.blocked("d", now=500)


# ---- the API guard -----------------------------------------------------------------------------


def test_api_needs_a_session_but_health_and_shell_are_public(client):
    assert client.get("/api/health").status_code == 200
    for path in ("/api/config", "/api/runs", "/api/runs/x", "/api/jobs/x", "/api/compare?head=latest"):
        r = client.get(path)
        assert r.status_code == 401 and r.json() == {"detail": "Not authenticated"}, path
    assert client.post("/api/jobs", json={}).status_code == 401
    assert client.delete("/api/runs/x").status_code == 401
    assert client.get("/api/auth/me").json() == {"auth_required": True, "authenticated": False, "username": None}
    assert client.get("/").status_code == 200  # the login screen itself must load


def test_wrong_credentials_are_refused_without_saying_which_part(client):
    for body in (
        {"username": "admin", "password": "nope-nope-nope"},
        {"username": "someone", "password": PASSWORD},
    ):
        r = client.post("/api/auth/login", json=body)
        assert r.status_code == 401 and r.json()["detail"] == "Incorrect username or password."
    assert COOKIE_NAME not in client.cookies
    assert client.get("/api/runs").status_code == 401


def test_login_sets_a_hardened_cookie_and_unlocks_the_api(client):
    r = client.post("/api/auth/login", json=GOOD)
    assert r.status_code == 200 and r.json()["username"] == "admin"
    cookie = r.headers["set-cookie"].lower()
    assert f"{COOKIE_NAME}=" in cookie
    assert "httponly" in cookie and "samesite=lax" in cookie and "secure" in cookie
    assert "max-age=43200" in cookie

    assert client.get("/api/runs").status_code == 200
    assert client.get("/api/config").json()["auth_required"] is True
    assert client.get("/api/auth/me").json()["authenticated"] is True


def test_cookie_is_not_marked_secure_over_plain_http(example_config, cfg):
    with TestClient(create_app(example_config, auth=cfg), base_url="http://localhost") as c:
        r = c.post("/api/auth/login", json=GOOD)
        assert r.status_code == 200 and "secure" not in r.headers["set-cookie"].lower()


def test_logout_ends_the_session(client):
    client.post("/api/auth/login", json=GOOD)
    assert client.get("/api/runs").status_code == 200
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/runs").status_code == 401


def test_forged_and_expired_cookies_do_not_work(client, cfg):
    client.cookies.set(COOKIE_NAME, "forged.value")
    assert client.get("/api/runs").status_code == 401
    client.cookies.set(COOKIE_NAME, make_token(cfg, now=0))  # expired long ago
    assert client.get("/api/runs").status_code == 401


def test_cross_origin_writes_are_refused_even_with_a_valid_session(client):
    client.post("/api/auth/login", json=GOOD)
    evil = {"Origin": "https://evil.example"}
    assert client.delete("/api/runs/x", headers=evil).status_code == 403
    assert client.post("/api/jobs", json={}, headers=evil).status_code == 403
    same = {"Origin": "https://mizan.example"}
    assert client.delete("/api/runs/x", headers=same).status_code == 404  # allowed through, run is unknown


def test_repeated_failures_are_rate_limited_and_the_right_password_is_then_refused(client):
    for _ in range(5):
        assert client.post("/api/auth/login", json={"username": "admin", "password": "wrong-wrong"}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "admin", "password": "wrong-wrong"}).status_code == 429
    assert client.post("/api/auth/login", json=GOOD).status_code == 429


def test_api_docs_are_off_and_responses_carry_security_headers(client):
    assert client.get("/openapi.json").headers["content-type"].startswith("text/html")  # the SPA, not the schema
    r = client.get("/api/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["cache-control"] == "no-store"


def test_without_auth_nothing_changes(example_config):
    with TestClient(create_app(example_config)) as c:
        assert c.get("/api/runs").status_code == 200
        assert c.get("/api/auth/me").json() == {"auth_required": False, "authenticated": True, "username": None}
        assert c.get("/api/config").json()["auth_required"] is False
        assert c.get("/openapi.json").headers["content-type"] == "application/json"


def test_a_limited_number_of_runs_may_be_active_at_once(example_config, monkeypatch):
    import asyncio

    monkeypatch.setattr(server, "MAX_ACTIVE_JOBS", 1)

    async def slow(*args, **kwargs):
        await asyncio.sleep(30)

    monkeypatch.setattr(server, "run_suite", slow)
    with TestClient(create_app(example_config)) as c:
        assert c.post("/api/jobs", json={"suite": "smoke"}).status_code == 202
        second = c.post("/api/jobs", json={"suite": "smoke"})
        assert second.status_code == 429 and "in progress" in second.json()["detail"]


# ---- `mizan serve` defaults --------------------------------------------------------------------


runner = CliRunner()


def test_serve_refuses_a_public_address_without_protection(example_config, monkeypatch):
    monkeypatch.delenv("MIZAN_PASSWORD", raising=False)
    r = runner.invoke(cli_app, ["serve", "--config", str(example_config), "--host", "0.0.0.0"])
    assert r.exit_code == 2
    assert "MIZAN_PASSWORD" in r.output and "--read-only" in r.output


def test_serve_rejects_a_weak_password(example_config, monkeypatch):
    monkeypatch.setenv("MIZAN_PASSWORD", "short")
    r = runner.invoke(cli_app, ["serve", "--config", str(example_config), "--host", "0.0.0.0"])
    assert r.exit_code == 2 and "at least 8" in r.output


def test_serve_starts_on_a_public_address_when_protected(example_config, monkeypatch):
    started = {}
    monkeypatch.setenv("MIZAN_PASSWORD", PASSWORD)
    monkeypatch.setenv("PORT", "12345")
    monkeypatch.setattr("uvicorn.run", lambda application, **kw: started.update(app=application, **kw))
    r = runner.invoke(cli_app, ["serve", "--config", str(example_config), "--host", "0.0.0.0"])
    assert r.exit_code == 0, r.output
    assert started["host"] == "0.0.0.0" and started["port"] == 12345  # PORT is what Render provides
    assert "login required" in r.output
    with TestClient(started["app"]) as c:
        assert c.get("/api/runs").status_code == 401
