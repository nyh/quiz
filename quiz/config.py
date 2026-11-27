"""Configuration: loading, defaults and validation.

Everything about a particular installation — its address, who may sign in,
the Google client — lives in config.toml, which is not in git.
"""

# Copyright (C) 2026 Nadav Har'El
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

CONFIG_ENV = "QUIZ_CONFIG"

# Search order, first match wins (after $QUIZ_CONFIG).
CONFIG_SEARCH = (
    Path("config.toml"),
    Path.home() / ".config" / "quiz" / "config.toml",
    Path("/etc/quiz/config.toml"),
)


class ConfigError(Exception):
    """The configuration file is missing, malformed or self-contradictory."""


@dataclass(frozen=True)
class Google:
    enabled: bool = False
    client_id: str = ""
    client_secret: str = ""


@dataclass(frozen=True)
class Config:
    state_dir: Path
    content_dir: Path
    # The site's address, e.g. "https://example.org/quiz". Its path part, if
    # any, is where the site lives on that host. "" = at the root of whatever
    # host the request came to (the local development server).
    base_url: str = ""
    behind_proxy: bool = False
    students: tuple[str, ...] = ()     # Google addresses allowed in
    timezone: str = "Asia/Jerusalem"
    session_days: int = 90
    google: Google = field(default_factory=Google)
    path: Path | None = None           # where it was loaded from

    @property
    def prefix(self) -> str:
        """The path the site lives under, like "/quiz", or "" for the root."""
        return urlsplit(self.base_url).path

    @property
    def db_path(self) -> Path:
        return self.state_dir / "quiz.sqlite"

    @property
    def secret_key_path(self) -> Path:
        return self.state_dir / "secret_key"


def find_config(explicit: str | None = None) -> Path | None:
    if explicit:
        return Path(explicit)
    env = os.environ.get(CONFIG_ENV)
    if env:
        return Path(env)
    for p in CONFIG_SEARCH:
        if p.is_file():
            return p
    return None


def _section(raw: dict, name: str, cls):
    sub = raw.pop(name, {}) or {}
    if not isinstance(sub, dict):
        raise ConfigError(f"[{name}] must be a table")
    unknown = set(sub) - set(cls.__dataclass_fields__)
    if unknown:
        raise ConfigError(f"unknown keys in [{name}]: {', '.join(sorted(unknown))}")
    return cls(**sub)


def load(path: Path) -> Config:
    try:
        with open(path, "rb") as f:
            raw = tomllib.load(f)
    except FileNotFoundError as e:
        raise ConfigError(f"{path}: not found") from e
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path}: {e}") from e
    return from_dict(raw, path)


def _dir(raw: dict, key: str, path: Path | None) -> Path:
    if key not in raw:
        raise ConfigError(f"{key} is not set")
    d = Path(raw.pop(key)).expanduser()
    if path is not None and not d.is_absolute():
        d = (path.parent / d).resolve()
    return d


def from_dict(raw: dict, path: Path | None = None) -> Config:
    raw = dict(raw)
    google = _section(raw, "google", Google)
    state_dir = _dir(raw, "state_dir", path)
    content_dir = _dir(raw, "content_dir", path)
    known = set(Config.__dataclass_fields__) - {"state_dir", "content_dir", "google", "path"}
    unknown = set(raw) - known
    if unknown:
        raise ConfigError(f"unknown keys: {', '.join(sorted(unknown))}")
    if "students" in raw:
        raw["students"] = tuple(a.strip().lower() for a in raw["students"])
    cfg = Config(state_dir=state_dir, content_dir=content_dir, google=google,
                 path=path, **raw)
    if cfg.base_url:
        u = urlsplit(cfg.base_url)
        if (u.scheme not in ("http", "https") or not u.netloc or u.query
                or u.fragment or cfg.base_url.endswith("/")):
            raise ConfigError(f"base_url {cfg.base_url!r}: scheme, host and "
                              f"optionally a path, with no trailing slash")
    if cfg.google.enabled and not cfg.base_url:
        raise ConfigError("[google] needs base_url, for the redirect URI")
    return cfg


TEMPLATE = """\
# quiz configuration. See README.md / INSTALL.md.

# Where the database and the secret key live.
state_dir = "{state_dir}"

# The chapters, sections and questions. See "Writing content" in README.md.
content_dir = "{content_dir}"

# On the server, exactly, with no trailing slash. A path after the host name
# is where the site lives on that host:
# base_url     = "https://example.org/quiz"
# behind_proxy = true        # believe Apache's X-Forwarded-* headers

# Google addresses allowed to sign in (on the server; locally there is no
# sign-in).
students = []

[google]
enabled       = false
client_id     = ""
client_secret = ""
"""
