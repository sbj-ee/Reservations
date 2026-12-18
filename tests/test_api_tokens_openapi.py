"""API tokens (Bearer res_...), OpenAPI spec, and /api/docs (v1.1.0)."""
import hashlib
import re
import sqlite3

import pytest

from app import __version__
from app.apitokens import hash_token
from app.db import get_db
from tests.conftest import basic_auth_header

SLOT = {"start_time": "2026-06-01T09:00", "end_time": "2026-06-01T10:00"}


def _rows(app):
    with app.app_context():
        return [dict(r) for r in get_db().execute("SELECT * FROM api_tokens").fetchall()]


def _make(app, username="alice", scope="full", name="script"):
    with app.app_context():
        uid = get_db().execute(
            "SELECT id FROM user WHERE username = ?", (username,)
        ).fetchone()["id"]
        from app import apitokens

        raw, tid = apitokens.create_token(uid, name, scope)
    return raw, tid


def _bearer(raw):
    return {"Authorization": f"Bearer {raw}"}


@pytest.fixture
def anon(app):
    """A separate client with no session cookie."""
    return app.test_client()


def _widget(client, auth):
    auth.register()
    auth.login()
    return client.post("/api/widgets", json={"name": "Room A"}).get_json()["id"]


# --- token creation ----------------------------------------------------------


def test_token_stored_hashed_only(app, client, auth):
    auth.register()
    auth.login()
    resp = client.post("/tokens", data={"name": "backup", "scope": "read"})
    assert resp.status_code == 200
    m = re.search(r'id="new-token-value" value="(res_[A-Za-z0-9_-]+)"', resp.get_data(as_text=True))
    assert m, "raw token should be shown once"
    raw = m.group(1)
    rows = _rows(app)
    assert len(rows) == 1
    row = rows[0]
    assert row["token_hash"] == hashlib.sha256(raw.encode()).hexdigest()
    assert row["scope"] == "read" and row["name"] == "backup"
    assert row["prefix"] == raw[:10]
    assert raw not in " ".join(str(v) for v in row.values())
    # The raw token is not anywhere in the database file.
    with open(app.config["DATABASE"], "rb") as f:
        assert raw.encode() not in f.read()
    # Shown only once: a later GET doesn't include it.
    assert raw not in client.get("/tokens").get_data(as_text=True)


def test_hash_token_is_sha256():
    assert hash_token("res_abc") == hashlib.sha256(b"res_abc").hexdigest()


# --- Bearer auth -------------------------------------------------------------


def test_full_token_can_read_and_write(app, client, auth, anon):
    wid = _widget(client, auth)
    raw, _ = _make(app, scope="full")
    assert anon.get("/api/reservations", headers=_bearer(raw)).status_code == 200
    resp = anon.post(f"/api/widgets/{wid}/reservations", json=SLOT, headers=_bearer(raw))
    assert resp.status_code == 201
    rid = resp.get_json()["id"]
    resp = anon.put(
        f"/api/reservations/{rid}",
        json={"start_time": "2026-06-01T11:00", "end_time": "2026-06-01T12:00"},
        headers=_bearer(raw),
    )
    assert resp.status_code == 200
    assert anon.delete(f"/api/reservations/{rid}", headers=_bearer(raw)).status_code == 204
    assert anon.post("/api/widgets", json={"name": "B"}, headers=_bearer(raw)).status_code == 201


def test_read_token_can_read_but_not_write(app, client, auth, anon):
    wid = _widget(client, auth)
    raw, _ = _make(app, scope="read")
    assert anon.get("/api/reservations", headers=_bearer(raw)).status_code == 200
    assert anon.get("/api/widgets", headers=_bearer(raw)).status_code == 200
    assert anon.head("/api/reservations", headers=_bearer(raw)).status_code == 200
    assert anon.post("/api/widgets", json={"name": "B"}, headers=_bearer(raw)).status_code == 403
    assert anon.post(
        f"/api/widgets/{wid}/reservations", json=SLOT, headers=_bearer(raw)
    ).status_code == 403
    assert anon.put(f"/api/reservations/1", json=SLOT, headers=_bearer(raw)).status_code == 403
    assert anon.delete("/api/reservations/1", headers=_bearer(raw)).status_code == 403


def test_read_token_does_not_fall_back_to_session(app, client, auth):
    _widget(client, auth)
    raw, _ = _make(app, scope="read")
    # client is logged in, but the Bearer header decides.
    assert client.post("/api/widgets", json={"name": "B"}, headers=_bearer(raw)).status_code == 403


@pytest.mark.parametrize(
    "header",
    ["Bearer res_notavalidtoken", "Bearer ", "Bearer wrong", "Bearer tm_abc"],
)
def test_invalid_token_401(app, client, auth, anon, header):
    _widget(client, auth)
    resp = anon.get("/api/reservations", headers={"Authorization": header})
    assert resp.status_code == 401
    assert "Bearer" in resp.headers.get("WWW-Authenticate", "")


def test_invalid_token_on_public_get_401(app, client, auth, anon):
    _widget(client, auth)
    assert anon.get("/api/widgets").status_code == 200
    assert anon.get("/api/widgets", headers=_bearer("res_bogus")).status_code == 401


def test_revoked_token_401(app, client, auth, anon):
    _widget(client, auth)
    raw, tid = _make(app)
    assert anon.get("/api/reservations", headers=_bearer(raw)).status_code == 200
    assert client.post(f"/tokens/{tid}/revoke").status_code == 302
    assert anon.get("/api/reservations", headers=_bearer(raw)).status_code == 401
    assert anon.post("/api/widgets", json={"name": "B"}, headers=_bearer(raw)).status_code == 401


def test_invalid_bearer_does_not_fall_back_to_session(app, client, auth):
    _widget(client, auth)
    assert client.get("/api/reservations", headers=_bearer("res_bogus")).status_code == 401


def test_last_used_at_updated(app, client, auth, anon):
    _widget(client, auth)
    raw, _ = _make(app)
    assert _rows(app)[0]["last_used_at"] is None
    anon.get("/api/reservations", headers=_bearer(raw))
    assert _rows(app)[0]["last_used_at"] is not None


def test_bearer_write_without_csrf_or_json_rules(app, client, auth, anon):
    _widget(client, auth)
    raw, _ = _make(app)
    # Non-JSON POST is still rejected with 415, as for any API client.
    resp = anon.post("/api/widgets", data={"name": "B"}, headers=_bearer(raw))
    assert resp.status_code == 415


# --- backwards compatibility -------------------------------------------------


def test_session_cookie_still_works(client, auth):
    _widget(client, auth)
    assert client.get("/api/reservations").status_code == 200
    assert client.post("/api/widgets", json={"name": "B"}).status_code == 201


def test_basic_auth_still_works(app, client, auth, anon):
    _widget(client, auth)
    assert anon.get("/api/reservations", headers=basic_auth_header()).status_code == 200
    assert anon.post(
        "/api/widgets", json={"name": "B"}, headers=basic_auth_header()
    ).status_code == 201
    resp = anon.get("/api/reservations")
    assert resp.status_code == 401
    assert "Basic" in resp.headers["WWW-Authenticate"]


# --- token management UI -----------------------------------------------------


def test_tokens_page_requires_login(client):
    resp = client.get("/tokens")
    assert resp.status_code == 302 and "/auth/login" in resp.headers["Location"]


def test_tokens_page_lists_tokens(app, client, auth):
    auth.register()
    auth.login()
    raw, _ = _make(app, name="my laptop", scope="read")
    page = client.get("/tokens").get_data(as_text=True)
    assert "my laptop" in page and raw[:10] in page and "Read-only" in page
    assert raw not in page
    assert 'href="/tokens"' in client.get("/account").get_data(as_text=True)


def test_token_ui_csrf_protected(app, client, auth):
    auth.register()
    auth.login()
    assert client.post("/tokens", data={"name": "x"}, csrf=False).status_code == 400
    _, tid = _make(app)
    assert client.post(f"/tokens/{tid}/revoke", csrf=False).status_code == 400
    assert _rows(app)[0]["revoked_at"] is None
    assert len(_rows(app)) == 1


def test_cannot_revoke_another_users_token(app, client, auth):
    auth.register()
    auth.login()
    _, tid = _make(app)
    other = app.test_client()
    other.post("/auth/register", data={"username": "bob", "password": "secret"})
    other.post("/auth/login", data={"username": "bob", "password": "secret"})
    assert other.post(f"/tokens/{tid}/revoke").status_code == 404
    assert _rows(app)[0]["revoked_at"] is None


def test_invalid_scope_rejected(app, client, auth):
    auth.register()
    auth.login()
    client.post("/tokens", data={"scope": "admin"})
    assert _rows(app) == []


def test_deleted_user_tokens_removed(app, client, auth, make_admin):
    auth.register("bob")
    auth.logout()
    auth.register("alice")
    make_admin("alice")
    auth.login("alice")
    _make(app, "bob")
    with app.app_context():
        bob = get_db().execute("SELECT id FROM user WHERE username='bob'").fetchone()["id"]
    client.post(f"/admin/users/{bob}/delete")
    assert _rows(app) == []


# --- migration ---------------------------------------------------------------


def test_existing_database_gets_api_tokens_table(tmp_path):
    from app import create_app

    path = tmp_path / "old.sqlite"
    conn = sqlite3.connect(path)
    conn.executescript(
        "CREATE TABLE user (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL,"
        " password_hash TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT (datetime('now')));"
        "INSERT INTO user (username, password_hash) VALUES ('old', 'x');"
    )
    conn.commit()
    conn.close()
    create_app({"TESTING": True, "DATABASE": str(path), "SECRET_KEY": "t"})
    conn = sqlite3.connect(path)
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "api_tokens" in names
    assert conn.execute("SELECT COUNT(*) FROM user").fetchone()[0] == 1
    conn.close()
    # Idempotent on restart.
    create_app({"TESTING": True, "DATABASE": str(path), "SECRET_KEY": "t"})


# --- OpenAPI -----------------------------------------------------------------

METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}


def test_openapi_served_31_and_dynamic_version(client):
    resp = client.get("/api/openapi.json")
    assert resp.status_code == 200
    spec = resp.get_json()
    assert spec["openapi"] == "3.1.0"
    assert spec["info"]["version"] == __version__ == "1.1.0"
    assert set(spec["components"]["securitySchemes"]) == {"bearerAuth", "basicAuth", "cookieAuth"}


def test_openapi_version_follows_app_version(app, client):
    app.config["APP_VERSION"] = "9.9.9"
    assert client.get("/api/openapi.json").get_json()["info"]["version"] == "9.9.9"


def _norm(rule):
    return re.sub(r"<(?:[^:<>]+:)?([^<>]+)>", r"{\1}", rule)


def test_openapi_covers_every_api_route(app, client):
    spec = client.get("/api/openapi.json").get_json()
    documented = {
        (m.upper(), p) for p, ops in spec["paths"].items() for m in ops if m.upper() in METHODS
    }
    actual = set()
    for rule in app.url_map.iter_rules():
        if rule.rule.startswith("/api"):
            for m in rule.methods & METHODS:
                if m == "HEAD" and "GET" in rule.methods:
                    continue
                actual.add((m, _norm(rule.rule)))
    actual.add(("GET", "/api/docs"))  # the docs page itself is HTML, not part of the API
    actual.discard(("GET", "/api/docs"))
    assert documented == actual


def test_openapi_refs_resolve(client):
    spec = client.get("/api/openapi.json").get_json()
    refs = set(re.findall(r'"\$ref": "([^"]+)"', __import__("json").dumps(spec)))
    for ref in refs:
        cur = spec
        for part in ref.lstrip("#/").split("/"):
            assert part in cur, ref
            cur = cur[part]


# --- docs page ---------------------------------------------------------------


def test_docs_page_and_csp(client):
    resp = client.get("/api/docs")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    csp = resp.headers["Content-Security-Policy"]
    assert "default-src 'none'" in csp and "script-src 'self'" in csp
    assert "unsafe-inline" not in csp
    assert not re.search(r"https?://", html)
    assert "<script>" not in html and "style=" not in html and "onclick" not in html
    for asset in re.findall(r'(?:src|href)="(/static/[^"]+)"', html):
        assert client.get(asset).status_code == 200, asset
    js = client.get("/static/api-docs/docs.js").get_data(as_text=True)
    assert not re.search(r"https?://", js)
    assert "innerHTML" not in js
