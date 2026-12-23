"""Accounts and sign-in, on the standard library only.

- Passwords are stored as salted PBKDF2-HMAC-SHA256 hashes. Accounts are created only by the operator (`scripts.manage_accounts`);
  the web app cannot create accounts or change passwords.
- Signing in returns a signed token that lasts 12 hours. The account is read again on every request, so removing it, changing its
  role or resetting its password takes effect at once.
- Three wrong passwords in a row lock an account for 15 minutes. The lock lifts by itself: otherwise anyone who knows an
  advocate's username could keep them out for good.
- The token travels in the Authorization header, not a cookie (Firebase Hosting removes cookies before they reach the server).

Roles: `user` checks documents and watches cases; `lawyer` can also sign off law records; `admin` can see the review list and the
site's usage but cannot sign off. Only a lawyer's name may stand behind a legal record.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from dataclasses import dataclass
from functools import lru_cache

from fastapi import Depends, Header, HTTPException, Request

from . import store
from .config import settings
from .ratelimit import RateLimiter, wait_for

log = logging.getLogger(__name__)

USER, LAWYER, ADMIN = "user", "lawyer", "admin"
ROLES = (USER, LAWYER, ADMIN)
ACCOUNTS = "accounts"
HASH_ITERATIONS = 600_000
MIN_PASSWORD_CHARS = 10
MAX_PASSWORD_CHARS = 200
MAX_WRONG = 3
LOCK_SECONDS = 15 * 60
TOKEN_SECONDS = 12 * 60 * 60
ATTEMPTS_PER_MINUTE = 60  # per network address: each attempt costs a slow hash. Visitors behind one proxy share an address
_USERNAME = re.compile(r"[a-z0-9][a-z0-9._-]{2,31}")
WRONG = "Incorrect username or password."
LOCKED = "Too many wrong passwords. Try again in 15 minutes."


@dataclass(frozen=True)
class User:
    username: str
    name: str
    role: str


# ---------- passwords ----------

def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def hash_password(password: str, salt: bytes | None = None, iterations: int | None = None) -> str:
    salt, iterations = salt or secrets.token_bytes(16), iterations or HASH_ITERATIONS
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return f"{iterations}${_b64(salt)}${_b64(digest)}"


def password_matches(password: str, stored: str) -> bool:
    try:
        iterations, salt, _ = stored.split("$")
        return hmac.compare_digest(hash_password(password, _unb64(salt), int(iterations)), stored)
    except ValueError:
        log.error("A stored password hash is malformed")
        return False


@lru_cache(maxsize=1)
def _dummy_hash(iterations: int) -> str:
    return hash_password("no such account", iterations=iterations)


# ---------- accounts (operator only) ----------

def set_account(username: str, password: str, role: str, name: str) -> User:
    """Create an account, or replace one: new password and role, any lock cleared, old sessions ended."""
    username, name = username.strip().lower(), " ".join(name.split())
    if not _USERNAME.fullmatch(username):
        raise ValueError("A username is 3-32 characters: lowercase letters, digits, dot, dash or underscore")
    if role not in ROLES:
        raise ValueError(f"The role must be one of: {', '.join(ROLES)}")
    if not MIN_PASSWORD_CHARS <= len(password) <= MAX_PASSWORD_CHARS:
        raise ValueError(f"A password needs {MIN_PASSWORD_CHARS} to {MAX_PASSWORD_CHARS} characters")
    if not name:
        raise ValueError("Give the person's name: it is shown on what they sign off")
    with store.change(ACCOUNTS) as accounts:
        accounts[username] = {"name": name, "role": role, "password": hash_password(password), "wrong": 0, "locked_until": 0}
    log.info("Account %s set with role %s", username, role)
    return User(username, name, role)


def remove_account(username: str) -> bool:
    with store.change(ACCOUNTS) as accounts:
        return accounts.pop(username.strip().lower(), None) is not None


def unlock(username: str) -> bool:
    with store.change(ACCOUNTS) as accounts:
        if record := accounts.get(username.strip().lower()):
            record.update(wrong=0, locked_until=0)
        return record is not None


# ---------- signing in ----------

class SignInRefused(Exception):
    """The message is safe to show."""


def sign_in(username: str, password: str, now: float | None = None) -> tuple[str, User]:
    username, now = username.strip().lower(), now or time.time()
    record = store.read(ACCOUNTS).get(username)
    # Hash even for an unknown name, so the response time does not reveal which names exist. Done outside the file lock: it is slow.
    correct = password_matches(password[:MAX_PASSWORD_CHARS + 1], record["password"] if record else _dummy_hash(HASH_ITERATIONS))
    if record is None:
        raise SignInRefused(WRONG)
    with store.change(ACCOUNTS) as accounts:
        record = accounts.get(username)
        if record is None:
            raise SignInRefused(WRONG)
        locked = record["locked_until"] > now
        if not locked and correct:
            record.update(wrong=0, locked_until=0)
        elif not locked:
            record["wrong"] += 1
            if record["wrong"] >= MAX_WRONG:
                record.update(wrong=0, locked_until=now + LOCK_SECONDS)
                locked = True
                log.warning("Account %s locked for %d minutes", username, LOCK_SECONDS // 60)
    if locked:
        raise SignInRefused(LOCKED)
    if not correct:
        raise SignInRefused(WRONG)
    return issue_token(username, record["password"], now), User(username, record["name"], record["role"])


# ---------- tokens ----------

@lru_cache(maxsize=1)
def _secret() -> bytes:
    """LEXDIFF_AUTH_SECRET (Secret Manager in production), else a random one kept beside the accounts."""
    if settings.auth_secret:
        return settings.auth_secret.encode()
    with store.change("auth_secret") as saved:
        saved.setdefault("secret", secrets.token_urlsafe(32))
        return saved["secret"].encode()


def _password_mark(stored: str) -> str:
    """Changes when the password changes, which ends every older session."""
    return hashlib.sha256(stored.encode()).hexdigest()[:12]


def _sign(body: str) -> str:
    return _b64(hmac.new(_secret(), body.encode(), hashlib.sha256).digest())


def issue_token(username: str, stored_password: str, now: float) -> str:
    body = _b64(json.dumps({"u": username, "p": _password_mark(stored_password), "e": int(now + TOKEN_SECONDS)}).encode())
    return f"{body}.{_sign(body)}"


def user_from_token(token: str, now: float | None = None) -> User | None:
    try:
        body, signature = token.split(".")
        if not hmac.compare_digest(signature.encode(), _sign(body).encode()):
            return None
        claims = json.loads(_unb64(body))
        if claims["e"] < (now or time.time()):
            return None
    except (ValueError, KeyError, TypeError):
        return None
    record = store.read(ACCOUNTS).get(claims["u"])
    if record is None or not hmac.compare_digest(claims["p"], _password_mark(record["password"])):
        return None
    return User(claims["u"], record["name"], record["role"])


# ---------- FastAPI dependencies ----------

def optional_user(authorization: str | None = Header(None)) -> User | None:
    scheme, _, token = (authorization or "").partition(" ")
    return user_from_token(token.strip()) if scheme.lower() == "bearer" and token else None


def signed_in(user: User | None = Depends(optional_user)) -> User:
    if user is None:
        raise HTTPException(401, "Please sign in")
    return user


def need_role(*roles: str):
    def check(user: User = Depends(signed_in)) -> User:
        if user.role not in roles:
            raise HTTPException(403, f"This needs a {' or '.join(roles)} account")
        return user
    return check


_attempts = RateLimiter()


def slow_down(request: Request) -> None:
    """At most ATTEMPTS_PER_MINUTE sign-ins per network address."""
    if wait_for(_attempts, request, ATTEMPTS_PER_MINUTE, ATTEMPTS_PER_MINUTE):
        raise HTTPException(429, "Too many sign-in attempts. Wait a minute and try again.")
