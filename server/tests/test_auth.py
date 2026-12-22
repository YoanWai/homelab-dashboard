import json
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from pydantic import ValidationError

from dashboard.app import create_app
from dashboard.auth import SESSION_COOKIE, PasswordLogin, TooManyAttempts, hash_password
from dashboard.settings import AuthSettings, HeartbeatSpec, Settings
from dashboard.storage import Store

TEAM = "example.cloudflareaccess.com"
AUDIENCE = "audience-tag"
OWNER = "owner@example.com"
SITE = {"x-forwarded-host": "dash.example.com"}
LOCAL = {"x-forwarded-host": "127.0.0.1:7110"}
SAME_ORIGIN = {**SITE, "origin": "https://dash.example.com"}
PASSWORD = "correct horse battery"
PRIVATE_PATHS = [
    "/api/cards", "/api/series?name=a&start=0&end=1", "/api/series/batch?names=a&start=0&end=1", "/api/containers",
    "/api/containers/events", "/api/alerts", "/api/checks", "/api/custom-cards", "/api/ci", "/api/ci/insights",
    "/api/heartbeats", "/api/heartbeats/backup/url", "/api/stream", "/api/ci/runners/wainmann-1/logs", "/api/unknown", "/docs", "/openapi.json",
]


@pytest.fixture(scope="module")
def key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def client(tmp_path, key, monkeypatch):
    public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", lambda self: {"keys": [{**public, "kid": "k1", "use": "sig"}]})
    hash_file = tmp_path / "hash"
    hash_file.write_text(hash_password(PASSWORD) + "\n")
    settings = Settings(
        host="test-host",
        db_path=tmp_path / "d.db",
        heartbeats=[HeartbeatSpec(name="backup", period_seconds=60, grace_seconds=60)],
        auth=AuthSettings(
            cloudflare_access={"team_domain": TEAM, "audience": AUDIENCE, "emails": [OWNER]},
            password_hash_file=hash_file,
            guest_hosts=["127.0.0.1:7110"],
        ),
    )
    with TestClient(create_app(settings, [])) as client:
        yield client


def access(key, kid="k1", algorithm="RS256", **changes):
    claims = {"iss": f"https://{TEAM}", "aud": [AUDIENCE], "email": OWNER, "iat": time.time(), "exp": time.time() + 60}
    claims = {name: value for name, value in {**claims, **changes}.items() if value is not None}
    return {**SITE, "cf-access-jwt-assertion": jwt.encode(claims, key, algorithm=algorithm, headers={"kid": kid})}


@pytest.mark.parametrize("path", PRIVATE_PATHS)
def test_signed_out_requests_are_refused(client, path):
    assert client.get(path, headers=SITE).status_code == 401
    assert client.get(path).status_code == 401


def test_open_paths_reveal_nothing(client):
    assert client.get("/api/health").json() == {"status": "ok"}
    assert client.get("/api/session", headers=SITE).json() == {"host": None, "viewer": None, "password_login": True, "login_required": True}
    assert client.get("/ping/wrong").status_code == 404


def test_access_token_signs_in(client, key):
    assert client.get("/api/cards", headers=access(key)).status_code == 200
    assert client.get("/api/session", headers=access(key, email="Owner@Example.com")).json()["viewer"]["method"] == "access"
    assert client.get("/api/heartbeats/backup/url", headers=access(key)).status_code == 200


@pytest.mark.parametrize(
    "changes",
    [
        {"aud": ["other"]}, {"iss": "https://evil.cloudflareaccess.com"}, {"exp": time.time() - 40}, {"exp": None},
        {"email": "other@example.com"}, {"email": None}, {"email": 5}, {"kid": "k2"},
    ],
)
def test_bad_access_claims_are_refused(client, key, changes):
    assert client.get("/api/cards", headers=access(key, **changes)).status_code == 401


def test_small_clock_differences_are_accepted(client, key):
    assert client.get("/api/cards", headers=access(key, iat=time.time() + 10)).status_code == 200


def test_forged_access_tokens_are_refused(client, key):
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    assert client.get("/api/cards", headers=access(other)).status_code == 401
    assert client.get("/api/cards", headers=access("s" * 32, algorithm="HS256")).status_code == 401
    assert client.get("/api/cards", headers=access(None, algorithm="none")).status_code == 401
    assert client.get("/api/cards", headers={**SITE, "cf-access-jwt-assertion": "junk"}).status_code == 401


def test_key_server_outage_refuses(client, key, monkeypatch):
    def fail(self):
        raise jwt.PyJWKClientConnectionError("down")

    monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", fail)
    assert client.get("/api/cards", headers=access(key)).status_code == 401


def test_password_login_and_logout(client):
    response = client.post("/api/login", json={"password": PASSWORD}, headers={**SAME_ORIGIN, "x-forwarded-proto": "https"})
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Secure" in cookie
    token = cookie.split("=", 1)[1].split(";")[0]
    headers = {**SAME_ORIGIN, "cookie": f"{SESSION_COOKIE}={token}"}
    client.cookies.clear()
    assert client.get("/api/cards", headers=headers).status_code == 200
    crowded = {**headers, "cookie": f'a={{"x":1}}; b; {headers["cookie"]}; c=2'}
    assert client.get("/api/cards", headers=crowded).status_code == 200
    assert client.post("/api/logout", headers=headers).status_code == 200
    client.cookies.clear()
    assert client.get("/api/cards", headers=headers).status_code == 401


def test_wrong_passwords_slow_down(client):
    answers = [client.post("/api/login", json={"password": "no"}, headers=SAME_ORIGIN).status_code for _ in range(6)]
    assert answers == [401] * 5 + [429]
    assert client.post("/api/login", json={"password": PASSWORD}, headers=SAME_ORIGIN).headers["retry-after"]


@pytest.mark.parametrize("headers", [SITE, {**SITE, "origin": "https://evil.example"}, {**SITE, "origin": "null"}])
def test_cross_origin_posts_are_refused(client, headers):
    assert client.post("/api/login", json={"password": PASSWORD}, headers=headers).status_code == 403


def test_guest_host_reads_but_gets_no_ping_tokens(client):
    assert client.get("/api/cards", headers=LOCAL).status_code == 200
    assert client.get("/api/session", headers=LOCAL).json()["viewer"]["method"] == "guest"
    assert client.get("/api/heartbeats/backup/url", headers=LOCAL).status_code == 403


def test_auth_settings_need_a_login():
    with pytest.raises(ValidationError):
        AuthSettings()
    with pytest.raises(ValidationError):
        AuthSettings(cloudflare_access={"team_domain": "evil.com/x", "audience": "a", "emails": ["a"]})


@pytest.mark.parametrize("header", ["cf-ray", "cf-connecting-ip", "x-real-ip"])
def test_guest_host_is_not_trusted_through_a_proxy(client, header):
    assert client.get("/api/cards", headers={**LOCAL, header: "x"}).status_code == 401


def test_failures_are_forgotten_after_a_quiet_time(tmp_path):
    hash_file = tmp_path / "hash"
    hash_file.write_text(hash_password(PASSWORD))
    login = PasswordLogin(hash_file, Store(tmp_path / "d.db"))
    for _ in range(5):
        login.login("no", 1000.0)
    with pytest.raises(TooManyAttempts):
        login.login(PASSWORD, 1000.5)
    for _ in range(4):
        assert login.login("no", 2000.0) is None
    assert login.login(PASSWORD, 2000.0)


def test_an_empty_auth_block_is_an_error(tmp_path):
    with pytest.raises(ValidationError):
        Settings(host="h", db_path=tmp_path / "d", auth=None)
    assert Settings(host="h", db_path=tmp_path / "d").auth is None
