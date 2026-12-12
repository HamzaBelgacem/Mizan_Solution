"""The deployment files are part of the product: keep them consistent with the app."""

import yaml

from .conftest import REPO


def test_render_blueprint_never_contains_the_password():
    spec = yaml.safe_load((REPO / "render.yaml").read_text(encoding="utf-8"))
    (service,) = spec["services"]
    assert service["runtime"] == "docker" and service["plan"] == "free"
    assert service["healthCheckPath"] == "/api/health"
    env = {e["key"]: e for e in service["envVars"]}
    assert env["MIZAN_PASSWORD"].get("sync") is False and "value" not in env["MIZAN_PASSWORD"]
    assert env["MIZAN_SECRET_KEY"].get("generateValue") is True
    assert env["PORT"]["value"] == "10000"


def test_dockerfile_serves_publicly_only_through_the_guarded_command():
    text = (REPO / "Dockerfile").read_text(encoding="utf-8")
    assert 'CMD ["mizan", "serve", "--host", "0.0.0.0"]' in text
    assert "USER mizan" in text  # never run as root
    body = text.split("FROM", 1)[1]  # past the header comment, which shows how to pass a password
    assert "MIZAN_PASSWORD=" not in body  # the image never bakes in a password
    for env in ("MIZAN_CONFIG", "MIZAN_SEED_DIR", "MIZAN_STORE", "FORWARDED_ALLOW_IPS", "PORT=10000"):
        assert env in text


def test_dockerignore_keeps_the_built_dashboard_and_drops_local_state():
    lines = (REPO / ".dockerignore").read_text(encoding="utf-8").split()
    assert "src" not in lines and "src/mizan/web" not in lines  # the dashboard must reach the image
    assert "**/.mizan" in lines and ".venv" in lines
