"""Single-user login for hosted deployments.

Design, kept deliberately small:

* One account, configured with environment variables (``MIZAN_USERNAME``, ``MIZAN_PASSWORD``).
  Secrets never live in the repository or in a config file.
* After a correct login the server sets a signed, expiring session cookie (HMAC-SHA256, no
  extra dependencies). The cookie is ``HttpOnly`` and ``SameSite=Lax`` so scripts cannot read it
  and other sites cannot make the browser send it on a cross-site POST or DELETE.
* Failed logins are rate limited per client address and overall.

Auth is off unless ``MIZAN_PASSWORD`` is set, so local use stays friction-free. ``mizan serve``
refuses to listen on a non-loopback address without either a password or ``--read-only``.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field

COOKIE_NAME = "mizan_session"
MIN_PASSWORD_LENGTH = 8


class AuthConfigError(ValueError):
    """The login settings are unusable (for example, a password that is too short)."""


@dataclass(frozen=True)
class AuthConfig:
    username: str
    password: str
    secret: str = field(repr=False, default="")
    session_hours: float = 12.0

    def __post_init__(self) -> None:
        if len(self.password) < MIN_PASSWORD_LENGTH:
            raise AuthConfigError(
                f"MIZAN_PASSWORD must be at least {MIN_PASSWORD_LENGTH} characters long."
            )
        if not self.username:
            raise AuthConfigError("MIZAN_USERNAME must not be empty.")
        if not self.secret:
            # A random key per process: sessions end when the server restarts. Set
            # MIZAN_SECRET_KEY to keep them across restarts.
            object.__setattr__(self, "secret", secrets.token_hex(32))

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> AuthConfig | None:
        """Build the config from environment variables, or ``None`` when no password is set."""
        password = env.get("MIZAN_PASSWORD", "")
        if not password:
            return None
        return cls(
            username=env.get("MIZAN_USERNAME", "admin").strip(),
            password=password,
            secret=env.get("MIZAN_SECRET_KEY", ""),
        )

    def check_credentials(self, username: str, password: str) -> bool:
        """Constant-time comparison of both fields, so timing does not reveal which one failed."""
        user_ok = hmac.compare_digest(username.encode(), self.username.encode())
        pass_ok = hmac.compare_digest(password.encode(), self.password.encode())
        return user_ok and pass_ok


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(secret: str, payload: str) -> str:
    return _b64(hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest())


def make_token(cfg: AuthConfig, now: float | None = None) -> str:
    """A signed session token: ``<payload>.<signature>`` with the user and an expiry time."""
    issued = time.time() if now is None else now
    body = _b64(json.dumps({"u": cfg.username, "exp": issued + cfg.session_hours * 3600}).encode())
    return f"{body}.{_sign(cfg.secret, body)}"


def verify_token(cfg: AuthConfig, token: str | None, now: float | None = None) -> str | None:
    """Return the username if the token is authentic and unexpired, otherwise ``None``."""
    if not token or token.count(".") != 1:
        return None
    body, signature = token.split(".")
    if not hmac.compare_digest(signature, _sign(cfg.secret, body)):
        return None
    try:
        data = json.loads(_unb64(body))
        user, expires = str(data["u"]), float(data["exp"])
    except (ValueError, KeyError, TypeError):
        return None
    current = time.time() if now is None else now
    if current >= expires or user != cfg.username:
        return None
    return user


class LoginLimiter:
    """Sliding-window limit on failed logins: per client address and across all clients."""

    def __init__(self, per_client: int = 5, overall: int = 30, window_s: float = 600.0) -> None:
        self.per_client = per_client
        self.overall = overall
        self.window_s = window_s
        self._by_client: dict[str, deque[float]] = {}
        self._all: deque[float] = deque()

    def _prune(self, q: deque[float], now: float) -> None:
        while q and now - q[0] > self.window_s:
            q.popleft()

    def blocked(self, client: str, now: float | None = None) -> bool:
        current = time.monotonic() if now is None else now
        self._prune(self._all, current)
        mine = self._by_client.get(client)
        if mine is not None:
            self._prune(mine, current)
        return len(self._all) >= self.overall or (mine is not None and len(mine) >= self.per_client)

    def record_failure(self, client: str, now: float | None = None) -> None:
        current = time.monotonic() if now is None else now
        self._all.append(current)
        self._by_client.setdefault(client, deque()).append(current)

    def reset(self, client: str) -> None:
        self._by_client.pop(client, None)
