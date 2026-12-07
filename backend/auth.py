"""Part 19: sign-in for students, desk staff and the admin.

- Students sign in with their registration number (8 digits). They file requests and track their own.
- Staff sign in with their desk code (e.g. D08, TRIAGE) and see only that desk's queue.
- The admin sees every desk, the dashboard, the evaluation and the learning loop.

Passwords are stored as salted PBKDF2-SHA256 hashes, never as text. A session is a random token
the browser sends as "Authorization: Bearer <token>"; it expires after SESSION_DAYS.

Demo accounts (one student per kind of residence, one staff account per desk, one admin) are
created on start-up with the password DEMO_PASSWORD (default "demo123"). Set DEMO_PASSWORD on a
hosted demo so strangers cannot sign in as staff; the sign-in page only shows the default.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta
from functools import lru_cache

from store import IST, Store

ROLES = ("student", "staff", "admin")
SESSION_DAYS = 7
ITERATIONS = 120_000
DEFAULT_DEMO_PASSWORD = "demo123"

DEMO_STUDENTS = [
    {"username": "12300001", "name": "Demo Student (Boys Hostel-04)", "hostel": "Boys Hostel-04"},
    {"username": "12300002", "name": "Demo Student (Girls Hostel-02)", "hostel": "Girls Hostel-02"},
    {"username": "12300003", "name": "Demo Student (day scholar)", "hostel": None},
]


def demo_password() -> str:
    return os.environ.get("DEMO_PASSWORD") or DEFAULT_DEMO_PASSWORD


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"pbkdf2${ITERATIONS}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def check_password(password: str, stored: str) -> bool:
    try:
        _, iterations, salt, digest = stored.split("$")
        got = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt), int(iterations))
        return hmac.compare_digest(got, base64.b64decode(digest))
    except (ValueError, TypeError):
        return False


@lru_cache(maxsize=4)
def _demo_hash(password: str) -> str:
    # Every demo account shares one password, so one hash serves them all (seeding 180+ accounts
    # with a hash each would add seconds to every start-up).
    return hash_password(password)


def seed_demo_accounts(store: Store, desks: dict[str, str]) -> None:
    """Create the demo accounts that are missing: three students, the admin and one staff account per desk."""
    pw = _demo_hash(demo_password())
    users = [{**s, "role": "student", "password": pw} for s in DEMO_STUDENTS]
    users.append({"username": "admin", "name": "RMS admin", "role": "admin", "password": pw})
    # The console shows what each desk handles; the name stays short for the header.
    users += [{"username": desk, "name": "Triage staff" if desk == "TRIAGE" else f"Staff, desk {desk}",
               "role": "staff", "desk": desk, "password": pw} for desk in desks]
    store.add_users(users)


def public_user(u: dict) -> dict:
    return {k: u.get(k) for k in ("username", "name", "role", "desk", "hostel")}


def login(store: Store, username: str, password: str) -> dict | None:
    u = store.user(username.strip()) or store.user(username.strip().upper())  # desk codes in any case
    if not u or not check_password(password, u["password"]):
        return None
    token = secrets.token_urlsafe(32)
    expires = (datetime.now(IST) + timedelta(days=SESSION_DAYS)).isoformat(timespec="seconds")
    store.add_session(token, u["username"], expires)
    return {"token": token, "user": public_user(u)}
