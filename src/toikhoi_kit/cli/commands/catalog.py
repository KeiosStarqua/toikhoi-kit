"""Compiled catalog CLI commands."""

# ruff: noqa: BLE001, TC004

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING, Any

import typer

if TYPE_CHECKING:
    from ...packs import (
        Catalog,
        CompileResult,
        PackCompiler,
        PackRegistry,
        PackValidationError,
    )
    from ...packs import db as pack_db

_PACK_EXPORTS = {
    "Catalog",
    "CompileResult",
    "PackCompiler",
    "PackRegistry",
    "PackValidationError",
}


def _load_runtime() -> None:
    if "pack_db" in globals():
        return
    from ... import packs
    from ...packs import db as pack_db

    globals().update({name: getattr(packs, name) for name in _PACK_EXPORTS})
    globals()["pack_db"] = pack_db


from .._pack_support import (
    CliError,
    _emit,
    _fail_structured,
    _raise_for_exception,
)

catalog_app = typer.Typer(no_args_is_help=True, help="Compiled SQLite pack catalog.")

_REQUIRED_TABLES = {
    "packs",
    "collections",
    "assets",
    "tags",
    "asset_tags",
    "source_files",
    "build_state",
    "asset_relations",
}


def _verify_catalog_db(catalog_path: Path) -> dict[str, Any]:
    _load_runtime()
    if not catalog_path.is_file():
        return {
            "ok": False,
            "exists": False,
            "catalog_path": str(catalog_path),
            "checks": {},
            "errors": [{"code": "catalog_missing", "message": "catalog database does not exist"}],
        }
    errors: list[dict[str, Any]] = []
    checks: dict[str, Any] = {}
    conn = sqlite3.connect(str(catalog_path))
    conn.row_factory = sqlite3.Row
    try:
        try:
            rows = [row[0] for row in conn.execute("PRAGMA integrity_check").fetchall()]
            integrity_ok = rows == ["ok"]
            checks["integrity_check"] = {"ok": integrity_ok, "result": rows}
            if not integrity_ok:
                errors.append(
                    {
                        "code": "sqlite_integrity_check",
                        "message": "SQLite integrity_check failed",
                        "details": rows,
                    }
                )
        except sqlite3.DatabaseError as exc:
            checks["integrity_check"] = {"ok": False, "result": [str(exc)]}
            errors.append({"code": "sqlite_error", "message": str(exc)})
        try:
            fk_rows = [dict(row) for row in conn.execute("PRAGMA foreign_key_check").fetchall()]
            checks["foreign_keys"] = {"ok": not fk_rows, "violations": fk_rows}
            if fk_rows:
                errors.append(
                    {
                        "code": "foreign_key_violation",
                        "message": "foreign_key_check reported violations",
                        "details": fk_rows,
                    }
                )
        except sqlite3.DatabaseError as exc:
            checks["foreign_keys"] = {"ok": False, "error": str(exc)}
            errors.append({"code": "sqlite_error", "message": str(exc)})
        try:
            tables = {
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
        except sqlite3.DatabaseError as exc:
            tables = set()
            errors.append({"code": "sqlite_error", "message": str(exc)})
        missing_tables = sorted(_REQUIRED_TABLES - tables)
        checks["tables"] = {"ok": not missing_tables, "missing": missing_tables}
        if missing_tables:
            errors.append(
                {
                    "code": "missing_tables",
                    "message": f"catalog is missing tables: {', '.join(missing_tables)}",
                }
            )
        fts_available = pack_db.detect_fts5()
        fts_present = "assets_fts" in tables
        fts_check: dict[str, Any] = {"available": fts_available, "table": fts_present}
        if fts_available and not fts_present:
            errors.append(
                {
                    "code": "fts_missing",
                    "message": "FTS5 is available but assets_fts table is missing",
                }
            )
        if fts_present:
            try:
                fts_count = int(conn.execute("SELECT COUNT(*) FROM assets_fts").fetchone()[0])
                asset_count = (
                    int(conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0])
                    if "assets" in tables
                    else 0
                )
                fts_check["assets_fts_rows"] = fts_count
                fts_check["assets_rows"] = asset_count
                if fts_count != asset_count:
                    errors.append(
                        {
                            "code": "fts_count_mismatch",
                            "message": (
                                f"assets_fts has {fts_count} rows but assets has {asset_count}"
                            ),
                        }
                    )
                try:
                    conn.execute("INSERT INTO assets_fts(assets_fts) VALUES('integrity-check')")
                    fts_check["integrity_check"] = "ok"
                except sqlite3.DatabaseError as exc:
                    fts_check["integrity_check"] = str(exc)
                    errors.append({"code": "fts_error", "message": str(exc)})
            except sqlite3.DatabaseError as exc:
                fts_check["error"] = str(exc)
                errors.append({"code": "fts_error", "message": str(exc)})
        checks["fts5"] = fts_check
        counts: dict[str, Any] = {}
        for table in ("packs", "collections", "assets", "tags", "source_files"):
            if table in tables:
                row = conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()
                counts[table] = int(row["n"])
        checks["counts"] = counts
        generation: int | None = None
        schema_version: str | None = None
        if "build_state" in tables:
            row = conn.execute(
                "SELECT value FROM build_state WHERE key = 'catalog_generation'"
            ).fetchone()
            if row is not None:
                try:
                    generation = int(row[0])
                except (TypeError, ValueError):
                    errors.append(
                        {"code": "invalid_generation", "message": "catalog_generation is not int"}
                    )
            else:
                errors.append(
                    {"code": "missing_generation", "message": "catalog_generation is missing"}
                )
            row = conn.execute(
                "SELECT value FROM build_state WHERE key = 'database_schema_version'"
            ).fetchone()
            schema_version = str(row[0]) if row is not None else None
            checks["schema_version"] = schema_version
            if schema_version != str(pack_db.DB_SCHEMA_VERSION):
                errors.append(
                    {
                        "code": "incompatible_schema",
                        "message": (
                            f"catalog database schema {schema_version!r} does not match "
                            f"{pack_db.DB_SCHEMA_VERSION!r}"
                        ),
                    }
                )
        checks["catalog_generation"] = generation
    except sqlite3.DatabaseError as exc:
        errors.append({"code": "sqlite_error", "message": str(exc)})
    finally:
        conn.close()
    return {
        "ok": not errors,
        "exists": True,
        "catalog_path": str(catalog_path),
        "checks": checks,
        "errors": errors,
    }


def _compile_payload(result: CompileResult) -> dict[str, Any]:
    return {
        "catalog_path": str(result.catalog_path),
        "catalog_generation": result.catalog_generation,
        "built": result.built,
        "skipped": result.skipped,
        "removed": result.removed,
        "warnings": [d.as_dict() for d in result.warnings],
    }


def _compile_failed(exc: PackValidationError, *, as_json: bool):
    _fail_structured(
        "compile_failed",
        str(exc),
        as_json=as_json,
        exit_code=6,
        suggestion="Fix the pack source diagnostics and rebuild.",
        details=[d.as_dict() for d in exc.diagnostics],
    )


@catalog_app.command("info")
def catalog_info(as_json: bool = typer.Option(False, "--json")) -> None:
    """Show catalog path, generation, counts and freshness."""
    _load_runtime()
    try:
        registry = PackRegistry()
        catalog = Catalog(registry=registry)
        catalog.ensure_fresh()
        stats = catalog.stats()
        compiler = PackCompiler(catalog.cache_dir, db_path=catalog.db_path)
        stale = compiler.is_stale(registry)
        generation = stats.get("catalog_generation", catalog.catalog_generation)
        data = {
            "catalog_path": str(catalog.db_path),
            "exists": catalog.exists,
            "catalog_generation": generation,
            "generation": generation,
            "freshness": catalog.freshness,
            "stale": stale,
            "packs": stats.get("packs", 0),
            "collections": stats.get("collections", 0),
            "assets": stats.get("assets", 0),
            "tags": stats.get("tags", 0),
            "by_kind": stats.get("by_kind", {}),
            "by_quality_status": stats.get("by_quality_status", {}),
        }
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json)
    human = [
        f"catalog: {data['catalog_path']}",
        (
            f"generation: {data['catalog_generation']}  freshness: {data['freshness']} "
            f"stale: {data['stale']}"
        ),
        (
            f"packs: {data['packs']}  collections: {data['collections']} "
            f"assets: {data['assets']}  tags: {data['tags']}"
        ),
    ]
    _emit(data, human, as_json)


@catalog_app.command("stats")
def catalog_stats(as_json: bool = typer.Option(False, "--json")) -> None:
    """Count assets by pack, collection, kind, quality and availability."""
    _load_runtime()
    try:
        registry = PackRegistry()
        catalog = Catalog(registry=registry)
        stats = catalog.stats()
        conn = sqlite3.connect(str(catalog.db_path))
        try:
            by_pack = {
                row[0]: int(row[1])
                for row in conn.execute(
                    "SELECT p.pack_id, COUNT(a.asset_pk) FROM packs p "
                    "LEFT JOIN assets a ON a.pack_id = p.pack_id "
                    "GROUP BY p.pack_id ORDER BY p.pack_id"
                ).fetchall()
            }
            by_collection = {
                f"{row[0]}:{row[1]}": int(row[2])
                for row in conn.execute(
                    "SELECT c.pack_id, c.collection_id, COUNT(a.asset_pk) "
                    "FROM collections c LEFT JOIN assets a "
                    "ON a.pack_id = c.pack_id AND a.collection_id = c.collection_id "
                    "GROUP BY c.pack_id, c.collection_id "
                    "ORDER BY c.pack_id, c.collection_id"
                ).fetchall()
            }
            availability = {"available": 0, "missing": 0}
            for (asset_path,) in conn.execute("SELECT path FROM assets").fetchall():
                if Path(asset_path).is_file():
                    availability["available"] += 1
                else:
                    availability["missing"] += 1
        finally:
            conn.close()
        data = {
            **stats,
            "by_pack": by_pack,
            "by_collection": by_collection,
            "availability": availability,
            "available": availability["available"],
            "missing": availability["missing"],
            "catalog_path": str(catalog.db_path),
        }
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json)
    human = [
        (
            f"packs: {data['packs']}  collections: {data['collections']} "
            f"assets: {data['assets']}  tags: {data['tags']}"
        ),
        f"available: {data['available']}  missing: {data['missing']}",
        f"by_kind: {data['by_kind']}",
        f"by_quality_status: {data['by_quality_status']}",
    ]
    _emit(data, human, as_json)


@catalog_app.command("path")
def catalog_path(as_json: bool = typer.Option(False, "--json")) -> None:
    """Print the catalog.sqlite path."""
    _load_runtime()
    try:
        catalog = Catalog(registry=PackRegistry())
        path = catalog.db_path
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json)
    _emit({"path": str(path), "exists": path.is_file()}, str(path), as_json)


@catalog_app.command("verify")
def catalog_verify(as_json: bool = typer.Option(False, "--json")) -> None:
    """Verify SQLite integrity, foreign keys, FTS5 and count consistency."""
    _load_runtime()
    try:
        catalog = Catalog(registry=PackRegistry())
        if not catalog.exists:
            raise CliError(
                "not_found",
                f"catalog does not exist: {catalog.db_path}",
                exit_code=4,
                suggestion="Run tk catalog rebuild or tk pack build.",
            )
        result = _verify_catalog_db(catalog.db_path)
        if not result["ok"]:
            error_codes = {item.get("code") for item in result["errors"]}
            if "incompatible_schema" in error_codes:
                code, exit_code = "incompatible_schema", 8
            else:
                code, exit_code = "integrity_error", 7
            _fail_structured(
                code,
                f"catalog verification failed: {result['errors'][0]['message']}",
                as_json=as_json,
                exit_code=exit_code,
                suggestion="Run tk catalog rebuild.",
                details=result,
            )
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json)
    data = result
    human = [
        f"OK  {data['catalog_path']}",
        (
            f"generation: {data['checks'].get('catalog_generation')} "
            f"assets: {data['checks'].get('counts', {}).get('assets')}"
        ),
    ]
    _emit(data, human, as_json)


@catalog_app.command("rebuild")
def catalog_rebuild(
    force: bool = typer.Option(True, "--force/--no-force", hidden=True),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Force a full atomic rebuild of the catalog from registered packs."""
    _load_runtime()
    del force
    try:
        result = PackCompiler().compile(PackRegistry(), force=True)
        data = _compile_payload(result)
    except PackValidationError as exc:
        _compile_failed(exc, as_json=as_json)
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json)
    human = [
        f"Rebuilt catalog {data['catalog_path']} (generation {data['catalog_generation']})",
        f"built: {', '.join(data['built']) or '-'}",
    ]
    _emit(data, human, as_json)


@catalog_app.command("clean")
def catalog_clean(as_json: bool = typer.Option(False, "--json")) -> None:
    """Remove only disposable catalog/cache files; keep sources and metadata."""
    _load_runtime()
    try:
        compiler = PackCompiler()
        catalog_path = compiler.catalog_path
        cache_root = compiler.cache_dir
        removed: list[str] = []
        candidates = [
            catalog_path,
            Path(f"{catalog_path}-wal"),
            Path(f"{catalog_path}-shm"),
        ]
        if cache_root.is_dir():
            candidates.extend(sorted(cache_root.glob(".catalog.sqlite.*")))
        for candidate in candidates:
            if candidate.is_file() or candidate.is_symlink():
                try:
                    candidate.unlink()
                    removed.append(str(candidate))
                except OSError:
                    pass
        compiler.clean()
        data: dict[str, Any] = {
            "cleaned": True,
            "catalog_path": str(catalog_path),
            "removed": removed,
            "sources_kept": str(cache_root / "sources"),
        }
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json)
    _emit(
        data,
        [
            f"Cleaned catalog cache at {data['catalog_path']}",
            *[f"  removed {path}" for path in data["removed"]],
        ],
        as_json,
    )


@catalog_app.command("doctor")
def catalog_doctor(as_json: bool = typer.Option(False, "--json")) -> None:
    """Diagnose catalog health and show rebuild guidance."""
    _load_runtime()
    issues: list[dict[str, Any]] = []
    suggestions: list[str] = []
    checks: dict[str, Any] = {}
    try:
        registry = PackRegistry()
        freshness = registry.freshness
        catalog = Catalog(registry=registry)
        exists = catalog.exists
        generation = catalog.catalog_generation if exists else 0
        stale = PackCompiler().is_stale(registry)
        if not exists:
            issues.append(
                {
                    "code": "catalog_missing",
                    "message": f"catalog does not exist: {catalog.db_path}",
                }
            )
            suggestions.append("Run tk catalog rebuild or tk pack build.")
        else:
            verification = _verify_catalog_db(catalog.db_path)
            checks["verification"] = {
                "ok": verification["ok"],
                "errors": verification["errors"],
                "checks": verification["checks"],
            }
            issues.extend(verification["errors"])
            if not verification["ok"]:
                suggestions.append("Run tk catalog rebuild.")
            if stale:
                issues.append(
                    {
                        "code": "stale_catalog",
                        "message": "catalog is stale for the current pack registry",
                    }
                )
                suggestions.append("Run tk pack build or tk pack sync.")
    except Exception as exc:
        issues.append({"code": "config_error", "message": str(exc)})
        suggestions.append("Fix packs.toml or the pack sources and rebuild.")
        freshness = None
        exists = False
        generation = 0
        stale = True
    data: dict[str, Any] = {
        "ok": not issues,
        "catalog_path": str(Catalog(registry=PackRegistry()).db_path),
        "exists": exists,
        "catalog_generation": generation,
        "freshness": freshness,
        "stale": stale,
        "issues": issues,
        "suggestions": list(dict.fromkeys(suggestions)),
        "checks": checks,
        "catalog": {"exists": exists, "generation": generation, "stale": stale},
    }
    human = [f"{'OK' if data['ok'] else 'ISSUES'}  catalog doctor"]
    human.extend(f"  issue: {item.get('code')}: {item.get('message')}" for item in issues)
    human.extend(f"  hint: {hint}" for hint in data["suggestions"])
    _emit(data, human, as_json)
