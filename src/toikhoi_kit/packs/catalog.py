"""Read/query API for the compiled pack catalog."""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from pathlib import Path
from typing import Any

from ..theory import parse_key
from . import db
from .compiler import PackCompiler
from .diagnostics import PackNotFoundError, StaleCatalogError
from .registry import PackRegistry
from .search import SearchHit, SearchQuery, SearchResult

__all__ = ["AssetResolver", "Catalog"]


def _fts_quote(token: str) -> str:
    return '"' + token.replace('"', '""') + '"'


def _like_pattern(token: str) -> str:
    escaped = token.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped.lower()}%"


def _bool_from_db(value: Any) -> bool | None:
    if value is None:
        return None
    return bool(value)


class Catalog:
    """Search and resolve assets from ``catalog.sqlite``."""

    def __init__(
        self,
        cache_dir: Path | None = None,
        *,
        registry: PackRegistry | None = None,
        freshness: str | None = None,
        db_path: Path | None = None,
    ) -> None:
        self.cache_dir = Path(cache_dir).expanduser() if cache_dir is not None else None
        if db_path is not None:
            self.db_path = Path(db_path).expanduser()
        elif self.cache_dir is not None:
            self.db_path = self.cache_dir / "catalog.sqlite"
        else:
            from .paths import cache_dir as default_cache_dir

            self.cache_dir = default_cache_dir()
            self.db_path = self.cache_dir / "catalog.sqlite"
        if self.cache_dir is None:
            self.cache_dir = self.db_path.parent
        self.registry = registry
        self.freshness_override = freshness
        if freshness is not None and freshness not in ("auto", "strict", "manual"):
            raise ValueError("freshness must be auto, strict or manual")

    @property
    def exists(self) -> bool:
        """Whether the catalog database file exists."""
        return self.db_path.is_file()

    @property
    def freshness(self) -> str:
        """Effective freshness mode."""
        if self.freshness_override is not None:
            return self.freshness_override
        return (self.registry or PackRegistry()).freshness

    @property
    def catalog_generation(self) -> int:
        """Current catalog generation (0 when no catalog exists)."""
        if not self.exists:
            return 0
        conn = db.connect(self.db_path)
        try:
            value = db.get_build_state(conn, "catalog_generation", "0") or "0"
            return int(value)
        except (sqlite3.DatabaseError, ValueError):
            return 0
        finally:
            conn.close()

    def ensure_fresh(self, force: bool = False) -> None:
        """Ensure the catalog matches registered packs according to freshness mode."""
        reg = self.registry or PackRegistry()
        mode = self.freshness
        compiler = PackCompiler(self.cache_dir, db_path=self.db_path)
        if mode == "manual":
            if not self.exists:
                raise PackNotFoundError("catalog has not been built")
            if force:
                compiler.compile(reg, force=True)
            return
        stale = not self.exists or compiler.is_stale(reg)
        if mode == "strict":
            if stale and not force:
                raise StaleCatalogError("catalog is stale; rebuild it explicitly")
            if force:
                compiler.compile(reg, force=True)
            return
        if stale or force:
            compiler.compile(reg, force=force)

    def _connection(self) -> sqlite3.Connection:
        self.ensure_fresh()
        return db.connect(self.db_path)

    def _fts_table_exists(self, conn: sqlite3.Connection) -> bool:
        if not db.detect_fts5():
            return False
        row = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='assets_fts'"
        ).fetchone()
        return row is not None

    def search(
        self,
        query: SearchQuery | None = None,
        **kwargs: Any,
    ) -> SearchResult:
        """Search assets with structured filters and safe plain-text FTS."""
        if query is not None and kwargs:
            raise ValueError("pass either a SearchQuery or keyword filters, not both")
        if query is None:
            query = SearchQuery(**kwargs)
        if isinstance(query, dict):
            query = SearchQuery.model_validate(query)
        conn = self._connection()
        try:
            generation = int(db.get_build_state(conn, "catalog_generation", "0") or "0")
            use_fts = bool(query.text and query.text.split()) and self._fts_table_exists(conn)
            try:
                rows = self._search_rows(conn, query, use_fts=use_fts)
            except sqlite3.OperationalError:
                if not use_fts:
                    raise
                rows = self._search_rows(conn, query, use_fts=False)
            candidates: list[tuple[float, int, str, SearchHit]] = []
            for row in rows:
                available = Path(row["path"]).is_file()
                if query.available is not None and available != query.available:
                    continue
                score, reasons = self._score_row(row, query)
                hit = self._row_to_hit(row, score, reasons, available=available)
                priority = int(row["pack_priority"]) if row["pack_priority"] is not None else 100
                candidates.append((score, priority, hit.uid, hit))
            candidates.sort(key=lambda item: (-item[0], item[1], item[2]))
            total = len(candidates)
            page = candidates[query.offset : query.offset + query.limit]
            results = [item[3] for item in page]
            return SearchResult(
                catalog_generation=generation,
                query=query.model_dump(mode="json", exclude_none=True),
                total=total,
                limit=query.limit,
                offset=query.offset,
                results=results,
            )
        finally:
            conn.close()

    def _search_rows(
        self, conn: sqlite3.Connection, query: SearchQuery, *, use_fts: bool
    ) -> list[sqlite3.Row]:
        where: list[str] = ["p.enabled = 1"]
        params: list[Any] = []
        if query.pack_ids:
            marks = ", ".join("?" for _ in query.pack_ids)
            where.append(f"s.pack_id IN ({marks})")
            params.extend(query.pack_ids)
        if query.collection_ids:
            marks = ", ".join("?" for _ in query.collection_ids)
            where.append(f"s.collection_id IN ({marks})")
            params.extend(query.collection_ids)
        if query.kind is not None:
            where.append("LOWER(s.kind) = LOWER(?)")
            params.append(query.kind)
        if query.instrument is not None:
            where.append("LOWER(COALESCE(s.instrument, '')) = LOWER(?)")
            params.append(query.instrument)
        if query.category is not None:
            where.append("LOWER(COALESCE(s.category, '')) = LOWER(?)")
            params.append(query.category)
        if query.chord is not None:
            where.append("LOWER(COALESCE(s.chord, '')) = LOWER(?)")
            params.append(query.chord)
        if query.bpm is not None:
            where.append("s.bpm IS NOT NULL AND s.bpm BETWEEN ? AND ?")
            params.extend([query.bpm - query.bpm_tolerance, query.bpm + query.bpm_tolerance])
        if query.key is not None:
            try:
                parsed = parse_key(query.key)
            except (ValueError, TypeError):
                parsed = None
            if parsed is not None:
                where.append("s.pitch_class = ? AND s.musical_mode = ?")
                params.extend([parsed.tonic_pc, parsed.mode])
            else:
                where.append("LOWER(COALESCE(s.key, '')) = LOWER(?)")
                params.append(query.key)
        tags = list(dict.fromkeys(query.tags))
        for tag in tags:
            where.append(
                "EXISTS (SELECT 1 FROM asset_tags at WHERE at.asset_pk = s.asset_pk "
                "AND LOWER(at.tag) = LOWER(?))"
            )
            params.append(tag)
        if query.verified is not None:
            where.append("COALESCE(s.verified, 0) = ?")
            params.append(1 if query.verified else 0)
        if query.qc_passed is not None:
            where.append("COALESCE(s.qc_passed, 0) = ?")
            params.append(1 if query.qc_passed else 0)
        if query.loopable is not None:
            where.append("COALESCE(s.loopable, 0) = ?")
            params.append(1 if query.loopable else 0)
        tokens = query.text.split() if query.text else []
        if tokens:
            if use_fts:
                fts_query = " OR ".join(_fts_quote(token) for token in tokens)
                where.append(
                    "s.asset_pk IN (SELECT rowid FROM assets_fts WHERE assets_fts MATCH ?)"
                )
                params.append(fts_query)
            else:
                expr = (
                    "LOWER(COALESCE(s.name, '') || ' ' || COALESCE(s.description, '') || ' ' || "
                    "COALESCE(s.instrument, '') || ' ' || COALESCE(s.category, '') || ' ' || "
                    "COALESCE(s.tags, '') || ' ' || COALESCE(s.reuse_notes, '') || ' ' || "
                    "COALESCE(s.asset_id, ''))"
                )
                token_clauses: list[str] = []
                for token in tokens:
                    token_clauses.append(f"{expr} LIKE ? ESCAPE '\\'")
                    params.append(_like_pattern(token))
                where.append("(" + " OR ".join(token_clauses) + ")")
        sql = (
            "SELECT s.*, p.priority AS pack_priority FROM assets s "
            "JOIN packs p ON p.pack_id = s.pack_id WHERE " + " AND ".join(where)
        )
        return conn.execute(sql, params).fetchall()

    def _score_row(self, row: sqlite3.Row, query: SearchQuery) -> tuple[float, list[str]]:
        score = 0.0
        reasons: list[str] = []

        def add(points: float, reason: str) -> None:
            nonlocal score
            score += points
            if reason not in reasons:
                reasons.append(reason)

        tags = json.loads(row["tags_json"] or "[]")
        name = (row["name"] or "").lower()
        asset_id = (row["asset_id"] or "").lower()
        instrument = (row["instrument"] or "").lower()
        category = (row["category"] or "").lower()
        description = (row["description"] or "").lower()
        reuse_notes = (row["reuse_notes"] or "").lower()
        if query.text:
            for raw_token in query.text.split():
                token = raw_token.lower()
                if token in name:
                    add(3, f"name:{raw_token}")
                if token in asset_id:
                    add(2, f"asset_id:{raw_token}")
                for tag in tags:
                    if token in tag.lower():
                        add(2, f"tag:{tag}")
                if token in instrument:
                    add(2, f"instrument:{raw_token}")
                if token in category:
                    add(2, f"category:{raw_token}")
                if token in description:
                    add(1, f"text:description:{raw_token}")
                if token in reuse_notes:
                    add(1, f"text:reuse_notes:{raw_token}")
        if query.pack_ids:
            add(1, f"pack:{row['pack_id']}")
        if query.collection_ids:
            add(1, f"collection:{row['collection_id']}")
        if query.kind is not None:
            add(1, f"kind:{query.kind}")
        if query.instrument is not None:
            add(2, f"instrument:{query.instrument}")
        if query.category is not None:
            add(1, f"category:{query.category}")
        if query.bpm is not None and row["bpm"] is not None:
            if abs(float(row["bpm"]) - query.bpm) <= 1e-9:
                add(3, "bpm:exact")
            else:
                add(1, "bpm:tolerance")
        if query.key is not None:
            if (row["key"] or "").lower() == query.key.lower():
                add(2, "key:exact")
            else:
                add(2, "key:enharmonic")
        if query.chord is not None:
            add(1, f"chord:{query.chord}")
        for tag in dict.fromkeys(query.tags):
            add(1, f"tag:{tag}")
        if query.verified is not None:
            add(1, f"verified:{str(query.verified).lower()}")
        if query.qc_passed is not None:
            add(1, f"qc_passed:{str(query.qc_passed).lower()}")
        if query.loopable is not None:
            add(1, f"loopable:{str(query.loopable).lower()}")
        if query.available is not None:
            add(1, f"available:{str(query.available).lower()}")
        return score, reasons

    def _row_to_hit(
        self,
        row: sqlite3.Row,
        score: float,
        reasons: list[str],
        *,
        available: bool,
    ) -> SearchHit:
        return SearchHit(
            uid=row["uid"],
            id=row["uid"],
            pack_id=row["pack_id"],
            asset_id=row["asset_id"],
            collection_id=row["collection_id"],
            name=row["name"],
            kind=row["kind"],
            instrument=row["instrument"],
            category=row["category"],
            tags=json.loads(row["tags_json"] or "[]"),
            bpm=row["bpm"],
            key=row["key"],
            chord=row["chord"],
            available=available,
            path=row["path"],
            source_file=row["source_file"],
            source_pointer=row["source_pointer"],
            source_line=row["source_line"],
            score=score,
            match_reasons=reasons,
            metadata=json.loads(row["metadata_json"] or "{}"),
        )

    def _fetch_row(self, conn: sqlite3.Connection, uid: str) -> sqlite3.Row | None:
        return conn.execute(
            "SELECT s.*, p.name AS pack_name, p.version AS pack_version, "
            "p.priority AS pack_priority, p.root_path AS pack_root "
            "FROM assets s JOIN packs p ON p.pack_id = s.pack_id WHERE s.uid = ?",
            (uid,),
        ).fetchone()

    def get_asset(self, uid: str) -> dict[str, Any] | None:
        """Return full asset metadata and catalog fields for a UID."""
        conn = self._connection()
        try:
            row = self._fetch_row(conn, uid)
            if row is None:
                return None
            metadata = json.loads(row["metadata_json"] or "{}")
            info: dict[str, Any] = {
                "uid": row["uid"],
                "id": row["uid"],
                "pack_id": row["pack_id"],
                "asset_id": row["asset_id"],
                "collection_id": row["collection_id"],
                "name": row["name"],
                "kind": row["kind"],
                "path": row["path"],
                "relative_path": row["relative_path"],
                "available": Path(row["path"]).is_file(),
                "sha256": row["sha256"],
                "declared_sha256": row["declared_sha256"],
                "instrument": row["instrument"],
                "category": row["category"],
                "style": row["style"],
                "description": row["description"],
                "tags": json.loads(row["tags_json"] or "[]"),
                "reuse_notes": row["reuse_notes"],
                "bpm": row["bpm"],
                "bars": row["bars"],
                "key": row["key"],
                "chord": row["chord"],
                "pitch_class": row["pitch_class"],
                "musical_mode": row["musical_mode"],
                "duration": row["duration"],
                "sample_rate": row["sample_rate"],
                "channels": row["channels"],
                "quality_status": row["quality_status"],
                "quality_score": row["quality_score"],
                "qc_passed": _bool_from_db(row["qc_passed"]),
                "verified": bool(row["verified"]),
                "loopable": _bool_from_db(row["loopable"]),
                "source_file": row["source_file"],
                "source_pointer": row["source_pointer"],
                "source_line": row["source_line"],
                "metadata": metadata,
                "pack": {
                    "id": row["pack_id"],
                    "name": row["pack_name"],
                    "version": row["pack_version"],
                    "priority": row["pack_priority"],
                },
            }
            for key, value in metadata.items():
                if key not in info:
                    info[key] = value
            return info
        finally:
            conn.close()

    def get_sample(self, uid: str) -> dict[str, Any] | None:
        """Compatibility alias for get_asset."""
        return self.get_asset(uid)

    def source(self, uid: str) -> dict[str, Any]:
        """Return source navigation fields and absolute source path for a UID."""
        conn = self._connection()
        try:
            row = self._fetch_row(conn, uid)
            if row is None:
                raise PackNotFoundError(f"unknown asset uid: {uid}")
            root = Path(row["pack_root"])
            return {
                "source_file": row["source_file"],
                "source_pointer": row["source_pointer"],
                "source_line": row["source_line"],
                "source_path": str((root / row["source_file"]).resolve()),
            }
        finally:
            conn.close()

    def sample_path(self, uid: str, *, require_available: bool = True) -> Path:
        """Return the absolute resolved local file path for a UID."""
        conn = self._connection()
        try:
            row = self._fetch_row(conn, uid)
            if row is None:
                raise PackNotFoundError(f"unknown asset uid: {uid}")
            path = Path(row["path"])
            if require_available and not path.is_file():
                raise PackNotFoundError(f"asset file is unavailable: {uid} ({path})")
            return path
        finally:
            conn.close()

    def asset_path(self, uid: str, *, require_available: bool = True) -> Path:
        """Alias for sample_path."""
        return self.sample_path(uid, require_available=require_available)

    def packs(self) -> list[dict[str, Any]]:
        """Return catalog rows for registered packs."""
        conn = self._connection()
        try:
            rows = conn.execute("SELECT * FROM packs ORDER BY priority ASC, pack_id ASC").fetchall()
            result: list[dict[str, Any]] = []
            for row in rows:
                item = dict(row)
                for key in ("authors", "keywords", "extensions", "manifest_json"):
                    item[key] = json.loads(item[key] or "{}")
                item["enabled"] = bool(item["enabled"])
                result.append(item)
            return result
        finally:
            conn.close()

    def stats(self) -> dict[str, Any]:
        """Return basic catalog counts."""
        conn = self._connection()
        try:
            counts: dict[str, Any] = {}
            for table in ("packs", "collections", "assets", "tags"):
                row = conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()
                counts[table] = int(row["n"])
            by_kind = {
                row["kind"]: int(row["n"])
                for row in conn.execute(
                    "SELECT kind, COUNT(*) AS n FROM assets GROUP BY kind ORDER BY kind"
                ).fetchall()
            }
            by_quality = {
                row["quality_status"] or "unknown": int(row["n"])
                for row in conn.execute(
                    "SELECT quality_status, COUNT(*) AS n FROM assets "
                    "GROUP BY quality_status ORDER BY quality_status"
                ).fetchall()
            }
            counts["by_kind"] = by_kind
            counts["by_quality_status"] = by_quality
            counts["catalog_generation"] = self.catalog_generation
            return counts
        finally:
            conn.close()


class AssetResolver:
    """Resolve asset UIDs to metadata, sources and local paths."""

    def __init__(
        self,
        catalog: Catalog | None = None,
        *,
        cache_dir: Path | None = None,
        registry: PackRegistry | None = None,
    ) -> None:
        self.catalog = catalog or Catalog(cache_dir, registry=registry)

    def get(self, uid: str) -> dict[str, Any] | None:
        """Fetch asset metadata by UID."""
        return self.catalog.get_asset(uid)

    def require(self, uid: str) -> dict[str, Any]:
        """Fetch asset metadata or raise PackNotFoundError."""
        info = self.catalog.get_asset(uid)
        if info is None:
            raise PackNotFoundError(f"unknown asset uid: {uid}")
        return info

    def path(self, uid: str, *, require_available: bool = True) -> Path:
        """Resolve an asset UID to its absolute local path."""
        return self.catalog.sample_path(uid, require_available=require_available)

    resolve = path

    def source(self, uid: str) -> dict[str, Any]:
        """Return source navigation fields for a UID."""
        return self.catalog.source(uid)

    def is_available(self, uid: str) -> bool:
        """Whether the asset exists in the catalog and its file is present."""
        try:
            return self.catalog.sample_path(uid).is_file()
        except PackNotFoundError:
            return False

    def verify(self, uid: str) -> dict[str, Any]:
        """Check local file presence and recorded SHA-256 for a UID."""
        info = self.require(uid)
        path = Path(info["path"])
        exists = path.is_file()
        expected = info.get("declared_sha256")
        actual: str | None = None
        if exists:
            digest = hashlib.sha256()
            with path.open("rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(chunk)
            actual = digest.hexdigest()
        if not exists:
            ok = False
            message = "asset file is missing"
        elif expected and actual != expected:
            ok = False
            message = "sha256 mismatch"
        else:
            ok = True
            message = "ok"
        return {
            "uid": uid,
            "ok": ok,
            "available": exists,
            "expected_sha256": expected,
            "actual_sha256": actual,
            "message": message,
        }

    def fetch(self, uid: str, out_dir: str | Path, *, verify: bool = True) -> Path:
        """Copy an available asset into ``out_dir``, verifying its hash."""
        info = self.require(uid)
        source = self.path(uid)
        if verify:
            result = self.verify(uid)
            if not result["ok"]:
                raise ValueError(f"cannot fetch {uid}: {result['message']}")
        out = Path(out_dir).expanduser()
        out.mkdir(parents=True, exist_ok=True)
        destination = out / Path(info["path"]).name
        shutil.copyfile(source, destination)
        return destination
