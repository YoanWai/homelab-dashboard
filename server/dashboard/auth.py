import asyncio
import base64
import hashlib
import hmac
import json
import logging
import secrets
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import jwt

from dashboard.settings import AuthSettings, CloudflareAccessSettings
from dashboard.storage import Store

SESSION_COOKIE = "homelab_dashboard_session"
SESSION_SECONDS = 30 * 86400
ACCESS_HEADER = "cf-access-jwt-assertion"
HOST_HEADER = "x-forwarded-host"
PROXY_HEADERS = frozenset({"cf-ray", "cf-connecting-ip", "cdn-loop", "forwarded", "via", "x-real-ip"})
OPEN_PATHS = frozenset({"/api/health", "/api/login", "/api/session"})
OPEN_PREFIX = "/ping/"
SAFE_METHODS = frozenset({"GET", "HEAD"})
JWKS_LIFESPAN_SECONDS = 6 * 3600
JWKS_TIMEOUT_SECONDS = 5
CLOCK_LEEWAY_SECONDS = 30
FREE_LOGIN_FAILURES = 5
MAX_LOGIN_WAIT_SECONDS = 60
FORGET_FAILURES_SECONDS = 900
MAX_PASSWORD_CHARS = 1024
SCRYPT = {"n": 2**15, "r": 8, "p": 1, "maxmem": 64 * 1024 * 1024}

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Viewer:
    name: str
    method: Literal["access", "password", "guest"]

    @property
    def signed_in(self) -> bool:
        return self.method != "guest"


GUEST = Viewer("guest", "guest")


class TooManyAttempts(Exception):
    def __init__(self, wait_seconds: float):
        self.wait_seconds = wait_seconds


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **SCRYPT)
    return f"scrypt${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def read_password_hash(path: Path) -> tuple[bytes, bytes]:
    parts = path.read_text().strip().split("$")
    if len(parts) != 3 or parts[0] != "scrypt":
        raise ValueError(f"{path} does not hold a hash from `python -m dashboard hash-password`")
    return base64.b64decode(parts[1], validate=True), base64.b64decode(parts[2], validate=True)


class AccessVerifier:
    def __init__(self, settings: CloudflareAccessSettings):
        self._issuer = f"https://{settings.team_domain}"
        self._audience = settings.audience
        self._emails = {email.lower() for email in settings.emails}
        self._keys = jwt.PyJWKClient(
            f"{self._issuer}/cdn-cgi/access/certs",
            lifespan=JWKS_LIFESPAN_SECONDS,
            timeout=JWKS_TIMEOUT_SECONDS,
            headers={"User-Agent": "homelab-dashboard"},
        )

    def viewer(self, token: str) -> Viewer | None:
        try:
            claims = jwt.decode(
                token,
                self._keys.get_signing_key_from_jwt(token),
                algorithms=["RS256"],
                audience=self._audience,
                issuer=self._issuer,
                leeway=CLOCK_LEEWAY_SECONDS,
                options={"require": ["exp", "iat", "aud", "iss", "email"]},
            )
        except jwt.PyJWTError as error:
            logger.warning("Cloudflare Access token refused: %s", type(error).__name__)
            return None
        email = claims["email"]
        if not isinstance(email, str) or email.lower() not in self._emails:
            logger.warning("Cloudflare Access token refused: email not on the list")
            return None
        return Viewer(email, "access")


class PasswordLogin:
    # shortcut: one wait for all callers, capped at 60 s, because no client address can be trusted without a known proxy.
    def __init__(self, hash_file: Path, store: Store):
        self._salt, self._digest = read_password_hash(hash_file)
        self._generation = hashlib.sha256(self._salt + self._digest).hexdigest()
        self._store = store
        self._lock = threading.Lock()
        self._failures = 0
        self._blocked_until = 0.0

    def login(self, password: str, now: float) -> str | None:
        with self._lock:
            if now < self._blocked_until:
                raise TooManyAttempts(self._blocked_until - now)
            if now - self._blocked_until > FORGET_FAILURES_SECONDS:
                self._failures = 0
            digest = hashlib.scrypt(password.encode(), salt=self._salt, **SCRYPT)
            if not hmac.compare_digest(digest, self._digest):
                self._failures += 1
                self._blocked_until = now
                if self._failures >= FREE_LOGIN_FAILURES:
                    exponent = min(self._failures - FREE_LOGIN_FAILURES, 10)
                    self._blocked_until = now + min(2**exponent, MAX_LOGIN_WAIT_SECONDS)
                logger.warning("wrong password, %d in a row", self._failures)
                return None
            self._failures = 0
        token = secrets.token_urlsafe(32)
        self._store.session_add(self._key(token), now + SESSION_SECONDS, now)
        return token

    def viewer(self, token: str, now: float) -> Viewer | None:
        return Viewer("owner", "password") if self._store.session_valid(self._key(token), now) else None

    def logout(self, token: str) -> None:
        self._store.session_remove(self._key(token))

    def _key(self, token: str) -> str:
        return hashlib.sha256(f"{self._generation}:{token}".encode()).hexdigest()


class Authenticator:
    def __init__(self, settings: AuthSettings | None, store: Store):
        self.configured = settings is not None
        self._guest_hosts = set(settings.guest_hosts) if settings else set()
        self._access = AccessVerifier(settings.cloudflare_access) if settings and settings.cloudflare_access else None
        self.password = PasswordLogin(settings.password_hash_file, store) if settings and settings.password_hash_file else None

    def viewer(self, headers: dict[str, str], now: float) -> Viewer | None:
        if not self.configured:
            return GUEST
        if self._access and (token := headers.get(ACCESS_HEADER)) and (viewer := self._access.viewer(token)):
            return viewer
        if self.password and (token := session_token(headers)) and (viewer := self.password.viewer(token, now)):
            return viewer
        is_proxied = not PROXY_HEADERS.isdisjoint(headers)
        return GUEST if headers.get(HOST_HEADER) in self._guest_hosts and not is_proxied else None


def session_token(headers: dict[str, str]) -> str | None:
    # http.cookies drops every cookie when one of them is malformed, and other apps on this host share the header.
    pairs = (pair.strip().partition("=") for pair in headers.get("cookie", "").split(";"))
    return next((value for name, _, value in pairs if name == SESSION_COOKIE and value), None)


def same_origin(headers: dict[str, str]) -> bool:
    origin = headers.get("origin")
    return origin is not None and urlsplit(origin).netloc == headers.get(HOST_HEADER)


class AuthMiddleware:
    """Refuses every path that is not listed as open, so a new route is private by default."""

    def __init__(self, app, authenticator: Authenticator):
        self.app = app
        self.authenticator = authenticator

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope["path"].startswith(OPEN_PREFIX):
            await self.app(scope, receive, send)
            return
        headers = {name.decode("latin-1"): value.decode("latin-1") for name, value in scope["headers"]}
        if scope["method"] not in SAFE_METHODS and not same_origin(headers):
            await _refuse(send, 403, "cross-origin request refused")
            return
        viewer = await asyncio.to_thread(self.authenticator.viewer, headers, time.time())
        if viewer is None and scope["path"] not in OPEN_PATHS:
            await _refuse(send, 401, "sign in required")
            return
        scope.setdefault("state", {})["viewer"] = viewer
        await self.app(scope, receive, send)


async def _refuse(send, status: int, detail: str) -> None:
    body = json.dumps({"detail": detail}).encode()
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})
