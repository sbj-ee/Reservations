"""Per-user API tokens for the JSON API (same pattern as TestMgr).

Tokens look like ``res_<43 url-safe chars>``. Only a SHA-256 hash is stored; the raw
token is shown once, right after it is created, and is never logged.
Scope is ``full`` (read and write) or ``read`` (GET/HEAD only).
"""
import hashlib
import hmac
import secrets

from .db import get_db

TOKEN_PREFIX = "res_"
SCOPES = ("full", "read")
MAX_NAME = 80


def hash_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_token(user_id, name, scope="full"):
    """Create a token for user_id. Returns (raw_token, row_id)."""
    if scope not in SCOPES:
        raise ValueError("scope must be 'full' or 'read'")
    name = (name or "").strip()
    if len(name) > MAX_NAME:
        raise ValueError(f"name must be at most {MAX_NAME} characters")
    raw = TOKEN_PREFIX + secrets.token_urlsafe(32)
    db = get_db()
    cur = db.execute(
        "INSERT INTO api_tokens (user_id, name, token_hash, prefix, scope) "
        "VALUES (?, ?, ?, ?, ?)",
        (user_id, name, hash_token(raw), raw[: len(TOKEN_PREFIX) + 6], scope),
    )
    db.commit()
    return raw, cur.lastrowid


def lookup_token(raw):
    """Return the active token row joined with its user, or None.

    The returned row has token columns `token_id`, `token_scope`, plus every
    column of the owning `user` row.
    """
    if not raw or not raw.startswith(TOKEN_PREFIX) or len(raw) > 200:
        return None
    digest = hash_token(raw)
    db = get_db()
    row = db.execute(
        "SELECT t.id AS token_id, t.scope AS token_scope, t.token_hash, t.revoked_at, u.* "
        "FROM api_tokens t JOIN user u ON u.id = t.user_id WHERE t.token_hash = ?",
        (digest,),
    ).fetchone()
    if row is None or row["revoked_at"]:
        return None
    if not hmac.compare_digest(row["token_hash"], digest):
        return None
    db.execute(
        "UPDATE api_tokens SET last_used_at = datetime('now') WHERE id = ?",
        (row["token_id"],),
    )
    db.commit()
    return row


def bearer_from_request(request):
    """Return the bearer credential, '' if the header is present but malformed, or None."""
    header = request.headers.get("Authorization")
    if header is None:
        return None
    parts = header.split(None, 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    if parts and parts[0].lower() == "bearer":
        return ""
    return None


def list_tokens(user_id):
    return get_db().execute(
        "SELECT id, name, prefix, scope, created_at, last_used_at, revoked_at "
        "FROM api_tokens WHERE user_id = ? ORDER BY id DESC",
        (user_id,),
    ).fetchall()


def revoke_token(token_id, user_id):
    """Revoke one of user_id's own tokens. Returns True if it exists (now or already revoked)."""
    db = get_db()
    row = db.execute(
        "SELECT id, revoked_at FROM api_tokens WHERE id = ? AND user_id = ?",
        (token_id, user_id),
    ).fetchone()
    if row is None:
        return False
    if not row["revoked_at"]:
        db.execute(
            "UPDATE api_tokens SET revoked_at = datetime('now') WHERE id = ?", (token_id,)
        )
        db.commit()
    return True
