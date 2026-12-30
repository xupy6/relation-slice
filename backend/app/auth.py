from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import sqlite3
import time
from datetime import date
from pathlib import Path
from typing import Any

DB_PATH = Path(os.getenv("AUTH_DB", str(Path(__file__).resolve().parents[1] / "data" / "auth.db")))
SECRET = os.getenv("AUTH_SECRET", "change-me-in-env")
TOKEN_TTL = 60 * 60 * 24 * 30  # 30 天


class AuthError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        self.message = message
        self.status_code = status_code
        super().__init__(message)


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db() -> None:
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                created_day TEXT NOT NULL
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_users_day ON users(created_day)")
        conn.commit()


def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or base64.b16encode(os.urandom(16)).decode()
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000)
    return f"pbkdf2_sha256$200000${salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _algo, _iters, salt, _digest = stored.split("$")
    except ValueError:
        return False
    return hmac.compare_digest(hash_password(password, salt), stored)


def _sign(payload: bytes) -> str:
    return hmac.new(SECRET.encode(), payload, hashlib.sha256).hexdigest()


def issue_token(username: str) -> str:
    payload = json.dumps({"u": username, "exp": int(time.time()) + TOKEN_TTL}).encode()
    body = base64.urlsafe_b64encode(payload).decode().rstrip("=")
    return f"{body}.{_sign(payload)}"


def verify_token(token: str) -> str | None:
    try:
        body, signature = token.split(".", 1)
        padded = body + "=" * (-len(body) % 4)
        payload = base64.urlsafe_b64decode(padded)
        if not hmac.compare_digest(_sign(payload), signature):
            return None
        data = json.loads(payload)
        if int(data.get("exp", 0)) < int(time.time()):
            return None
        return str(data.get("u") or "") or None
    except Exception:
        return None


def today_count() -> int:
    day = date.today().isoformat()
    with _connect() as conn:
        row = conn.execute("SELECT COUNT(*) AS n FROM users WHERE created_day = ?", (day,)).fetchone()
    return int(row["n"]) if row else 0


def remaining_today() -> None:
    """注册不设每日名额限制，保留字段兼容旧前端。"""
    return None


def register(username: str, password: str) -> dict[str, Any]:
    username = username.strip()
    if len(username) < 3:
        raise AuthError("用户名至少 3 位")
    if len(username) > 32:
        raise AuthError("用户名最多 32 位")
    if len(password) < 6:
        raise AuthError("密码至少 6 位")

    day = date.today().isoformat()
    with _connect() as conn:
        exists = conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone()
        if exists:
            raise AuthError("用户名已存在", status_code=409)
        conn.execute(
            "INSERT INTO users (username, password_hash, created_at, created_day) VALUES (?, ?, ?, ?)",
            (username, hash_password(password), time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), day),
        )
        conn.commit()
    return {"username": username, "token": issue_token(username), "remaining": remaining_today()}


def login(username: str, password: str) -> dict[str, Any]:
    username = username.strip()
    with _connect() as conn:
        row = conn.execute("SELECT username, password_hash FROM users WHERE username = ?", (username,)).fetchone()
    if not row or not verify_password(password, row["password_hash"]):
        raise AuthError("用户名或密码不正确", status_code=401)
    return {"username": row["username"], "token": issue_token(row["username"]), "remaining": remaining_today()}


def user_exists(username: str) -> bool:
    with _connect() as conn:
        return conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone() is not None
