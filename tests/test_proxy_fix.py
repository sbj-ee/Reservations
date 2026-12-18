"""Reverse-proxy support (werkzeug ProxyFix) and per-client login throttling."""
import os
import tempfile

import pytest
from flask import jsonify, request

from app import __version__, create_app, proxy_hops
from tests.conftest import CSRFClient

GOOD = "correct-horse"
PROXY = "127.0.0.1"  # address the reverse proxy connects from
CLIENT_A = "203.0.113.10"
CLIENT_B = "198.51.100.20"


def _make_app(**config):
    db_fd, db_path = tempfile.mkstemp(suffix=".sqlite")
    os.close(db_fd)
    app = create_app(
        {
            "TESTING": True,
            "DATABASE": db_path,
            "SECRET_KEY": "test",
            "MIN_PASSWORD_LENGTH": 1,
            "APP_TIMEZONE": "UTC",
            **config,
        }
    )

    @app.route("/_test/request-info")
    def request_info():
        return jsonify(
            remote_addr=request.remote_addr,
            scheme=request.scheme,
            is_secure=request.is_secure,
            host=request.host,
            script_root=request.script_root,
        )

    app.test_client_class = CSRFClient
    app._db_path = db_path
    return app


@pytest.fixture
def make_app(monkeypatch):
    monkeypatch.delenv("TRUST_PROXY_HEADERS", raising=False)
    apps = []

    def factory(**config):
        app = _make_app(**config)
        apps.append(app)
        return app

    yield factory
    for app in apps:
        os.unlink(app._db_path)


def _info(app, headers=None):
    return app.test_client().get(
        "/_test/request-info",
        headers=headers or {},
        environ_base={"REMOTE_ADDR": PROXY},
    ).get_json()


def _login(client, forwarded_for=None, password="wrong", username="alice"):
    headers = {"X-Forwarded-For": forwarded_for} if forwarded_for else {}
    return client.post(
        "/auth/login",
        data={"username": username, "password": password},
        headers=headers,
        environ_base={"REMOTE_ADDR": PROXY},
    )


def _register(app):
    client = app.test_client()
    client.post("/auth/register", data={"username": "alice", "password": GOOD})
    client.post("/auth/logout")


# --- Setting parsing ---------------------------------------------------------


@pytest.mark.parametrize(
    "value,hops",
    [
        (None, 1),
        ("", 1),
        ("true", 1),
        ("TRUE", 1),
        ("yes", 1),
        ("on", 1),
        ("1", 1),
        ("2", 2),
        (2, 2),
        ("false", 0),
        ("0", 0),
        ("no", 0),
        ("off", 0),
        (False, 0),
        (True, 1),
    ],
)
def test_proxy_hops_parsing(value, hops):
    assert proxy_hops(value) == hops


@pytest.mark.parametrize("value", ["maybe", "-1", -1, "1.5"])
def test_proxy_hops_rejects_invalid_values(value):
    with pytest.raises(ValueError):
        proxy_hops(value)


def test_invalid_setting_fails_at_startup(make_app):
    with pytest.raises(RuntimeError, match="TRUST_PROXY_HEADERS"):
        make_app(TRUST_PROXY_HEADERS="maybe")


# --- Forwarded headers -------------------------------------------------------


def test_enabled_by_default_for_one_proxy_hop(make_app):
    app = make_app()
    assert app.config["TRUST_PROXY_HOPS"] == 1
    assert _info(app, {"X-Forwarded-For": CLIENT_A})["remote_addr"] == CLIENT_A


def test_enabled_from_environment(make_app, monkeypatch):
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
    app = make_app()
    assert _info(app, {"X-Forwarded-For": CLIENT_A})["remote_addr"] == CLIENT_A


def test_without_forwarded_header_remote_addr_is_unchanged(make_app):
    assert _info(make_app())["remote_addr"] == PROXY


def test_only_the_trusted_hop_is_used(make_app):
    # A client that sends its own X-Forwarded-For gets the proxy's view appended;
    # with one trusted hop only the rightmost (proxy-added) value is trusted.
    info = _info(make_app(), {"X-Forwarded-For": f"192.0.2.99, {CLIENT_A}"})
    assert info["remote_addr"] == CLIENT_A


def test_two_trusted_hops(make_app):
    app = make_app(TRUST_PROXY_HEADERS="2")
    info = _info(app, {"X-Forwarded-For": f"192.0.2.99, {CLIENT_A}, {PROXY}"})
    assert info["remote_addr"] == CLIENT_A


def test_forwarded_proto_https(make_app):
    info = _info(make_app(), {"X-Forwarded-Proto": "https"})
    assert info["scheme"] == "https"
    assert info["is_secure"] is True


def test_forwarded_host_and_prefix(make_app):
    info = _info(
        make_app(),
        {"X-Forwarded-Host": "reservations.example.com", "X-Forwarded-Prefix": "/res"},
    )
    assert info["host"] == "reservations.example.com"
    assert info["script_root"] == "/res"


# --- Disabled ----------------------------------------------------------------


@pytest.mark.parametrize("value", ["false", "0", "off", False])
def test_disabled_leaves_request_untouched(make_app, value):
    app = make_app(TRUST_PROXY_HEADERS=value)
    assert app.config["TRUST_PROXY_HOPS"] == 0
    info = _info(
        app,
        {
            "X-Forwarded-For": CLIENT_A,
            "X-Forwarded-Proto": "https",
            "X-Forwarded-Host": "reservations.example.com",
        },
    )
    assert info["remote_addr"] == PROXY
    assert info["scheme"] == "http"
    assert info["is_secure"] is False
    assert info["host"] == "localhost"


def test_disabled_from_environment(make_app, monkeypatch):
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "false")
    app = make_app()
    assert _info(app, {"X-Forwarded-For": CLIENT_A})["remote_addr"] == PROXY


# --- Login throttling --------------------------------------------------------


def _failure_keys(app):
    import sqlite3

    db = sqlite3.connect(app._db_path)
    keys = [r[0] for r in db.execute("SELECT key FROM login_failure")]
    db.close()
    return keys


def test_throttling_tracks_forwarded_clients_separately(make_app):
    app = make_app()
    _register(app)
    client = app.test_client()
    for _ in range(5):
        assert _login(client, CLIENT_A).status_code == 200
    # Client A is throttled, even with the right password ...
    assert _login(client, CLIENT_A, password=GOOD).status_code == 429
    # ... while client B, behind the same proxy, can still sign in.
    assert _login(client, CLIENT_B, password=GOOD).status_code == 302
    keys = _failure_keys(app)
    assert any(k.endswith(f"|{CLIENT_A}") for k in keys)
    assert not any(PROXY in k for k in keys)


def test_spoofed_forwarded_prefix_cannot_escape_throttle(make_app):
    app = make_app()
    _register(app)
    client = app.test_client()
    for _ in range(5):
        _login(client, CLIENT_A)
    # Rotating a self-supplied leftmost value doesn't change the trusted hop.
    for spoof in ("192.0.2.1", "192.0.2.2", "192.0.2.3"):
        resp = _login(client, f"{spoof}, {CLIENT_A}", password=GOOD)
        assert resp.status_code == 429


def test_without_proxy_fix_all_clients_share_the_proxy_bucket(make_app):
    # Documents the problem being fixed: disabled, every client looks like the proxy.
    app = make_app(TRUST_PROXY_HEADERS="false")
    _register(app)
    client = app.test_client()
    for _ in range(5):
        _login(client, CLIENT_A)
    assert _login(client, CLIENT_B, password=GOOD).status_code == 429


# --- Version -----------------------------------------------------------------


def test_version_bumped_and_shown(make_app):
    assert __version__ == "1.0.1"
    page = make_app().test_client().get("/auth/login")
    assert b"v1.0.1" in page.data
