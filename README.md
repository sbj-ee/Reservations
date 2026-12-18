# Widget Reservations

![Python](https://img.shields.io/badge/python-3.12-3776AB.svg?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.x-000000.svg?logo=flask&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-3-003B57.svg?logo=sqlite&logoColor=white)
![Gunicorn](https://img.shields.io/badge/server-gunicorn-499848.svg?logo=gunicorn&logoColor=white)
![Tests](https://img.shields.io/badge/tests-pytest-0A9EDC.svg?logo=pytest&logoColor=white)

A small reservation system built with **Python, Flask, and SQLite**. Users register and
log in, browse **widgets** (any bookable resource), and reserve a widget for a time range.
Overlapping reservations for the same widget are rejected. It ships with both a
server-rendered web UI and a JSON API, and is served with **gunicorn**.

![Widget detail page showing the reservations table and the reserve form](docs/screenshot.png)

## Features

- Username/password accounts (session login + password hashing via Werkzeug)
- Unique usernames, emails, and phone numbers (email/phone optional)
- Self-service "forgot password": a single-use, time-limited reset link sent by email
- Widgets: anyone can browse; logged-in users can create them
- Reservations: book a widget for a `start`/`end` time, with overlap prevention
- Web UI (Jinja templates) **and** a JSON API under `/api`
- API accepts an API token (`Authorization: Bearer res_...`), the session cookie, or HTTP Basic auth
- Admin control panel at `/admin` to manage users, widgets, and reservations
- Self-service account page (`/account`): update your email/phone and change your password
- Last-login tracking: shown as a "welcome back" banner on sign-in and in the admin user list
- CSV export of reservations (optionally filtered by date / widget / user)
- Email + SMS notifications when a reservation is created, changed, or cancelled

## Setup

Python 3.12. Create a virtual environment and install dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

The SQLite database is created automatically on first run at
`instance/reservations.sqlite`. To reset it explicitly:

```bash
flask --app app init-db
```

## Run

Production-style, with gunicorn (the WSGI entrypoint is `wsgi:app`):

```bash
gunicorn -w 4 -b 127.0.0.1:8000 wsgi:app
```

Then open http://127.0.0.1:8000/.

**Secret key:** sessions are signed with `SECRET_KEY`. If the environment variable is set,
it's used; otherwise a random key is generated on first start and saved to
`instance/secret_key` (owner-only permissions, gitignored), so sessions survive restarts.
There is no built-in default key. To rotate it (logging everyone out), delete that file or
change the variable.

**Security notes:** every server-rendered form carries a per-session CSRF token, and form
POSTs without a valid one are rejected with `400`. The session cookie is `HttpOnly` and
`SameSite=Lax`. JSON API `POST`s must send `Content-Type: application/json` (other bodies
get `415`); API clients don't need a CSRF token.

For local development with auto-reload you can instead use Flask's server:

```bash
flask --app app run --debug
```

## Reverse proxy

Behind a reverse proxy (for example `tailscale serve`, nginx, or Caddy), every request
reaches the app from the proxy, so without help every client would look like the same
address and share one login-throttle bucket. The app therefore wraps itself in
Werkzeug's `ProxyFix`, which takes the real client address from `X-Forwarded-For`
(plus the scheme, host, and path prefix from the other `X-Forwarded-*` headers).

`TRUST_PROXY_HEADERS` controls this:

| Value | Meaning |
| --- | --- |
| unset, `true` | Trust **one** reverse proxy hop (the default). |
| `2`, `3`, ... | Trust that many proxy hops (e.g. a CDN in front of a local proxy). |
| `false` / `0` | Ignore forwarded headers; use the connecting address as-is. |

Only the value added by the trusted proxy hop is used, so a client can't dodge
throttling by sending its own `X-Forwarded-For`. Because the app trusts whatever the
directly connected peer sends in these headers, bind it to a loopback or private
address that only the proxy can reach (as in the gunicorn example above), and set
`TRUST_PROXY_HEADERS=false` if the app is exposed directly.

## Admin

Admins get a control panel at `/admin` to manage **users** (edit username/email/phone,
reset password, grant/revoke admin, delete), **widgets** (edit, delete), and
**reservations** (delete any entry). The panel and its nav link are visible only to admin
users. Every signed-in user can also manage their own email, phone, and password from the
**Account** page (`/account`).

Locked out? **Forgot password?** on the login page (`/auth/forgot`) emails a single-use
reset link that expires in an hour. Tokens are stored only as a SHA-256 hash, so a database
leak can't produce a working link. As with all notifications, when email isn't configured
the link is written to the app log and recorded (rather than delivered) — see
[Notifications](#notifications).

Create the first admin from the command line, then log in normally:

```bash
flask --app app create-admin alice s3cret      # new admin user
flask --app app set-admin bob                   # grant admin to an existing user
flask --app app set-admin bob --remove          # revoke it
```

![Admin control panel: the user management page](docs/admin-users.png)

## Reports

Admins can export reservations as CSV in a few places:

- **Per widget:** an **Export CSV** button on each widget's detail page (exports just that
  widget's reservations).
- **Filtered:** **Admin → Reservations** has a filter form (widget + date range) whose
  **Export CSV** button downloads the matching rows.
- **Directly:**

```
GET /admin/reports/reservations.csv?from=2026-06-01&to=2026-06-30&widget_id=1&user_id=2
```

All query parameters are optional. `from`/`to` are `YYYY-MM-DD` dates filtered against the
reservation start time (inclusive). The file has one row per reservation with the widget,
user, time range, note, and creation timestamp.

## Notifications

When a reservation is **created, changed, or cancelled**, the owner is notified on every
channel they have contact info for (email and/or SMS — captured optionally at registration).

The mechanism is pluggable and configured entirely through environment variables. When a
channel isn't configured, the message is written to the application log and an audit row is
still recorded, so the feature works out of the box without any credentials. Every attempt
(`sent` / `failed` / `logged` / `skipped`) is visible to admins at **Admin → Notifications**.
A failed send never blocks the booking.

| Variable | Channel | Notes |
| --- | --- | --- |
| `MAIL_SERVER`, `MAIL_FROM` | Email | Required to enable email (SMTP) |
| `MAIL_PORT`, `MAIL_USERNAME`, `MAIL_PASSWORD`, `MAIL_USE_TLS` | Email | Optional (port defaults to 587, TLS on) |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM` | SMS | All three required to enable SMS (Twilio) |

```bash
# example: enable real email delivery
MAIL_SERVER=smtp.example.com MAIL_FROM=reservations@example.com \
MAIL_USERNAME=apikey MAIL_PASSWORD=secret \
  gunicorn -w 4 -b 127.0.0.1:8000 wsgi:app
```

![Admin notifications audit log](docs/admin-notifications.png)

## API

`POST`/`PUT`/`DELETE` endpoints require authentication (API token, session cookie, or HTTP Basic).
`GET` endpoints for widgets are public.

The OpenAPI 3.1 description of the API is at [`/api/openapi.json`](/api/openapi.json), and
interactive docs (with a "Try it" feature) are at [`/api/docs`](/api/docs).

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| GET | `/api/widgets` | no | List widgets |
| POST | `/api/widgets` | yes | Create a widget (`{name, description}`) |
| GET | `/api/widgets/<id>` | no | Widget detail + its reservations |
| GET | `/api/widgets/<id>/reservations` | no | List a widget's reservations |
| POST | `/api/widgets/<id>/reservations` | yes | Reserve (`{start_time, end_time, note}`) — `409` on overlap |
| GET | `/api/reservations` | yes | List the current user's reservations |
| PUT | `/api/reservations/<id>` | yes | Change your reservation (`{start_time, end_time, note}`) — `409` on overlap |
| DELETE | `/api/reservations/<id>` | yes | Cancel your reservation |

**Times are UTC.** Reservation times are stored and returned in UTC as
`YYYY-MM-DD HH:MM`. The API accepts a naive time (assumed UTC) or a time-zone-aware
ISO 8601 value with an offset or `Z` (e.g. `2026-06-01T09:00-05:00`), which the server
converts to UTC. Storing one canonical timeline is what lets the overlap check reject a
double booking even when the two bookings were entered in different time zones. The web UI
converts to/from your local zone automatically (see [Time zones](#time-zones)).

### API tokens

Signed-in users can create personal API tokens on the **API tokens** page (`/tokens`,
also linked from **Account**). A token looks like `res_...`; send it as
`Authorization: Bearer res_...`. Only a SHA-256 hash of the token is stored, and the
raw token is shown only once when it is created, so copy it then.

- **Full access** tokens can read and write.
- **Read-only** tokens can use `GET`/`HEAD` only; a write request gets `403`.
- A revoked, invalid, or malformed Bearer token gets `401`. A Bearer header takes
  precedence over a session cookie and never falls back to it.
- Bearer-authenticated requests don't need a CSRF token.
- Revoke a token on the same page; each token lists its name, prefix, scope, when it
  was created, and when it was last used.

```bash
# list your reservations with an API token
curl -H "Authorization: Bearer res_your_token_here" http://127.0.0.1:8000/api/reservations

# reserve a widget
curl -H "Authorization: Bearer res_your_token_here" -H 'Content-Type: application/json' \
  -X POST http://127.0.0.1:8000/api/widgets/1/reservations \
  -d '{"start_time": "2026-06-01T09:00", "end_time": "2026-06-01T10:00"}'
```

### Example

```bash
# create a widget with HTTP Basic auth
curl -u alice:secret -X POST http://127.0.0.1:8000/api/widgets \
  -H 'Content-Type: application/json' \
  -d '{"name": "Conference Room", "description": "Seats 8"}'

# reserve it
curl -u alice:secret -X POST http://127.0.0.1:8000/api/widgets/1/reservations \
  -H 'Content-Type: application/json' \
  -d '{"start_time": "2026-06-01T09:00", "end_time": "2026-06-01T10:00"}'
```

## Time zones

All reservation times live in the database in **UTC** — a single canonical timeline. This
is what prevents cross-time-zone double bookings: a 09:00 booking made in New York and a
14:00 booking made in London are compared as the same UTC instants, so an overlap is caught.

- **Storage / comparison:** UTC, always (`app/utils.parse_dt` canonicalizes input to UTC).
- **Web UI:** `app/static/tz.js` converts your local input to UTC on submit and renders
  stored UTC times back in your local zone, so you always see and type local time.
- **API:** send UTC (naive) or a tz-aware ISO value with an offset/`Z`; responses are UTC.
- **CSV export:** UTC (it's the raw data).

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

## Project layout

```
app/
  __init__.py      app factory; auto-creates the DB on first run
  db.py            SQLite connection + init-db CLI command
  schema.sql       user / widget / reservation tables
  models.py        data access + overlap check (raises OverlapError)
  utils.py         datetime parsing/normalization to UTC
  auth.py          register/login/logout + login_required / admin_required / api_auth_required
  web.py           server-rendered UI routes
  api.py           JSON API routes (/api), OpenAPI spec, and /api/docs
  apitokens.py     API token creation, hashing, lookup, and revocation
  openapi.json     OpenAPI 3.1 description of the JSON API
  tokens.py        API token management page (/tokens)
  admin.py         admin control panel routes (/admin) + CSV export + notifications log
  notifications.py email (SMTP) + SMS (Twilio) channels with log/audit fallback
  templates/       Jinja templates
  static/          style.css + tz.js (local↔UTC) + favicon/logo
tests/             pytest suite
wsgi.py            gunicorn entrypoint (wsgi:app)
```

## Contributing

Contributions are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md) for setup, testing,
and pull request guidelines.

## License

Released under the [MIT License](LICENSE).
