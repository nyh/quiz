"""Who is signed in, and protection for forms.

Students sign in with Google, and the email address Google confirms must be in
``students`` in the config. With ``require_login=False`` (the local
development server on loopback) there is one student, "local".
"""

# Copyright (C) 2026 Nadav Har'El
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
import secrets
from pathlib import Path

from flask import request, session

SESSION_USER = "user"
CSRF_KEY = "csrf"


def secret_key(path: Path) -> bytes:
    """Read the key that signs session cookies, creating it on first use."""
    try:
        return path.read_bytes()
    except FileNotFoundError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_bytes(32)
    # O_EXCL: if two workers start together, one creates and both read it.
    try:
        with open(path, "xb", opener=lambda p, f: os.open(p, f, 0o600)) as f:
            f.write(key)
    except FileExistsError:
        pass
    return path.read_bytes()


def csrf_token() -> str:
    tok = session.get(CSRF_KEY)
    if not tok:
        tok = session[CSRF_KEY] = secrets.token_urlsafe(32)
    return tok


def check_csrf() -> bool:
    sent = request.form.get("csrf", "")
    expected = session.get(CSRF_KEY, "")
    return bool(expected) and secrets.compare_digest(sent, expected)


def user_email() -> str | None:
    return session.get(SESSION_USER)


def log_in(email: str) -> None:
    session.clear()
    session.permanent = True
    session[SESSION_USER] = email.lower()


def log_out() -> None:
    session.clear()


def safe_next(raw: str | None, default: str) -> str:
    """Only a path on this host: never let ?next= send someone elsewhere."""
    if raw and raw.startswith("/") and not raw.startswith("//") and "\\" not in raw:
        return raw
    return default
