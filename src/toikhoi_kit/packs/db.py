"""SQLite catalog schema, pragmas and connection helpers."""

from __future__ import annotations

import sqlite3
from pathlib import Path

__all__ = [
    "COMPILER_VERSION",
    "DB_SCHEMA_VERSION",
    "connect",
    "create_schema",
    "detect_fts5",
    "get_build_state",
    "set_build_state",
]

DB_SCHEMA_VERSION = 1
COMPILER_VERSION = "1.0.0"

_PRAGMAS = (
    "PRAGMA foreign_keys = ON",
    "PRAGMA journal_mode = WAL",
    "PRAGMA synchronous = NORMAL",
    "PRAGMA busy_timeout = 5000",
)


def configure_connection(conn: sqlite3.Connection) -> None:
    """Apply required connection pragmas."""
    for pragma in _PRAGMAS:
        conn.execute(pragma)


def connect(db_path: Path) -> sqlite3.Connection:
    """Open a catalog connection with row access and required pragmas."""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    configure_connection(conn)
    return conn


def detect_fts5() -> bool:
    """Return True when SQLite FTS5 is available."""
    try:
        conn = sqlite3.connect(":memory:")
        try:
            conn.execute("CREATE VIRTUAL TABLE temp.fts_probe USING fts5(x)")
        finally:
            conn.close()
        return True
    except sqlite3.OperationalError:
        return False


_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS packs (
    pack_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    version TEXT NOT NULL,
    description TEXT,
    authors TEXT NOT NULL DEFAULT '[]',
    license TEXT NOT NULL,
    visibility TEXT NOT NULL DEFAULT 'private',
    keywords TEXT NOT NULL DEFAULT '[]',
    compatibility_kit TEXT,
    source_type TEXT NOT NULL DEFAULT 'local',
    source TEXT NOT NULL DEFAULT '',
    revision TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    priority INTEGER NOT NULL DEFAULT 100,
    root_path TEXT NOT NULL,
    manifest_path TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    extensions TEXT NOT NULL DEFAULT '{}',
    manifest_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS collections (
    collection_pk INTEGER PRIMARY KEY,
    pack_id TEXT NOT NULL REFERENCES packs(pack_id) ON DELETE CASCADE,
    collection_id TEXT NOT NULL,
    name TEXT,
    description TEXT,
    source_file TEXT NOT NULL,
    UNIQUE(pack_id, collection_id)
);

CREATE TABLE IF NOT EXISTS assets (
    asset_pk INTEGER PRIMARY KEY,
    uid TEXT NOT NULL UNIQUE,
    pack_id TEXT NOT NULL REFERENCES packs(pack_id) ON DELETE CASCADE,
    collection_pk INTEGER REFERENCES collections(collection_pk) ON DELETE CASCADE,
    collection_id TEXT NOT NULL,
    asset_id TEXT NOT NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    path TEXT NOT NULL,
    relative_path TEXT NOT NULL,
    available INTEGER NOT NULL DEFAULT 0,
    sha256 TEXT,
    declared_sha256 TEXT,
    audio_sha256 TEXT,
    instrument TEXT,
    category TEXT,
    style TEXT,
    description TEXT,
    tags TEXT NOT NULL DEFAULT '',
    tags_json TEXT NOT NULL DEFAULT '[]',
    reuse_notes TEXT,
    bpm REAL,
    bars REAL,
    key TEXT,
    chord TEXT,
    time_signature TEXT,
    root_note TEXT,
    midi_note INTEGER,
    tuning_hz REAL,
    pitch_class INTEGER,
    musical_mode TEXT,
    format TEXT,
    codec TEXT,
    sample_rate INTEGER,
    channels INTEGER,
    bit_depth INTEGER,
    frames INTEGER,
    duration REAL,
    peak_dbfs REAL,
    rms_dbfs REAL,
    lufs REAL,
    dc_offset REAL,
    loop_enabled INTEGER,
    loop_start_frame INTEGER,
    loop_end_frame INTEGER,
    loop_crossfade_ms REAL,
    loop_seamless INTEGER,
    loopable INTEGER,
    quality_status TEXT,
    qc_passed INTEGER,
    quality_score REAL,
    verified INTEGER NOT NULL DEFAULT 0,
    source_file TEXT NOT NULL,
    source_pointer TEXT NOT NULL,
    source_line INTEGER,
    music_json TEXT,
    audio_json TEXT,
    loop_json TEXT,
    quality_json TEXT,
    provenance_json TEXT,
    rights_json TEXT,
    metadata_json TEXT NOT NULL,
    UNIQUE(pack_id, asset_id)
);

CREATE INDEX IF NOT EXISTS idx_assets_pack ON assets(pack_id);
CREATE INDEX IF NOT EXISTS idx_assets_collection ON assets(collection_id);
CREATE INDEX IF NOT EXISTS idx_assets_instrument ON assets(instrument);
CREATE INDEX IF NOT EXISTS idx_assets_kind ON assets(kind);
CREATE INDEX IF NOT EXISTS idx_assets_bpm ON assets(bpm);
CREATE INDEX IF NOT EXISTS idx_assets_key_mode ON assets(pitch_class, musical_mode);
CREATE INDEX IF NOT EXISTS idx_assets_instrument_bpm ON assets(instrument, bpm);
CREATE INDEX IF NOT EXISTS idx_assets_chord ON assets(chord);
CREATE INDEX IF NOT EXISTS idx_assets_quality ON assets(quality_status, quality_score);

CREATE TABLE IF NOT EXISTS tags (
    tag TEXT PRIMARY KEY
);

CREATE TABLE IF NOT EXISTS asset_tags (
    asset_pk INTEGER NOT NULL REFERENCES assets(asset_pk) ON DELETE CASCADE,
    tag TEXT NOT NULL REFERENCES tags(tag) ON DELETE CASCADE,
    PRIMARY KEY (asset_pk, tag)
);
CREATE INDEX IF NOT EXISTS idx_asset_tags_tag ON asset_tags(tag);

CREATE TABLE IF NOT EXISTS source_files (
    pack_id TEXT NOT NULL REFERENCES packs(pack_id) ON DELETE CASCADE,
    source_file TEXT NOT NULL,
    file_type TEXT NOT NULL,
    file_size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    compiler_version TEXT NOT NULL,
    schema_version INTEGER NOT NULL,
    PRIMARY KEY (pack_id, source_file)
);

CREATE TABLE IF NOT EXISTS build_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS asset_relations (
    asset_pk INTEGER NOT NULL REFERENCES assets(asset_pk) ON DELETE CASCADE,
    relation TEXT NOT NULL,
    target_uid TEXT NOT NULL,
    PRIMARY KEY (asset_pk, relation, target_uid)
);
"""

_FTS_SQL = """
CREATE VIRTUAL TABLE IF NOT EXISTS assets_fts USING fts5(
    name, description, instrument, category, tags, reuse_notes
);
"""


def create_schema(conn: sqlite3.Connection, *, fts_available: bool = True) -> None:
    """Create catalog tables if they do not exist."""
    conn.executescript(_SCHEMA_SQL)
    if fts_available:
        conn.execute(_FTS_SQL)
    conn.commit()


def get_build_state(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    """Read one build_state value."""
    row = conn.execute("SELECT value FROM build_state WHERE key = ?", (key,)).fetchone()
    return str(row["value"]) if row is not None else default


def set_build_state(conn: sqlite3.Connection, key: str, value: str) -> None:
    """Write one build_state value."""
    conn.execute(
        "INSERT INTO build_state(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
