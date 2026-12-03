"""
auth.py - accounts, the admin password, lock-outs, announcements and the activity log.

No Streamlit in this file, so all of it can be tested on its own.

Storage    one SQLite file: data/app.db  (created automatically, next to the app)
Passwords  never stored. Only salted PBKDF2-SHA256 hashes (240,000 rounds) are kept.
Sign-in    a Gmail address + password. The address is checked for FORMAT only: the app cannot prove
           that the person owns the mailbox (that needs Google sign-in / email verification).
Admin      one secret password, default "admin123", changeable by the admin. Until it is changed
           the admin panel shows a warning. Forgot it? run:  python auth.py reset-admin
Lock-out   5 wrong passwords within 10 minutes lock that account (or the admin login) for a while.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

DEFAULT_ADMIN_PASSWORD = "admin123"
PBKDF2_ROUNDS = 240_000
MAX_FAILS = 5
LOCK_MINUTES = 10
MIN_PASSWORD_LEN = 8
MAX_PASSWORD_LEN = 128

COMMON_PASSWORDS = {
    "password", "password1", "password123", "12345678", "123456789", "1234567890", "qwerty123", "qwertyuiop",
    "admin123", "admin1234", "letmein123", "iloveyou1", "welcome123", "abc12345", "11111111", "00000000",
}

_db_path = Path(os.environ.get("ADMISSION_APP_DB") or Path(__file__).resolve().parent / "data" / "app.db")
_ready_for: Path | None = None


def configure(path) -> None:
    """Use a different database file (handy for tests)."""
    global _db_path, _ready_for
    _db_path, _ready_for = Path(path), None


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(stamp: str) -> datetime:
    return datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


@dataclass
class Result:
    ok: bool
    message: str = ""
    user: dict | None = None
    locked: bool = False


# ----------------------------------------------------------------------------
# Database
# ----------------------------------------------------------------------------
_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL,
    canon TEXT NOT NULL UNIQUE,
    pw_hash TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    must_change INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    last_login TEXT,
    logins INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS attempts (id INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT NOT NULL, ts TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_attempts_scope ON attempts(scope, ts);
CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);
"""


@contextmanager
def _db():
    _db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(_db_path, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        yield con
        con.commit()
    finally:
        con.close()


def init_db() -> None:
    """Create the tables and the default settings (including the default admin password) once."""
    global _ready_for
    if _ready_for == _db_path and _db_path.exists():
        return
    with _db() as con:
        con.executescript(_SCHEMA)
        for key, value in {"registration_open": "1", "announcement_text": "", "announcement_kind": "info",
                           "announcement_id": "0"}.items():
            con.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (key, value))
        if con.execute("SELECT 1 FROM settings WHERE key = 'admin_pw'").fetchone() is None:
            con.execute("INSERT INTO settings(key, value) VALUES ('admin_pw', ?)", (hash_password(DEFAULT_ADMIN_PASSWORD),))
            con.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('admin_pw_default', '1')")
    _ready_for = _db_path


def _get(con, key: str, default: str = "") -> str:
    row = con.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def _set(con, key: str, value: str) -> None:
    con.execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?, ?)", (key, value))


def _log(con, actor: str, action: str, detail: str = "") -> None:
    con.execute("INSERT INTO events(ts, actor, action, detail) VALUES (?, ?, ?, ?)",
                (_stamp(utcnow()), actor, action, detail[:300]))


def log_event(actor: str, action: str, detail: str = "") -> None:
    init_db()
    with _db() as con:
        _log(con, actor, action, detail)


# ----------------------------------------------------------------------------
# Passwords
# ----------------------------------------------------------------------------
def hash_password(password: str, salt: bytes | None = None, rounds: int = PBKDF2_ROUNDS) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds)
    return f"pbkdf2_sha256${rounds}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, rounds, salt_hex, digest_hex = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(rounds))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(candidate.hex(), digest_hex)


_dummy_hash: str | None = None


def _burn_time(password: str) -> None:
    """Take as long for an unknown account as for a known one, so timing does not reveal accounts."""
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = hash_password("not-a-real-password")
    verify_password(password, _dummy_hash)


def password_problem(password: str) -> str | None:
    """Rules for NEW passwords. Returns a plain-language problem, or None if it is acceptable."""
    if len(password) < MIN_PASSWORD_LEN:
        return f"Use at least {MIN_PASSWORD_LEN} characters."
    if len(password) > MAX_PASSWORD_LEN:
        return f"Use at most {MAX_PASSWORD_LEN} characters."
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        return "Include at least one letter and one number."
    if password.lower() in COMMON_PASSWORDS:
        return "That password is too common. Choose something less guessable."
    return None


def password_strength(password: str) -> tuple[int, str]:
    """(score 0-4, label) for the live strength meter. Only a guide; password_problem() is the rule."""
    if not password:
        return 0, "Enter a password"
    score = 0
    score += len(password) >= 8
    score += len(password) >= 12
    score += bool(re.search(r"[a-z]", password)) and bool(re.search(r"[A-Z]", password))
    score += bool(re.search(r"\d", password)) and bool(re.search(r"[^A-Za-z0-9]", password))
    if password.lower() in COMMON_PASSWORDS or len(password) < 6:
        score = min(score, 1)
    score = int(min(score, 4))
    return score, ["Too weak", "Weak", "Fair", "Good", "Strong"][score]


# ----------------------------------------------------------------------------
# Gmail addresses
# ----------------------------------------------------------------------------
_GMAIL = re.compile(r"^([a-z0-9][a-z0-9.]{4,28}[a-z0-9])(\+[a-z0-9._-]{1,30})?@gmail\.com$")


def normalize_email(raw: str) -> str:
    return (raw or "").strip().lower()


def is_gmail(email: str) -> bool:
    match = _GMAIL.match(email)
    return bool(match) and ".." not in match.group(1)


def canonical_email(email: str) -> str:
    """Gmail ignores dots and +tags, so j.ohn+x@gmail.com and john@gmail.com are one mailbox."""
    local = email.split("@")[0].split("+")[0].replace(".", "")
    return f"{local}@gmail.com"


# ----------------------------------------------------------------------------
# Lock-out after repeated wrong passwords
# ----------------------------------------------------------------------------
def _lock_seconds(con, scope: str) -> int:
    cutoff = _stamp(utcnow() - timedelta(minutes=LOCK_MINUTES))
    stamps = [r["ts"] for r in con.execute("SELECT ts FROM attempts WHERE scope = ? AND ts > ? ORDER BY ts", (scope, cutoff))]
    if len(stamps) < MAX_FAILS:
        return 0
    until = _parse(stamps[-MAX_FAILS]) + timedelta(minutes=LOCK_MINUTES)
    return max(0, int((until - utcnow()).total_seconds()) + 1)


def _record_failure(con, scope: str) -> None:
    con.execute("INSERT INTO attempts(scope, ts) VALUES (?, ?)", (scope, _stamp(utcnow())))
    con.execute("DELETE FROM attempts WHERE ts < ?", (_stamp(utcnow() - timedelta(days=1)),))


def _locked_message(seconds: int) -> str:
    minutes = max(1, (seconds + 59) // 60)
    return f"Too many wrong attempts. Try again in about {minutes} minute{'s' if minutes != 1 else ''}."


def clear_lockouts() -> None:
    init_db()
    with _db() as con:
        con.execute("DELETE FROM attempts")
        _log(con, "admin", "lockouts_cleared")


# ----------------------------------------------------------------------------
# User accounts
# ----------------------------------------------------------------------------
def _user_dict(row) -> dict:
    return {"id": row["id"], "email": row["email"], "status": row["status"], "must_change": bool(row["must_change"]),
            "created_at": row["created_at"], "last_login": row["last_login"], "logins": row["logins"]}


def registration_open() -> bool:
    init_db()
    with _db() as con:
        return _get(con, "registration_open", "1") == "1"


def set_registration_open(is_open: bool) -> None:
    init_db()
    with _db() as con:
        _set(con, "registration_open", "1" if is_open else "0")
        _log(con, "admin", "registration_open" if is_open else "registration_closed")


def create_user(email: str, password: str) -> Result:
    init_db()
    email = normalize_email(email)
    if not is_gmail(email):
        return Result(False, "Enter a valid Gmail address, like name@gmail.com.")
    problem = password_problem(password)
    if problem:
        return Result(False, problem)
    with _db() as con:
        if _get(con, "registration_open", "1") != "1":
            return Result(False, "New accounts are closed right now. Please ask the administrator.")
        canon = canonical_email(email)
        if con.execute("SELECT 1 FROM users WHERE canon = ?", (canon,)).fetchone():
            return Result(False, "An account with this Gmail address already exists. Try signing in.")
        now = _stamp(utcnow())
        con.execute("INSERT INTO users(email, canon, pw_hash, created_at, last_login, logins) VALUES (?, ?, ?, ?, ?, 1)",
                    (email, canon, hash_password(password), now, now))
        row = con.execute("SELECT * FROM users WHERE canon = ?", (canon,)).fetchone()
        _log(con, email, "signup")
        _log(con, email, "login", "after sign-up")
        return Result(True, user=_user_dict(row))


def authenticate_user(email: str, password: str) -> Result:
    init_db()
    email = normalize_email(email)
    if not is_gmail(email) or not password:
        return Result(False, "Enter your Gmail address and password.")
    canon = canonical_email(email)
    scope = f"user:{canon}"
    with _db() as con:
        wait = _lock_seconds(con, scope)
        if wait:
            return Result(False, _locked_message(wait), locked=True)
        row = con.execute("SELECT * FROM users WHERE canon = ?", (canon,)).fetchone()
        if row is None:
            _burn_time(password)
            good = False
        else:
            good = verify_password(password, row["pw_hash"])
        if not good:
            _record_failure(con, scope)
            _log(con, canon, "login_failed")
            wait = _lock_seconds(con, scope)
            return Result(False, _locked_message(wait) if wait else "Incorrect email or password.", locked=bool(wait))
        if row["status"] != "active":
            _log(con, row["email"], "login_blocked", "account disabled")
            return Result(False, "This account has been disabled. Please contact the administrator.")
        con.execute("DELETE FROM attempts WHERE scope = ?", (scope,))
        con.execute("UPDATE users SET last_login = ?, logins = logins + 1 WHERE id = ?", (_stamp(utcnow()), row["id"]))
        _log(con, row["email"], "login")
        row = con.execute("SELECT * FROM users WHERE id = ?", (row["id"],)).fetchone()
        return Result(True, user=_user_dict(row))


def change_password(email: str, current: str, new: str) -> Result:
    """A signed-in user changes their own password (the current one must be right)."""
    init_db()
    canon = canonical_email(normalize_email(email))
    scope = f"user:{canon}"
    problem = password_problem(new)
    with _db() as con:
        wait = _lock_seconds(con, scope)
        if wait:
            return Result(False, _locked_message(wait), locked=True)
        row = con.execute("SELECT * FROM users WHERE canon = ?", (canon,)).fetchone()
        if row is None or not verify_password(current, row["pw_hash"]):
            _record_failure(con, scope)
            return Result(False, "The current password is not correct.")
        if problem:
            return Result(False, problem)
        if verify_password(new, row["pw_hash"]):
            return Result(False, "The new password must be different from the current one.")
        con.execute("UPDATE users SET pw_hash = ?, must_change = 0 WHERE id = ?", (hash_password(new), row["id"]))
        _log(con, row["email"], "password_changed")
        return Result(True)


def set_new_password(email: str, new: str) -> Result:
    """After an admin reset the user is already signed in with a temporary password: just set a new one."""
    init_db()
    canon = canonical_email(normalize_email(email))
    problem = password_problem(new)
    if problem:
        return Result(False, problem)
    with _db() as con:
        row = con.execute("SELECT * FROM users WHERE canon = ?", (canon,)).fetchone()
        if row is None:
            return Result(False, "Account not found.")
        if verify_password(new, row["pw_hash"]):
            return Result(False, "Choose a password different from the temporary one.")
        con.execute("UPDATE users SET pw_hash = ?, must_change = 0 WHERE id = ?", (hash_password(new), row["id"]))
        _log(con, row["email"], "password_changed", "after admin reset")
        return Result(True)


def get_user(email: str) -> dict | None:
    init_db()
    with _db() as con:
        row = con.execute("SELECT * FROM users WHERE canon = ?", (canonical_email(normalize_email(email)),)).fetchone()
        return _user_dict(row) if row else None


# ----------------------------------------------------------------------------
# Admin
# ----------------------------------------------------------------------------
def admin_password_is_default() -> bool:
    init_db()
    with _db() as con:
        return _get(con, "admin_pw_default", "1") == "1"


def verify_admin(password: str) -> Result:
    init_db()
    if not password:                                   # an empty box is a slip, not a guess
        return Result(False, "Enter the admin password.")
    with _db() as con:
        wait = _lock_seconds(con, "admin")
        if wait:
            return Result(False, _locked_message(wait), locked=True)
        if not verify_password(password, _get(con, "admin_pw")):
            _record_failure(con, "admin")
            _log(con, "admin", "admin_login_failed")
            wait = _lock_seconds(con, "admin")
            return Result(False, _locked_message(wait) if wait else "Incorrect admin password.", locked=bool(wait))
        con.execute("DELETE FROM attempts WHERE scope = 'admin'")
        _log(con, "admin", "admin_login")
        return Result(True, user={"default_password": _get(con, "admin_pw_default", "1") == "1"})


def set_admin_password(current: str, new: str) -> Result:
    init_db()
    with _db() as con:
        wait = _lock_seconds(con, "admin")
        if wait:
            return Result(False, _locked_message(wait), locked=True)
        if not verify_password(current or "", _get(con, "admin_pw")):
            _record_failure(con, "admin")
            _log(con, "admin", "admin_login_failed", "wrong current password while changing it")
            return Result(False, "The current admin password is not correct.")
        problem = password_problem(new)
        if problem:
            return Result(False, problem)
        if new == DEFAULT_ADMIN_PASSWORD:
            return Result(False, "Choose a password different from the default.")
        _set(con, "admin_pw", hash_password(new))
        _set(con, "admin_pw_default", "0")
        _log(con, "admin", "admin_password_changed")
        return Result(True)


def reset_admin_password() -> None:
    """Back to the default (admin123). Used by:  python auth.py reset-admin"""
    init_db()
    with _db() as con:
        _set(con, "admin_pw", hash_password(DEFAULT_ADMIN_PASSWORD))
        _set(con, "admin_pw_default", "1")
        con.execute("DELETE FROM attempts WHERE scope = 'admin'")
        _log(con, "admin", "admin_password_reset", "back to the default")


def list_users() -> list[dict]:
    init_db()
    with _db() as con:
        return [_user_dict(r) for r in con.execute("SELECT * FROM users ORDER BY created_at DESC, id DESC")]


def set_user_status(user_id: int, status: str) -> None:
    if status not in ("active", "disabled"):
        raise ValueError("status must be 'active' or 'disabled'")
    init_db()
    with _db() as con:
        row = con.execute("SELECT email FROM users WHERE id = ?", (user_id,)).fetchone()
        if row:
            con.execute("UPDATE users SET status = ? WHERE id = ?", (status, user_id))
            _log(con, "admin", "user_enabled" if status == "active" else "user_disabled", row["email"])


def delete_user(user_id: int) -> None:
    init_db()
    with _db() as con:
        row = con.execute("SELECT email FROM users WHERE id = ?", (user_id,)).fetchone()
        if row:
            con.execute("DELETE FROM users WHERE id = ?", (user_id,))
            _log(con, "admin", "user_deleted", row["email"])


def reset_user_password(user_id: int) -> str | None:
    """Give a user a temporary password (shown once to the admin). They must change it at next sign-in."""
    init_db()
    alphabet = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789"
    while True:
        temp = "".join(secrets.choice(alphabet) for _ in range(10))
        if re.search(r"[A-Za-z]", temp) and re.search(r"\d", temp):
            break
    with _db() as con:
        row = con.execute("SELECT email, canon FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            return None
        con.execute("UPDATE users SET pw_hash = ?, must_change = 1 WHERE id = ?", (hash_password(temp), user_id))
        con.execute("DELETE FROM attempts WHERE scope = ?", (f"user:{row['canon']}",))
        _log(con, "admin", "user_password_reset", row["email"])
    return temp


# ----------------------------------------------------------------------------
# Announcement banner
# ----------------------------------------------------------------------------
def get_announcement() -> dict:
    init_db()
    with _db() as con:
        return {"text": _get(con, "announcement_text"), "kind": _get(con, "announcement_kind", "info"),
                "id": _get(con, "announcement_id", "0")}


def set_announcement(text: str, kind: str = "info") -> None:
    init_db()
    kind = kind if kind in ("info", "warn") else "info"
    with _db() as con:
        _set(con, "announcement_text", text.strip()[:400])
        _set(con, "announcement_kind", kind)
        _set(con, "announcement_id", _stamp(utcnow()) if text.strip() else "0")
        _log(con, "admin", "announcement_published" if text.strip() else "announcement_cleared")


# ----------------------------------------------------------------------------
# Activity and statistics
# ----------------------------------------------------------------------------
def recent_events(limit: int = 200) -> list[dict]:
    init_db()
    with _db() as con:
        return [dict(r) for r in con.execute(
            "SELECT ts, actor, action, detail FROM events ORDER BY id DESC LIMIT ?", (int(limit),))]


def stats() -> dict:
    init_db()
    now = utcnow()
    day, week = _stamp(now - timedelta(days=1)), _stamp(now - timedelta(days=7))
    with _db() as con:
        one = lambda sql, *args: con.execute(sql, args).fetchone()[0]
        return {
            "users": one("SELECT COUNT(*) FROM users"),
            "disabled": one("SELECT COUNT(*) FROM users WHERE status = 'disabled'"),
            "new_7d": one("SELECT COUNT(*) FROM users WHERE created_at > ?", week),
            "active_24h": one("SELECT COUNT(DISTINCT actor) FROM events WHERE action = 'login' AND ts > ?", day),
            "forecasts_7d": one("SELECT COUNT(*) FROM events WHERE action = 'forecast' AND ts > ?", week),
            "failed_24h": one("SELECT COUNT(*) FROM events WHERE action IN ('login_failed', 'admin_login_failed') AND ts > ?", day),
        }


def daily_activity(days: int = 14) -> list[dict]:
    """Per day: sign-ins, sign-ups, forecasts run (for the admin chart)."""
    init_db()
    today = utcnow().date()
    first = today - timedelta(days=days - 1)
    rows = {(first + timedelta(days=i)).isoformat(): {"date": (first + timedelta(days=i)).isoformat(),
                                                     "logins": 0, "signups": 0, "forecasts": 0} for i in range(days)}
    with _db() as con:
        for r in con.execute("SELECT substr(ts, 1, 10) AS day, action, COUNT(*) AS n FROM events "
                             "WHERE ts >= ? AND action IN ('login', 'signup', 'forecast') GROUP BY day, action",
                             (first.isoformat(),)):
            key = {"login": "logins", "signup": "signups", "forecast": "forecasts"}[r["action"]]
            if r["day"] in rows:
                rows[r["day"]][key] = r["n"]
    return list(rows.values())


# ----------------------------------------------------------------------------
# Command line:   python auth.py reset-admin     |     python auth.py users
# ----------------------------------------------------------------------------
if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "reset-admin":
        reset_admin_password()
        print(f"The admin password is back to the default ({DEFAULT_ADMIN_PASSWORD}). Change it after you sign in.")
    elif command == "users":
        for u in list_users():
            print(f"{u['email']:<34} {u['status']:<9} signed up {u['created_at']}  logins: {u['logins']}")
    else:
        print("Usage:\n  python auth.py reset-admin   set the admin password back to the default\n"
              "  python auth.py users          list accounts")
