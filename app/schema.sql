DROP TABLE IF EXISTS password_reset;
DROP TABLE IF EXISTS api_tokens;
DROP TABLE IF EXISTS notification;
DROP TABLE IF EXISTS reservation;
DROP TABLE IF EXISTS widget;
DROP TABLE IF EXISTS user;

CREATE TABLE user (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL,
  password_hash TEXT NOT NULL,
  email TEXT UNIQUE,
  phone TEXT UNIQUE,
  is_admin INTEGER NOT NULL DEFAULT 0,
  last_login_at TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE widget (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  created_by INTEGER,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  FOREIGN KEY (created_by) REFERENCES user (id)
);

CREATE TABLE reservation (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  widget_id INTEGER NOT NULL,
  user_id INTEGER NOT NULL,
  start_time TEXT NOT NULL,
  end_time TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  FOREIGN KEY (widget_id) REFERENCES widget (id) ON DELETE CASCADE,
  FOREIGN KEY (user_id) REFERENCES user (id)
);

-- Audit log of notification attempts. reservation_id/user_id are kept as plain
-- references (no FK) on purpose: a row is recorded even for a 'cancelled' event,
-- after the reservation has already been deleted.
CREATE TABLE notification (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  reservation_id INTEGER,
  user_id INTEGER,
  event TEXT NOT NULL,
  channel TEXT NOT NULL,
  recipient TEXT NOT NULL DEFAULT '',
  subject TEXT NOT NULL DEFAULT '',
  body TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Single-use, time-limited password reset tokens. Only the SHA-256 hash of the
-- token is stored, so a database leak cannot produce a working reset link.
CREATE TABLE password_reset (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  token_hash TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  used INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Failed password attempts, for login throttling (see throttle.py). Rows are keyed
-- by account+IP, IP, and account, and pruned once they age out of the window.
CREATE TABLE login_failure (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  key TEXT NOT NULL,
  created_at TEXT NOT NULL
);

-- Per-user API tokens for the JSON API. Only the SHA-256 hash of each token is
-- stored; the raw token (res_...) is shown once at creation and never logged.
-- scope is 'full' (read and write) or 'read' (GET/HEAD only).
CREATE TABLE api_tokens (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  name TEXT NOT NULL DEFAULT '',
  token_hash TEXT NOT NULL UNIQUE,
  prefix TEXT NOT NULL,
  scope TEXT NOT NULL DEFAULT 'full' CHECK (scope IN ('full', 'read')),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  last_used_at TEXT,
  revoked_at TEXT,
  FOREIGN KEY (user_id) REFERENCES user (id) ON DELETE CASCADE
);

CREATE INDEX idx_reservation_widget ON reservation (widget_id, start_time, end_time);
CREATE INDEX idx_reservation_user ON reservation (user_id);
CREATE INDEX idx_notification_created ON notification (id DESC);
CREATE INDEX idx_password_reset_token ON password_reset (token_hash);
CREATE INDEX idx_login_failure_key ON login_failure (key, created_at);
CREATE INDEX idx_api_tokens_user ON api_tokens (user_id);
