"""Atomic SQLite catalog compiler with incremental pack rebuilds."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import db
from .diagnostics import PackDiagnostic, PackNotFoundError, PackValidationError
from .loader import (
    LoadedAsset,
    LoadedPack,
    SourceFileState,
    SourceScan,
    load_pack,
    scan_source_files,
)
from .models import Asset
from .paths import cache_dir as default_cache_dir
from .registry import PackRegistry, RegisteredPack
from .sources import resolve_source

__all__ = ["CompileResult", "PackCompiler"]


@dataclass(frozen=True)
class CompileResult:
    """Outcome of a catalog compile."""

    catalog_path: Path
    catalog_generation: int
    built: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    warnings: list[PackDiagnostic] = field(default_factory=list)


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


def _as_positive_float(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if number > 0 else None


def _as_positive_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if value > 0 else None


def _as_str(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _bool_int(value: bool | None) -> int | None:
    return None if value is None else (1 if value else 0)


def _combined_fingerprint(scan: SourceScan, entry: RegisteredPack, root: Path) -> str:
    payload = _json(
        {
            "metadata": scan.fingerprint,
            "source": entry.source,
            "source_type": entry.source_type,
            "revision": entry.revision,
            "enabled": entry.enabled,
            "priority": entry.priority,
            "root": str(root),
            "compiler_version": db.COMPILER_VERSION,
            "schema_version": db.DB_SCHEMA_VERSION,
        }
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _disabled_fingerprint(entry: RegisteredPack, root: Path) -> str:
    payload = _json(
        {
            "disabled": True,
            "source": entry.source,
            "source_type": entry.source_type,
            "revision": entry.revision,
            "priority": entry.priority,
            "root": str(root),
            "compiler_version": db.COMPILER_VERSION,
            "schema_version": db.DB_SCHEMA_VERSION,
        }
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _entry_root(entry: RegisteredPack, registry: PackRegistry, cache_dir: Path) -> Path:
    if entry.source_type == "local":
        path = Path(entry.source).expanduser()
        if not path.is_absolute():
            path = registry.config_dir / path
        return path.resolve()
    return resolve_source(
        entry.source,
        source_type=entry.source_type,
        revision=entry.revision,
        cache_dir=cache_dir,
    )


def _delete_fts_for_pack(conn: sqlite3.Connection, pack_id: str, fts_available: bool) -> None:
    if not fts_available:
        return
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='assets_fts'"
    ).fetchone()
    if exists is None:
        return
    conn.execute(
        "DELETE FROM assets_fts WHERE rowid IN (SELECT asset_pk FROM assets WHERE pack_id = ?)",
        (pack_id,),
    )


def _clear_pack_contents(conn: sqlite3.Connection, pack_id: str, fts_available: bool) -> None:
    _delete_fts_for_pack(conn, pack_id, fts_available)
    conn.execute("DELETE FROM assets WHERE pack_id = ?", (pack_id,))
    conn.execute("DELETE FROM collections WHERE pack_id = ?", (pack_id,))
    conn.execute("DELETE FROM source_files WHERE pack_id = ?", (pack_id,))
    conn.execute("DELETE FROM packs WHERE pack_id = ?", (pack_id,))


def _upsert_pack_row(
    conn: sqlite3.Connection,
    entry: RegisteredPack,
    loaded: LoadedPack | None,
    *,
    root: Path,
    manifest_path: Path,
    fingerprint: str,
    updated_at: str,
    enabled: bool,
) -> None:
    manifest = loaded.manifest if loaded is not None else None
    pack = manifest.pack if manifest is not None else None
    manifest_json = _json(manifest.model_dump(mode="json")) if manifest is not None else _json({})
    values = {
        "pack_id": entry.id,
        "name": pack.name if pack is not None else entry.id,
        "version": pack.version if pack is not None else "0",
        "description": pack.description if pack is not None else None,
        "authors": _json(pack.authors if pack is not None else []),
        "license": pack.license if pack is not None else "unknown",
        "visibility": pack.visibility if pack is not None else "private",
        "keywords": _json(pack.keywords if pack is not None else []),
        "compatibility_kit": (
            manifest.compatibility.kit
            if manifest is not None and manifest.compatibility is not None
            else None
        ),
        "source_type": entry.source_type,
        "source": entry.source,
        "revision": entry.revision,
        "enabled": 1 if enabled else 0,
        "priority": entry.priority,
        "root_path": str(root),
        "manifest_path": str(manifest_path),
        "fingerprint": fingerprint,
        "extensions": _json(manifest.extensions if manifest is not None else {}),
        "manifest_json": manifest_json,
        "updated_at": updated_at,
    }
    columns = ", ".join(values)
    placeholders = ", ".join(f":{key}" for key in values)
    updates = ", ".join(f"{key} = excluded.{key}" for key in values if key != "pack_id")
    conn.execute(
        f"INSERT INTO packs ({columns}) VALUES ({placeholders}) "
        f"ON CONFLICT(pack_id) DO UPDATE SET {updates}",
        values,
    )


def _normalized_fields(asset: Asset, loaded: LoadedAsset) -> dict[str, Any]:
    extras = asset.model_extra or {}
    music = asset.music
    audio = asset.audio
    loop = asset.loop
    quality = asset.quality
    music_key = loaded.music_key
    chord = (
        music.chord
        if music is not None and music.chord is not None
        else _as_str(extras.get("chord"))
    )
    bpm = (
        music.bpm
        if music is not None and music.bpm is not None
        else _as_positive_float(extras.get("bpm"))
    )
    bars = (
        music.bars
        if music is not None and music.bars is not None
        else _as_positive_float(extras.get("bars"))
    )
    duration = (
        audio.duration
        if audio is not None and audio.duration is not None
        else _as_positive_float(extras.get("duration"))
    )
    sample_rate = (
        audio.sample_rate
        if audio is not None and audio.sample_rate is not None
        else _as_positive_int(extras.get("sample_rate"))
    )
    channels = (
        audio.channels
        if audio is not None and audio.channels is not None
        else _as_positive_int(extras.get("channels"))
    )
    loopable = (
        loop.enabled
        if loop is not None and loop.enabled is not None
        else (extras.get("loopable") if isinstance(extras.get("loopable"), bool) else None)
    )
    qc_passed = (
        quality.qc_passed
        if quality is not None and quality.qc_passed is not None
        else (extras.get("qc_passed") if isinstance(extras.get("qc_passed"), bool) else None)
    )
    legacy_verified = extras.get("verified")
    if isinstance(legacy_verified, bool):
        verified = legacy_verified
    elif quality is not None:
        verified = quality.status == "verified"
    else:
        verified = False
    metadata = asset.model_dump(mode="json")
    for key, value in extras.items():
        metadata.setdefault(key, value)
    tags = list(asset.tags)
    return {
        "name": asset.name,
        "kind": asset.kind,
        "instrument": asset.instrument,
        "category": asset.category,
        "style": _as_str(extras.get("style")),
        "description": asset.description,
        "tags": " ".join(tags),
        "tags_json": _json(tags),
        "reuse_notes": asset.reuse_notes,
        "bpm": bpm,
        "bars": bars,
        "key": music_key,
        "chord": chord,
        "time_signature": music.time_signature if music is not None else None,
        "root_note": music.root_note if music is not None else None,
        "midi_note": music.midi_note if music is not None else None,
        "tuning_hz": music.tuning_hz if music is not None else None,
        "pitch_class": loaded.pitch_class,
        "musical_mode": loaded.musical_mode,
        "format": audio.format if audio is not None else None,
        "codec": audio.codec if audio is not None else None,
        "sample_rate": sample_rate,
        "channels": channels,
        "bit_depth": audio.bit_depth if audio is not None else None,
        "frames": audio.frames if audio is not None else None,
        "duration": duration,
        "peak_dbfs": audio.peak_dbfs if audio is not None else None,
        "rms_dbfs": audio.rms_dbfs if audio is not None else None,
        "lufs": audio.lufs if audio is not None else None,
        "dc_offset": audio.dc_offset if audio is not None else None,
        "audio_sha256": audio.sha256 if audio is not None else None,
        "loop_enabled": _bool_int(loop.enabled if loop is not None else None),
        "loop_start_frame": loop.start_frame if loop is not None else None,
        "loop_end_frame": loop.end_frame if loop is not None else None,
        "loop_crossfade_ms": loop.crossfade_ms if loop is not None else None,
        "loop_seamless": _bool_int(loop.seamless if loop is not None else None),
        "loopable": _bool_int(loopable),
        "quality_status": quality.status if quality is not None else "unknown",
        "qc_passed": _bool_int(qc_passed),
        "quality_score": quality.score if quality is not None else None,
        "verified": 1 if verified else 0,
        "music_json": _json(music.model_dump(mode="json")) if music is not None else None,
        "audio_json": _json(audio.model_dump(mode="json")) if audio is not None else None,
        "loop_json": _json(loop.model_dump(mode="json")) if loop is not None else None,
        "quality_json": _json(quality.model_dump(mode="json")) if quality is not None else None,
        "provenance_json": (
            _json(asset.provenance.model_dump(mode="json"))
            if asset.provenance is not None
            else None
        ),
        "rights_json": (
            _json(asset.rights.model_dump(mode="json")) if asset.rights is not None else None
        ),
        "metadata_json": _json(metadata),
    }


def _insert_pack_contents(
    conn: sqlite3.Connection,
    loaded: LoadedPack,
    *,
    fts_available: bool,
) -> None:
    collection_pks: dict[str, int] = {}
    for collection in loaded.collections:
        cursor = conn.execute(
            "INSERT INTO collections(pack_id, collection_id, name, description, source_file) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                loaded.id,
                collection.id,
                collection.name,
                collection.description,
                collection.source_file,
            ),
        )
        collection_pks[collection.id] = int(cursor.lastrowid or 0)
    for loaded_asset in loaded.assets:
        asset = loaded_asset.asset
        fields = _normalized_fields(asset, loaded_asset)
        columns: dict[str, Any] = {
            "uid": loaded_asset.uid,
            "pack_id": loaded.id,
            "collection_pk": collection_pks.get(loaded_asset.collection_id),
            "collection_id": loaded_asset.collection_id,
            "asset_id": loaded_asset.asset_id,
            "path": str(loaded_asset.resolved_path),
            "relative_path": loaded_asset.relative_path,
            "available": 1 if loaded_asset.available else 0,
            "sha256": loaded_asset.sha256,
            "declared_sha256": loaded_asset.declared_sha256,
            "source_file": loaded_asset.source_file,
            "source_pointer": loaded_asset.source_pointer,
            "source_line": loaded_asset.source_line,
            **fields,
        }
        column_list = ", ".join(columns)
        placeholders = ", ".join(f":{key}" for key in columns)
        cursor = conn.execute(
            f"INSERT INTO assets ({column_list}) VALUES ({placeholders})", columns
        )
        asset_pk = int(cursor.lastrowid or 0)
        for tag in dict.fromkeys(asset.tags):
            conn.execute("INSERT OR IGNORE INTO tags(tag) VALUES (?)", (tag,))
            conn.execute(
                "INSERT OR IGNORE INTO asset_tags(asset_pk, tag) VALUES (?, ?)",
                (asset_pk, tag),
            )
        if asset.provenance is not None:
            for parent in asset.provenance.parent_assets:
                conn.execute(
                    "INSERT OR IGNORE INTO asset_relations(asset_pk, relation, target_uid) "
                    "VALUES (?, 'parent', ?)",
                    (asset_pk, parent),
                )
        if fts_available:
            conn.execute(
                "INSERT INTO assets_fts(rowid, name, description, instrument, category, tags, "
                "reuse_notes) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    asset_pk,
                    asset.name,
                    asset.description or "",
                    asset.instrument or "",
                    asset.category or "",
                    " ".join(asset.tags),
                    asset.reuse_notes or "",
                ),
            )
    for state in loaded.source_files:
        _insert_source_file(conn, loaded.id, state)


def _insert_source_file(conn: sqlite3.Connection, pack_id: str, state: SourceFileState) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO source_files(pack_id, source_file, file_type, file_size, "
        "mtime_ns, sha256, compiler_version, schema_version) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            pack_id,
            state.source_file,
            state.file_type,
            state.file_size,
            state.mtime_ns,
            state.sha256,
            db.COMPILER_VERSION,
            db.DB_SCHEMA_VERSION,
        ),
    )


def _existing_db_valid(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        conn = sqlite3.connect(str(path))
    except sqlite3.DatabaseError:
        return False
    try:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if not {"packs", "build_state"} <= tables:
            return False
        row = conn.execute(
            "SELECT value FROM build_state WHERE key = 'database_schema_version'"
        ).fetchone()
        return row is not None and str(row[0]) == str(db.DB_SCHEMA_VERSION)
    except sqlite3.DatabaseError:
        return False
    finally:
        conn.close()


def _read_pack_rows(conn: sqlite3.Connection) -> dict[str, sqlite3.Row]:
    return {row["pack_id"]: row for row in conn.execute("SELECT * FROM packs").fetchall()}


class PackCompiler:
    """Compile registered packs into an atomic SQLite catalog."""

    def __init__(
        self,
        cache_dir: Path | None = None,
        *,
        db_path: Path | None = None,
    ) -> None:
        self.cache_dir = (
            Path(cache_dir).expanduser() if cache_dir is not None else default_cache_dir()
        )
        self.catalog_path = (
            Path(db_path).expanduser() if db_path is not None else self.cache_dir / "catalog.sqlite"
        )

    def _prepare_temp(self) -> tuple[sqlite3.Connection, Path, bool]:
        self.catalog_path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(
            prefix=".catalog.sqlite.", dir=str(self.catalog_path.parent)
        )
        os.close(fd)
        temp_path = Path(temp_name)
        fts_available = db.detect_fts5()
        existing_valid = _existing_db_valid(self.catalog_path)
        conn = sqlite3.connect(str(temp_path))
        conn.row_factory = sqlite3.Row
        db.configure_connection(conn)
        if existing_valid:
            source = sqlite3.connect(str(self.catalog_path))
            try:
                source.backup(conn)
            finally:
                source.close()
            db.configure_connection(conn)
        db.create_schema(conn, fts_available=fts_available)
        return conn, temp_path, fts_available

    def compile(
        self,
        registry: PackRegistry | None = None,
        *,
        pack_ids: Iterable[str] | None = None,
        force: bool = False,
    ) -> CompileResult:
        """Compile registered packs atomically, rebuilding only stale packs."""
        reg = registry or PackRegistry()
        entries_all = reg.list_packs()
        by_id = {entry.id: entry for entry in entries_all}
        selected_ids = set(pack_ids) if pack_ids is not None else None
        if selected_ids is not None:
            missing = sorted(selected_ids - set(by_id))
            if missing:
                raise PackNotFoundError(f"pack not registered: {', '.join(missing)}")
        entries = [
            entry for entry in entries_all if selected_ids is None or entry.id in selected_ids
        ]
        conn, temp_path, fts_available = self._prepare_temp()
        built: list[str] = []
        skipped: list[str] = []
        removed: list[str] = []
        warnings: list[PackDiagnostic] = []
        try:
            conn.execute("BEGIN IMMEDIATE")
            existing = _read_pack_rows(conn)
            if selected_ids is None:
                for pack_id in sorted(set(existing) - set(by_id)):
                    _clear_pack_contents(conn, pack_id, fts_available)
                    removed.append(pack_id)
            updated_at = datetime.now(UTC).isoformat(timespec="seconds")
            for entry in entries:
                root = _entry_root(entry, reg, self.cache_dir)
                stored = existing.get(entry.id)
                if not entry.enabled:
                    fp = _disabled_fingerprint(entry, root)
                    if (
                        stored is not None
                        and stored["enabled"] == 0
                        and stored["fingerprint"] == fp
                    ):
                        skipped.append(entry.id)
                        continue
                    loaded_disabled: LoadedPack | None = None
                    try:
                        loaded_disabled = load_pack(root)
                    except PackValidationError:
                        loaded_disabled = None
                    if stored is None and loaded_disabled is None:
                        continue
                    if loaded_disabled is not None:
                        manifest_path = loaded_disabled.manifest_path
                    else:
                        assert stored is not None
                        manifest_path = Path(str(stored["manifest_path"]))
                    _clear_pack_contents(conn, entry.id, fts_available)
                    _upsert_pack_row(
                        conn,
                        entry,
                        loaded_disabled,
                        root=root,
                        manifest_path=manifest_path,
                        fingerprint=fp,
                        updated_at=updated_at,
                        enabled=False,
                    )
                    built.append(entry.id)
                    continue
                scan = scan_source_files(root)
                fp = _combined_fingerprint(scan, entry, root)
                if (
                    not force
                    and stored is not None
                    and stored["fingerprint"] == fp
                    and stored["enabled"] == 1
                ):
                    skipped.append(entry.id)
                    continue
                loaded = load_pack(root)
                if loaded.id != entry.id:
                    raise PackValidationError(
                        [
                            PackDiagnostic(
                                code="PACK_ID_MISMATCH",
                                severity="error",
                                source_file="pack.toml",
                                message=(
                                    f"manifest pack id {loaded.id!r} does not match "
                                    f"registered id {entry.id!r}"
                                ),
                            )
                        ]
                    )
                _clear_pack_contents(conn, entry.id, fts_available)
                _upsert_pack_row(
                    conn,
                    entry,
                    loaded,
                    root=root,
                    manifest_path=loaded.manifest_path,
                    fingerprint=fp,
                    updated_at=updated_at,
                    enabled=True,
                )
                _insert_pack_contents(conn, loaded, fts_available=fts_available)
                built.append(entry.id)
                warnings.extend(loaded.diagnostics)
            generation_text = db.get_build_state(conn, "catalog_generation", "0") or "0"
            generation = int(generation_text) + 1
            db.set_build_state(conn, "database_schema_version", str(db.DB_SCHEMA_VERSION))
            db.set_build_state(conn, "pack_compiler_version", db.COMPILER_VERSION)
            db.set_build_state(conn, "catalog_generation", str(generation))
            db.set_build_state(conn, "built_at", updated_at)
            conn.commit()
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            conn.close()
            for suffix in ("-wal", "-shm"):
                sidecar = Path(f"{self.catalog_path}{suffix}")
                try:
                    sidecar.unlink()
                except OSError:
                    pass
            os.replace(temp_path, self.catalog_path)
        except BaseException:
            try:
                conn.rollback()
            except sqlite3.DatabaseError:
                pass
            try:
                conn.close()
            except sqlite3.DatabaseError:
                pass
            for path in (
                temp_path,
                Path(f"{temp_path}-wal"),
                Path(f"{temp_path}-shm"),
            ):
                try:
                    path.unlink()
                except OSError:
                    pass
            raise
        return CompileResult(
            catalog_path=self.catalog_path,
            catalog_generation=generation,
            built=built,
            skipped=skipped,
            removed=removed,
            warnings=warnings,
        )

    # Explicit CLI/SDK alias.
    build = compile

    def is_stale(self, registry: PackRegistry | None = None) -> bool:
        """Return True when the catalog needs a rebuild for the registry state."""
        reg = registry or PackRegistry()
        if not _existing_db_valid(self.catalog_path):
            return True
        entries = reg.list_packs()
        conn = sqlite3.connect(str(self.catalog_path))
        conn.row_factory = sqlite3.Row
        try:
            stored = _read_pack_rows(conn)
            state_schema = db.get_build_state(conn, "database_schema_version")
            state_compiler = db.get_build_state(conn, "pack_compiler_version")
            if state_schema != str(db.DB_SCHEMA_VERSION):
                return True
            if state_compiler != db.COMPILER_VERSION:
                return True
        finally:
            conn.close()
        if set(stored) != {entry.id for entry in entries}:
            return True
        for entry in entries:
            row = stored[entry.id]
            try:
                root = _entry_root(entry, reg, self.cache_dir)
            except (OSError, ValueError):
                return True
            if not entry.enabled:
                if row["enabled"] != 0:
                    return True
                if row["fingerprint"] != _disabled_fingerprint(entry, root):
                    return True
                continue
            if row["enabled"] != 1:
                return True
            try:
                scan = scan_source_files(root)
            except PackValidationError:
                return True
            if row["fingerprint"] != _combined_fingerprint(scan, entry, root):
                return True
        return False

    def clean(self) -> None:
        """Remove the catalog and its SQLite sidecar files."""
        for suffix in ("", "-wal", "-shm"):
            path = Path(f"{self.catalog_path}{suffix}")
            try:
                path.unlink()
            except OSError:
                pass
