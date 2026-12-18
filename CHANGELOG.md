# Changelog

All notable changes to this project are documented here.

## 1.1.0

### Added

- **API tokens.** Signed-in users can create personal API tokens on the new
  **API tokens** page (`/tokens`). A token looks like `res_...` and is sent as
  `Authorization: Bearer res_...`. Only a SHA-256 hash of each token is stored;
  the raw token is shown once, right after it is created. Tokens have a scope:
  **Full access** (read and write) or **Read-only** (GET/HEAD only; writes get
  `403`). Each token can have an optional name, and records when it was created
  and last used. Users can revoke their own tokens at any time; revoked tokens
  get `401`. Session-cookie and HTTP Basic auth keep working unchanged.
- **OpenAPI 3.1 spec** for the JSON API, served at `GET /api/openapi.json`, with
  `info.version` always matching the running app version. It documents every
  `/api` endpoint, request/response schemas, error responses, and the
  `bearerAuth`, `basicAuth`, and `cookieAuth` security schemes.
- **Interactive API docs** at `GET /api/docs`: a self-contained page (no external
  CDNs) served with a strict Content-Security-Policy that lists endpoints,
  parameters, schemas, and responses, and can send "Try it" requests with an
  optional Bearer token or your browser session.

### Changed

- Public `GET` endpoints under `/api` stay open without credentials, but if a
  request sends an `Authorization: Bearer` header with an invalid or revoked
  token, they now answer `401` instead of ignoring it.
- A Bearer header takes precedence over a session cookie: an invalid or revoked
  token gets `401` and never falls back to the session.
- Deleting a user also deletes that user's API tokens.

### Database

- New `api_tokens` table. It is created automatically on startup for existing
  databases (idempotent `CREATE TABLE IF NOT EXISTS`); no manual migration is
  needed.

## 1.0.1

- Trust reverse-proxy headers so login throttling sees real client IPs (#7).

## 1.0.0

- Initial releases: web UI, JSON API, admin panel, notifications, security
  hardening.
