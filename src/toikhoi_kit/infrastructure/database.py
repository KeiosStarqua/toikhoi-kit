"""SQLite path defaults and connection setup for Kit caches."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path


def _data_home() -> Path:
    raw = os.environ.get("XDG_DATA_HOME")
    base = Path(raw).expanduser() if raw else Path.home() / ".local" / "share"
    return base / "toikhoi-kit"


def default_db_path() -> Path:
    """Default lyrics SQLite database path (overridable by env/flag)."""
    override = os.environ.get("TOIKHOI_KIT_LYRICS_DB")
    if override:
        return Path(override).expanduser()
    return _data_home() / "lyrics.sqlite3"


def default_storage_dir() -> Path:
    """Default managed lyrics artifact directory (overridable by env)."""
    override = os.environ.get("TOIKHOI_KIT_LYRICS_DIR")
    if override:
        return Path(override).expanduser()
    return _data_home() / "lyrics"


def connect(db_path: Path) -> sqlite3.Connection:
    """Open a WAL-mode SQLite connection with row dict access."""
    db_path = Path(db_path).expanduser()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=30.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn
