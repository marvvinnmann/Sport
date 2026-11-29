"""Accounts and login tokens for the Android app / API.

* Passwords are stored only as salted ``scrypt`` hashes (Python standard library, no extra dependency).
* Login returns a random bearer token; only its SHA-256 fingerprint is stored, so a leaked database
  does not reveal usable tokens. Tokens expire after ``SPORTPRED_TOKEN_DAYS`` (default 90).
* Repeated wrong passwords are throttled (5 failures per 15 minutes per username).
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import re
import secrets
import threading
import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from sportpred.config import get_settings
from sportpred.db import AuthToken, User, utcnow

SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 14, 8, 1
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,40}$")
MIN_PASSWORD = 8


class AuthError(Exception):
    def __init__(self, message: str, status: int = 401):
        super().__init__(message)
        self.status = status


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=32)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt_b64, hash_b64 = stored.split("$")
        if algo != "scrypt":
            return False
        digest = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt_b64), n=int(n), r=int(r), p=int(p),
                                dklen=32)
        return hmac.compare_digest(digest, base64.b64decode(hash_b64))
    except (ValueError, TypeError):
        return False


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ----------------------------------------------------------------------------- throttling

_failures: dict[str, list[float]] = {}
_lock = threading.Lock()
MAX_FAILURES, WINDOW_SECONDS = 5, 15 * 60


def _check_throttle(key: str) -> None:
    now = time.monotonic()
    with _lock:
        recent = [t for t in _failures.get(key, []) if now - t < WINDOW_SECONDS]
        _failures[key] = recent
        if len(recent) >= MAX_FAILURES:
            raise AuthError("Too many failed attempts. Try again in 15 minutes.", 429)


def _record_failure(key: str) -> None:
    with _lock:
        _failures.setdefault(key, []).append(time.monotonic())


def reset_throttle() -> None:
    with _lock:
        _failures.clear()


# ----------------------------------------------------------------------------- accounts

def register(session: Session, username: str, password: str, timezone: str = "Europe/London") -> User:
    if not get_settings().allow_signup:
        raise AuthError("Sign-up is disabled on this server.", 403)
    if not USERNAME_RE.match(username or ""):
        raise AuthError("Username: 3-40 characters, letters, digits, dot, dash or underscore.", 422)
    if len(password or "") < MIN_PASSWORD:
        raise AuthError(f"Password must have at least {MIN_PASSWORD} characters.", 422)
    exists = session.execute(select(User.id).where(User.username == username.lower())).first()
    if exists:
        raise AuthError("That username is taken.", 409)
    user = User(username=username.lower(), password_hash=hash_password(password), timezone=timezone, settings={})
    session.add(user)
    session.flush()
    return user


def login(session: Session, username: str, password: str, device_label: str | None = None) -> tuple[User, str]:
    key = (username or "").lower()
    _check_throttle(key)
    user = session.execute(select(User).where(User.username == key)).scalar_one_or_none()
    if user is None or not user.is_active or not verify_password(password or "", user.password_hash):
        _record_failure(key)
        raise AuthError("Wrong username or password.")
    return user, issue_token(session, user, device_label)


def issue_token(session: Session, user: User, device_label: str | None = None) -> str:
    token = secrets.token_urlsafe(32)
    session.add(AuthToken(user_id=user.id, token_hash=_token_hash(token), device_label=(device_label or "")[:120],
                          expires_at=utcnow() + dt.timedelta(days=get_settings().token_days)))
    session.flush()
    return token


def user_for_token(session: Session, token: str | None) -> User:
    if not token:
        raise AuthError("Not logged in.")
    row = session.execute(select(AuthToken).where(AuthToken.token_hash == _token_hash(token))).scalar_one_or_none()
    if row is None or row.expires_at < utcnow():
        raise AuthError("Session expired. Please log in again.")
    user = session.get(User, row.user_id)
    if user is None or not user.is_active:
        raise AuthError("Account disabled.")
    row.last_used_at = utcnow()
    return user


def revoke_token(session: Session, token: str) -> None:
    row = session.execute(select(AuthToken).where(AuthToken.token_hash == _token_hash(token))).scalar_one_or_none()
    if row is not None:
        session.delete(row)
