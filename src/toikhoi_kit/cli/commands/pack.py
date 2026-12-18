"""TK Pack v1 CLI commands: pack lifecycle, authoring scans and migration."""

# ruff: noqa: BLE001, B008, TC004

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

import typer

if TYPE_CHECKING:
    import yaml
    from pydantic import ValidationError

    from ...packs import (
        CompileResult,
        PackCompiler,
        PackNotFoundError,
        PackRegistry,
        PackValidationError,
        PackValidator,
        RegisteredPack,
        load_pack,
        resolve_source,
        source_cache_dir,
    )
    from ...packs.models import (
        Asset,
        CollectionFile,
        PackManifest,
        pack_id_is_valid,
    )

_PACK_EXPORTS = {
    "CompileResult",
    "PackCompiler",
    "PackNotFoundError",
    "PackRegistry",
    "PackValidationError",
    "PackValidator",
    "RegisteredPack",
    "load_pack",
    "resolve_source",
    "source_cache_dir",
}
_MODEL_EXPORTS = {"Asset", "CollectionFile", "PackManifest", "pack_id_is_valid"}


def _load_runtime() -> None:
    if "yaml" in globals():
        return
    import yaml
    from pydantic import ValidationError

    from ... import packs
    from ...packs import models

    globals().update({"yaml": yaml, "ValidationError": ValidationError})
    globals().update({name: getattr(packs, name) for name in _PACK_EXPORTS})
    globals().update({name: getattr(models, name) for name in _MODEL_EXPORTS})


from .._pack_support import (
    CliError,
    _emit,
    _fail_structured,
    _raise_for_exception,
)

pack_app = typer.Typer(no_args_is_help=True, help="TK Pack manifests, registry and builds.")

_PACK_MANIFEST_TEMPLATE = """\
schema_version = 1

[pack]
id = {pack_id}
name = {name}
version = "0.1.0"
description = "Pack created with tk pack init"
authors = []
license = "CC0-1.0"
visibility = "private"
keywords = []

[collections]
include = ["collections/**/*.yaml", "collections/**/*.yml"]
exclude = ["collections/**/_*.yaml"]

[assets]
root = "assets"

[build]
strict = true
verify_hashes = false
"""

_STARTER_COLLECTION = """\
schema_version: 1

collection:
  id: starters.assets
  name: Starter Assets
  description: Add asset entries here or run tk pack index --write.

defaults:
  kind: one-shot
  quality:
    status: unknown

assets: []
"""


def _entry_dict(entry: RegisteredPack, registry: PackRegistry | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": entry.id,
        "source": entry.source,
        "source_type": entry.source_type,
        "revision": entry.revision,
        "enabled": entry.enabled,
        "priority": entry.priority,
    }
    if entry.source_type == "local":
        try:
            path = registry.source_path(entry.id) if registry else entry.path
            data["path"] = str(path)
        except Exception:
            data["path"] = str(entry.path)
    return data


def _resolve_pack_arg(registry: PackRegistry, target: str) -> Path:
    candidate = Path(target).expanduser()
    if candidate.exists():
        if not candidate.is_dir():
            raise CliError(
                "validation_error", f"pack path is not a directory: {candidate}", exit_code=3
            )
        return candidate.resolve()
    try:
        entry = registry.info(target)
    except PackNotFoundError as exc:
        raise CliError(
            "not_found",
            f"pack path or registered id not found: {target}",
            exit_code=4,
        ) from exc
    path = registry.source_path(entry.id)
    if entry.source_type == "local" and not path.is_dir():
        raise CliError("not_found", f"local pack source directory not found: {path}", exit_code=4)
    return path


def _slug(value: str, default: str = "pack") -> str:
    slug = re.sub(r"[^a-z0-9._-]+", "-", value.strip().lower()).strip("-._")
    if not slug:
        return default
    if not slug[0].isalnum():
        slug = f"p{slug}"
    return slug


def _compile_payload(result: CompileResult) -> dict[str, Any]:
    return {
        "catalog_path": str(result.catalog_path),
        "catalog_generation": result.catalog_generation,
        "built": result.built,
        "skipped": result.skipped,
        "removed": result.removed,
        "warnings": [d.as_dict() for d in result.warnings],
    }


def _human_compile(data: dict[str, Any]) -> list[str]:
    lines = [
        f"catalog: {data['catalog_path']} (generation {data['catalog_generation']})",
        f"built: {', '.join(data['built']) or '-'}",
        f"skipped: {', '.join(data['skipped']) or '-'}",
        f"removed: {', '.join(data['removed']) or '-'}",
    ]
    for warning in data.get("warnings", []):
        lines.append(f"warning: {warning.get('code')}: {warning.get('message')}")
    return lines


def _compile_failed(exc: PackValidationError, *, as_json: bool, pack_id: str | None = None):
    _fail_structured(
        "compile_failed",
        str(exc),
        as_json=as_json,
        exit_code=6,
        pack_id=pack_id,
        suggestion="Fix the pack diagnostics and run tk pack build again.",
        details=[d.as_dict() for d in exc.diagnostics],
    )


def _infer_source_type(source: str) -> str:
    text = source.strip()
    if text.startswith(("http://", "https://")):
        return "http"
    if text.startswith("git+") or text.endswith(".git"):
        return "git"
    return "local"


def _drop_source_cache(entry: RegisteredPack) -> None:
    if entry.source_type == "local":
        source_path = Path(entry.source).expanduser().resolve()
        cache_root = source_cache_dir().resolve()
        if source_path.is_dir() and cache_root in source_path.parents:
            import shutil

            shutil.rmtree(source_path, ignore_errors=True)
        return
    if entry.source_type not in ("git", "http"):
        return
    if entry.source_type == "git":
        url = entry.source.removeprefix("git+")
        key = f"{url}\0{entry.revision or 'HEAD'}"
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:20]
        target = source_cache_dir() / f"git-{digest}"
    else:
        digest = hashlib.sha256(entry.source.encode("utf-8")).hexdigest()[:20]
        target = source_cache_dir() / f"archive-{digest}"
    if target.is_dir():
        import shutil

        shutil.rmtree(target, ignore_errors=True)


@pack_app.command("init")
def pack_init(
    path: Path = typer.Argument(..., help="Directory to initialize as a pack."),
    force: bool = typer.Option(False, "--force", help="Allow non-empty directories."),
    pack_id: str | None = typer.Option(None, "--id", help="Pack id (namespace/name)."),
    name: str | None = typer.Option(None, "--name", help="Human pack name."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Scaffold a starter pack.toml, collections/ and assets/ directory."""
    _load_runtime()
    target = path.expanduser()
    try:
        if target.exists() and not target.is_dir():
            raise CliError(
                "validation_error", f"path exists and is not a directory: {target}", exit_code=3
            )
        if target.exists() and any(target.iterdir()) and not force:
            raise CliError(
                "validation_error",
                f"directory is not empty: {target} (pass --force to overwrite starter files)",
                exit_code=3,
            )
        target.mkdir(parents=True, exist_ok=True)
        resolved = target.resolve()
        resolved_id = pack_id or f"local/{_slug(resolved.name)}"
        if not pack_id_is_valid(resolved_id):
            raise CliError(
                "validation_error",
                f"invalid pack id {resolved_id!r}; expected lowercase namespace/name",
                exit_code=3,
            )
        display_name = name or resolved.name.replace("-", " ").replace("_", " ").title()
        manifest_text = _PACK_MANIFEST_TEMPLATE.format(
            pack_id=json.dumps(resolved_id), name=json.dumps(display_name)
        )
        files: dict[Path, str] = {
            resolved / "pack.toml": manifest_text,
            resolved / "collections" / "assets.yaml": _STARTER_COLLECTION,
        }
        written: list[str] = []
        for file_path, content in files.items():
            file_path.parent.mkdir(parents=True, exist_ok=True)
            file_path.write_text(content, encoding="utf-8")
            written.append(str(file_path))
        (resolved / "assets").mkdir(parents=True, exist_ok=True)
        # Validate the scaffold so init never reports an unusable pack.
        loaded = load_pack(resolved)
    except CliError as exc:
        _raise_for_exception(exc, as_json=as_json)
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json)
    data = {
        "ok": True,
        "path": str(resolved),
        "pack_id": loaded.id,
        "files": written,
    }
    _emit(
        data,
        [
            f"Initialized pack {loaded.id} at {resolved}",
            f"Manifest: {resolved / 'pack.toml'}",
            f"Collections: {resolved / 'collections'}",
            f"Assets: {resolved / 'assets'}",
        ],
        as_json,
    )


@pack_app.command("validate")
def pack_validate(
    target: str = typer.Argument(..., help="Pack directory or registered pack id."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Validate manifest, collections, assets, paths and recorded hashes."""
    _load_runtime()
    try:
        registry = PackRegistry()
        root = _resolve_pack_arg(registry, target)
        result = PackValidator().validate(root)
        if not result.ok or result.pack is None:
            codes = {d.code for d in result.errors}
            code = "validation_error"
            if "PACK_UNSUPPORTED_SCHEMA" in codes:
                code = "incompatible_schema"
            elif "PACK_HASH_MISMATCH" in codes:
                code = "integrity_error"
            first = result.errors[0].message if result.errors else "pack validation failed"
            raise CliError(
                code,
                f"pack validation failed: {first}",
                exit_code=_ERROR_EXIT_FOR_CODE.get(code, 3),
                details=[d.as_dict() for d in result.diagnostics],
            )
        loaded = result.pack
        counts = {
            "collections": len(loaded.collections),
            "assets": len(loaded.assets),
            "available": sum(1 for a in loaded.assets if a.available),
            "missing": sum(1 for a in loaded.assets if not a.available),
        }
        data = {
            "ok": True,
            "path": str(root),
            "pack_id": loaded.id,
            "counts": counts,
            "diagnostics": [d.as_dict() for d in result.diagnostics],
            "warnings": [d.as_dict() for d in result.warnings],
        }
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json)
    human = [
        (
            f"OK  {loaded.id}  assets={counts['assets']} collections={counts['collections']} "
            f"missing={counts['missing']}"
        ),
        *[f"warning: {d.code}: {d.message}" for d in result.warnings],
    ]
    _emit(data, human, as_json)


_ERROR_EXIT_FOR_CODE = {
    "validation_error": 3,
    "incompatible_schema": 8,
    "integrity_error": 7,
}


@pack_app.command("add")
def pack_add(
    source: str = typer.Argument(..., help="Local path, archive, git or HTTPS pack source."),
    source_type: str | None = typer.Option(
        None, "--source-type", help="local | git | http (inferred when omitted)."
    ),
    revision: str | None = typer.Option(None, "--revision", help="Git ref or commit."),
    priority: int | None = typer.Option(None, "--priority", help="Pack ordering priority."),
    pack_id: str | None = typer.Option(None, "--id", help="Expected pack id (validates match)."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Register a pack source after validating its manifest."""
    _load_runtime()
    try:
        resolved_type = source_type or _infer_source_type(source)
        if resolved_type not in ("local", "git", "http"):
            raise CliError("usage_error", "source type must be local, git or http", exit_code=2)
        add_source = source
        if resolved_type == "local":
            local_path = Path(source).expanduser()
            if not local_path.exists():
                raise CliError(
                    "not_found", f"local pack source does not exist: {local_path}", exit_code=4
                )
            if local_path.is_file():
                # Local archives are extracted into the managed cache by the core adapter.
                add_source = str(resolve_source(str(local_path), source_type="local"))
        registry = PackRegistry()
        kwargs: dict[str, Any] = {
            "source_type": resolved_type,
            "revision": revision,
        }
        if priority is not None:
            kwargs["priority"] = priority
        if pack_id is not None:
            entry = registry.add(pack_id, add_source, **kwargs)
        else:
            entry = registry.add(add_source, **kwargs)
        data = _entry_dict(entry, registry)
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json)
    _emit(
        data,
        [
            f"Registered {data['id']} ({data['source_type']})",
            f"Source: {data['source']}",
        ],
        as_json,
    )


@pack_app.command("remove")
def pack_remove(
    pack_id: str = typer.Argument(..., help="Registered pack id."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Unregister a pack and refresh the catalog if present."""
    _load_runtime()
    try:
        registry = PackRegistry()
        entry = registry.info(pack_id)
        registry.remove(pack_id)
        _drop_source_cache(entry)
        compiler = PackCompiler()
        catalog_updated = False
        generation: int | None = None
        if compiler.catalog_path.exists():
            result = compiler.compile(registry)
            catalog_updated = True
            generation = result.catalog_generation
        data = {
            "removed": pack_id,
            "catalog_updated": catalog_updated,
            "catalog_generation": generation,
        }
    except Exception as exc:
        if isinstance(exc, PackValidationError):
            _compile_failed(exc, as_json=as_json, pack_id=pack_id)
        _raise_for_exception(exc, as_json=as_json, pack_id=pack_id)
    _emit(data, f"Removed pack {pack_id}", as_json)


@pack_app.command("list")
def pack_list(as_json: bool = typer.Option(False, "--json")) -> None:
    """List registered packs with manifest and source status."""
    _load_runtime()
    try:
        registry = PackRegistry()
        rows: list[dict[str, Any]] = []
        for entry in registry.list_packs():
            item = _entry_dict(entry, registry)
            status = "registered" if entry.source_type != "local" else "ok"
            if not entry.enabled:
                status = "disabled"
            if entry.source_type == "local":
                try:
                    path = registry.source_path(entry.id)
                    if not path.is_dir():
                        status = "missing_source"
                    else:
                        loaded = load_pack(path)
                        manifest = loaded.manifest
                        item.update(
                            {
                                "name": manifest.pack.name,
                                "version": manifest.pack.version,
                                "visibility": manifest.pack.visibility,
                            }
                        )
                        if entry.enabled:
                            missing = sum(1 for a in loaded.assets if not a.available)
                            status = "missing_audio" if missing else "ok"
                except Exception as exc:
                    item["error"] = str(exc)
                    if status not in ("disabled", "missing_source"):
                        status = "invalid"
            item["status"] = status
            rows.append(item)
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json)
    if not rows:
        human = ["No packs registered."]
    else:
        human = [
            f"{row['id']}  version={row.get('version', '-')} "
            f"visibility={row.get('visibility', '-')} enabled={row['enabled']} "
            f"status={row['status']} source={row['source']}"
            for row in rows
        ]
    _emit(rows, human, as_json)


@pack_app.command("info")
def pack_info(
    pack_id: str = typer.Argument(..., help="Registered pack id."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Show manifest, scope, collections, counts and registration details."""
    _load_runtime()
    try:
        registry = PackRegistry()
        entry = registry.info(pack_id)
        path = registry.source_path(pack_id)
        if entry.source_type == "local" and not path.is_dir():
            raise CliError("not_found", f"pack source directory not found: {path}", exit_code=4)
        loaded = load_pack(path)
        manifest = loaded.manifest
        collections = [
            {
                "id": coll.id,
                "name": coll.name,
                "description": coll.description,
                "source_file": coll.source_file,
                "asset_count": len(coll.asset_ids),
            }
            for coll in loaded.collections
        ]
        available = sum(1 for asset in loaded.assets if asset.available)
        data: dict[str, Any] = {
            "id": loaded.id,
            "pack_id": loaded.id,
            "name": manifest.pack.name,
            "version": manifest.pack.version,
            "description": manifest.pack.description,
            "license": manifest.pack.license,
            "visibility": manifest.pack.visibility,
            "authors": manifest.pack.authors,
            "keywords": manifest.pack.keywords,
            "compatibility": (
                manifest.compatibility.model_dump(mode="json")
                if manifest.compatibility is not None
                else None
            ),
            "assets_root": manifest.assets.root,
            "root": str(loaded.root),
            "manifest_path": str(loaded.manifest_path),
            "collections": collections,
            "counts": {
                "assets": len(loaded.assets),
                "collections": len(loaded.collections),
                "available": available,
                "missing": len(loaded.assets) - available,
            },
            "registration": _entry_dict(entry, registry),
            "source": entry.source,
            "source_type": entry.source_type,
            "revision": entry.revision,
            "enabled": entry.enabled,
            "priority": entry.priority,
            "path": str(path),
            "warnings": [d.as_dict() for d in loaded.diagnostics],
            "manifest": manifest.model_dump(mode="json"),
        }
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json, pack_id=pack_id)
    human = [
        f"{data['id']}  {data['name']} {data['version']} ({data['visibility']})",
        f"license: {data['license']}  source: {data['source_type']} {data['source']}",
        (
            f"assets: {data['counts']['assets']}  available: {data['counts']['available']} "
            f"missing: {data['counts']['missing']}  collections: {data['counts']['collections']}"
        ),
        *[
            f"  collection {c['id']}: {c['asset_count']} assets ({c['source_file']})"
            for c in collections
        ],
    ]
    _emit(data, human, as_json)


@pack_app.command("path")
def pack_path(
    pack_id: str = typer.Argument(..., help="Registered pack id."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Print the resolved local source/checkout path for a pack."""
    _load_runtime()
    try:
        registry = PackRegistry()
        entry = registry.info(pack_id)
        path = registry.source_path(pack_id)
        if entry.source_type == "local" and not path.is_dir():
            raise CliError("not_found", f"pack source directory not found: {path}", exit_code=4)
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json, pack_id=pack_id)
    _emit({"pack_id": pack_id, "path": str(path)}, str(path), as_json)


@pack_app.command("enable")
def pack_enable(
    pack_id: str = typer.Argument(..., help="Registered pack id."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Enable a registered pack."""
    _load_runtime()
    try:
        registry = PackRegistry()
        entry = registry.enable(pack_id)
        data = _entry_dict(entry, registry)
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json, pack_id=pack_id)
    _emit(data, f"Enabled {pack_id}", as_json)


@pack_app.command("disable")
def pack_disable(
    pack_id: str = typer.Argument(..., help="Registered pack id."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Disable a registered pack."""
    _load_runtime()
    try:
        registry = PackRegistry()
        entry = registry.disable(pack_id)
        data = _entry_dict(entry, registry)
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json, pack_id=pack_id)
    _emit(data, f"Disabled {pack_id}", as_json)


@pack_app.command("build")
def pack_build(
    pack_id: str | None = typer.Argument(None, help="Build one registered pack."),
    all_packs: bool = typer.Option(False, "--all", help="Build all registered packs."),
    force: bool = typer.Option(False, "--force", help="Ignore incremental build state."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Compile registered packs into the atomic SQLite catalog."""
    _load_runtime()
    try:
        if pack_id is not None and all_packs:
            raise CliError("usage_error", "pass either a pack id or --all, not both", exit_code=2)
        registry = PackRegistry()
        compiler = PackCompiler()
        if pack_id is not None:
            result = compiler.compile(registry, pack_ids=[pack_id], force=force)
        else:
            result = compiler.compile(registry, force=force)
        data = _compile_payload(result)
    except PackValidationError as exc:
        _compile_failed(exc, as_json=as_json, pack_id=pack_id)
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json, pack_id=pack_id)
    _emit(data, _human_compile(data), as_json)


@pack_app.command("sync")
def pack_sync(
    pack_id: str | None = typer.Argument(None, help="Pack id to sync (default: all)."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Refresh sources, verify recorded hashes and rebuild affected packs."""
    _load_runtime()
    try:
        registry = PackRegistry()
        if pack_id is not None:
            entries = [registry.info(pack_id)]
        else:
            entries = registry.list_packs()
        synced: list[str] = []
        for entry in entries:
            if entry.source_type == "local":
                path = registry.source_path(entry.id)
                if not path.is_dir():
                    raise CliError(
                        "not_found",
                        f"local pack source directory not found: {path}",
                        exit_code=4,
                        pack_id=entry.id,
                    )
            else:
                _drop_source_cache(entry)
                path = resolve_source(
                    entry.source,
                    source_type=entry.source_type,
                    revision=entry.revision,
                )
            loaded = load_pack(path)
            mismatches = []
            for asset in loaded.assets:
                if (
                    asset.available
                    and asset.declared_sha256
                    and asset.sha256 != asset.declared_sha256
                ):
                    mismatches.append(
                        {
                            "uid": asset.uid,
                            "expected_sha256": asset.declared_sha256,
                            "actual_sha256": asset.sha256,
                        }
                    )
            if mismatches:
                raise CliError(
                    "integrity_error",
                    f"hash verification failed for pack {entry.id}",
                    exit_code=7,
                    pack_id=entry.id,
                    details=mismatches,
                )
            synced.append(entry.id)
        compiler = PackCompiler()
        if pack_id is not None:
            result = compiler.compile(registry, pack_ids=[pack_id], force=True)
        else:
            result = compiler.compile(registry, force=True)
        data = {"synced": synced, **_compile_payload(result)}
    except PackValidationError as exc:
        _compile_failed(exc, as_json=as_json, pack_id=pack_id)
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json, pack_id=pack_id)
    _emit(
        data,
        [
            f"Synced: {', '.join(synced) or '-'}",
            *_human_compile(data),
        ],
        as_json,
    )


@pack_app.command("status")
def pack_status(as_json: bool = typer.Option(False, "--json")) -> None:
    """Show catalog generation, freshness, enabled packs and stale/missing state."""
    _load_runtime()
    try:
        from ...packs import Catalog

        registry = PackRegistry()
        catalog = Catalog(registry=registry)
        compiler = PackCompiler()
        catalog_exists = catalog.exists
        generation = catalog.catalog_generation if catalog_exists else 0
        stale = compiler.is_stale(registry)
        rows: list[dict[str, Any]] = []
        missing_audio: dict[str, list[str]] = {}
        for entry in registry.list_packs():
            status = "ok"
            if not entry.enabled:
                status = "disabled"
            item = _entry_dict(entry, registry)
            if entry.source_type == "local":
                try:
                    path = registry.source_path(entry.id)
                except Exception:
                    path = None
                if path is None or not path.is_dir():
                    status = "missing_source" if entry.enabled else "disabled"
                else:
                    result = PackValidator().validate(path)
                    if not result.ok or result.pack is None:
                        status = "invalid" if entry.enabled else "disabled"
                        item["errors"] = [d.as_dict() for d in result.errors]
                    else:
                        missing = [a.uid for a in result.pack.assets if not a.available]
                        if missing:
                            missing_audio[entry.id] = missing
                        if entry.enabled:
                            status = "missing_audio" if missing else "ok"
                        item["assets"] = len(result.pack.assets)
                        item["missing_assets"] = len(missing)
            item["status"] = status
            rows.append(item)
        data = {
            "catalog_path": str(catalog.db_path),
            "catalog_exists": catalog_exists,
            "catalog_generation": generation,
            "generation": generation,
            "freshness": registry.freshness,
            "stale": stale,
            "packs": rows,
            "missing_audio": missing_audio,
        }
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json)
    human = [
        (
            f"catalog: {data['catalog_path']} exists={data['catalog_exists']} "
            f"generation={data['catalog_generation']} freshness={data['freshness']} "
            f"stale={data['stale']}"
        ),
        *[f"{row['id']} enabled={row['enabled']} status={row['status']}" for row in rows],
    ]
    _emit(data, human, as_json)


@pack_app.command("doctor")
def pack_doctor(as_json: bool = typer.Option(False, "--json")) -> None:
    """Diagnose config, catalog, sources, hashes and missing audio."""
    _load_runtime()
    issues: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    suggestions: list[str] = []
    registry_entries: list[RegisteredPack] = []
    freshness: str | None = None
    try:
        registry = PackRegistry()
        registry_entries = registry.list_packs()
        freshness = registry.freshness
    except Exception as exc:
        issues.append({"code": "config_error", "message": str(exc)})
        suggestions.append("Fix packs.toml configuration.")
    try:
        from ...packs import Catalog

        catalog = Catalog(registry=PackRegistry())
        compiler = PackCompiler()
        if not catalog.exists:
            issues.append(
                {
                    "code": "catalog_missing",
                    "message": f"catalog does not exist: {catalog.db_path}",
                }
            )
            suggestions.append("Run tk catalog rebuild or tk pack build.")
        else:
            try:
                if compiler.is_stale(PackRegistry()):
                    warnings.append(
                        {"code": "stale_catalog", "message": "catalog is stale for current packs"}
                    )
                    suggestions.append("Run tk pack build.")
            except Exception as exc:
                issues.append({"code": "catalog_stale_check", "message": str(exc)})
            from .catalog import _verify_catalog_db

            verification = _verify_catalog_db(catalog.db_path)
            for err in verification.get("errors", []):
                issues.append(
                    {
                        "code": "catalog_integrity",
                        "message": err.get("message", str(err)),
                        "details": err,
                    }
                )
            if not verification.get("ok"):
                suggestions.append("Run tk catalog rebuild.")
    except Exception as exc:
        issues.append({"code": "catalog_error", "message": str(exc)})
    for entry in registry_entries:
        if entry.source_type != "local":
            continue
        try:
            path = PackRegistry().source_path(entry.id)
        except Exception as exc:
            issues.append({"code": "missing_source", "pack_id": entry.id, "message": str(exc)})
            continue
        if not path.is_dir():
            issues.append(
                {
                    "code": "missing_source",
                    "pack_id": entry.id,
                    "message": f"source directory not found: {path}",
                }
            )
            continue
        result = PackValidator().validate(path)
        for diag in result.errors:
            issues.append({"pack_id": entry.id, **diag.as_dict()})
        for diag in result.warnings:
            warnings.append({"pack_id": entry.id, **diag.as_dict()})
    data: dict[str, Any] = {
        "ok": not issues,
        "freshness": freshness,
        "issues": issues,
        "warnings": warnings,
        "suggestions": list(dict.fromkeys(suggestions)),
    }
    human = [f"{'OK' if data['ok'] else 'ISSUES'}  pack doctor"]
    human.extend(f"  issue: {item.get('code')}: {item.get('message')}" for item in issues)
    human.extend(f"  warning: {item.get('code')}: {item.get('message')}" for item in warnings)
    human.extend(f"  hint: {hint}" for hint in data["suggestions"])
    _emit(data, human, as_json)


# ---- authoring scan / index ------------------------------------------------

_BIT_DEPTHS = {
    "PCM_16": 16,
    "PCM_24": 24,
    "PCM_32": 32,
    "PCM_U8": 8,
    "FLOAT": 32,
    "DOUBLE": 64,
}


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _audio_metadata(path: Path) -> dict[str, Any] | None:
    try:
        import soundfile as sf

        info = sf.info(str(path))
    except Exception:
        return None
    subtype = str(info.subtype or "").upper()
    duration = round(info.frames / info.samplerate, 6) if info.samplerate else None
    return {
        "format": (Path(info.name).suffix.lstrip(".") or info.format or "").lower() or None,
        "codec": (info.subtype or "").lower() or None,
        "sample_rate": int(info.samplerate),
        "channels": int(info.channels),
        "bit_depth": _BIT_DEPTHS.get(subtype),
        "frames": int(info.frames),
        "duration": duration if duration and duration > 0 else None,
        "sha256": _sha256_file(path),
    }


def _found_files(assets_root: Path) -> list[str]:
    if not assets_root.is_dir():
        return []
    files: list[str] = []
    for path in sorted(assets_root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(assets_root)
        if any(part.startswith(".") for part in rel.parts):
            continue
        files.append(rel.as_posix())
    return files


def _declared_relative(asset_path: str) -> str:
    return PurePosixPath(asset_path.replace("\\", "/")).as_posix()


@pack_app.command("scan")
def pack_scan(
    target: str = typer.Argument(..., help="Pack directory or registered pack id."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Read-only scan of files under assets.root versus declared asset paths."""
    _load_runtime()
    try:
        registry = PackRegistry()
        root = _resolve_pack_arg(registry, target)
        loaded = load_pack(root)
        declared = {_declared_relative(asset.relative_path): asset for asset in loaded.assets}
        found = _found_files(loaded.assets_root)
        missing = sorted(path for path in declared if path not in set(found))
        undeclared = sorted(path for path in found if path not in declared)
        data = {
            "pack_id": loaded.id,
            "path": str(root),
            "assets_root": str(loaded.assets_root),
            "declared": len(declared),
            "found": len(found),
            "missing": missing,
            "undeclared": undeclared,
            "files": [
                {
                    "path": path,
                    "declared": path in declared,
                    "exists": (loaded.assets_root / path).is_file(),
                }
                for path in found
            ],
        }
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json)
    human = [
        (
            f"{data['pack_id']}: declared={data['declared']} found={data['found']} "
            f"missing={len(missing)} undeclared={len(undeclared)}"
        ),
        *[f"  missing: {path}" for path in missing],
        *[f"  undeclared: {path}" for path in undeclared],
    ]
    _emit(data, human, as_json)


def _unique_asset_id(base: str, used: set[str]) -> str:
    candidate = base
    index = 2
    while candidate in used:
        candidate = f"{base}-{index}"
        index += 1
    used.add(candidate)
    return candidate


def _new_asset_id(path: str, used: set[str]) -> str:
    stem = Path(path).stem
    base = re.sub(r"[^A-Za-z0-9._-]+", "-", stem).strip("-._") or "asset"
    if not base[0].isalnum():
        base = f"a-{base}"
    return _unique_asset_id(base, used)


@pack_app.command("index")
def pack_index(
    target: str = typer.Argument(..., help="Pack directory or registered pack id."),
    write: bool = typer.Option(
        False, "--write", help="Write proposed metadata/hashes into collection source files."
    ),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Propose (and with --write apply) discovered audio metadata and hashes."""
    _load_runtime()
    try:
        registry = PackRegistry()
        root = _resolve_pack_arg(registry, target)
        loaded = load_pack(root)
        raw_docs: dict[str, Any] = {}
        collection_paths: dict[str, Path] = {}
        for source in loaded.source_files:
            if source.file_type != "collection":
                continue
            collection_paths[source.source_file] = source.path
            if source.path.suffix.lower() in (".yaml", ".yml"):
                try:
                    raw_docs[source.source_file] = yaml.safe_load(
                        source.path.read_text(encoding="utf-8")
                    )
                except Exception:
                    raw_docs[source.source_file] = None
        updates: list[dict[str, Any]] = []
        warnings: list[str] = []
        used_ids = {asset.asset_id for asset in loaded.assets}
        declared_paths = {_declared_relative(asset.relative_path) for asset in loaded.assets}
        for asset in loaded.assets:
            if not asset.available:
                continue
            metadata = _audio_metadata(asset.resolved_path)
            if metadata is None:
                warnings.append(f"could not read audio metadata for {asset.uid}")
                continue
            current = asset.asset.audio.model_dump(exclude_none=True) if asset.asset.audio else {}
            changes = {
                key: {"old": current.get(key), "new": value}
                for key, value in metadata.items()
                if value is not None and current.get(key) != value
            }
            if not changes and current.get("sha256") == metadata.get("sha256"):
                continue
            updates.append(
                {
                    "uid": asset.uid,
                    "asset_id": asset.asset_id,
                    "collection_id": asset.collection_id,
                    "source_file": asset.source_file,
                    "path": metadata,
                    "changes": changes,
                }
            )
        undeclared_entries: list[dict[str, Any]] = []
        for rel in _found_files(loaded.assets_root):
            if rel in declared_paths:
                continue
            file_path = loaded.assets_root / rel
            metadata = _audio_metadata(file_path)
            if metadata is None:
                continue
            asset_id = _new_asset_id(rel, used_ids)
            entry: dict[str, Any] = {
                "id": asset_id,
                "name": Path(rel).stem.replace("-", " ").replace("_", " ").title(),
                "path": rel,
                "kind": "loop" if "loop" in Path(rel).stem.lower() else "one-shot",
                "audio": metadata,
                "quality": {"status": "unknown"},
            }
            undeclared_entries.append(entry)

        updated_files: dict[Path, str] = {}
        # Apply updates to existing YAML collection docs.
        for source_file, doc in raw_docs.items():
            if not isinstance(doc, dict) or not isinstance(doc.get("assets"), list):
                continue
            changed = False
            for update in updates:
                if update["source_file"] != source_file:
                    continue
                for raw_asset in doc["assets"]:
                    if not isinstance(raw_asset, dict):
                        continue
                    if raw_asset.get("id") != update["asset_id"]:
                        continue
                    existing_audio = raw_asset.get("audio")
                    audio_dict = dict(existing_audio) if isinstance(existing_audio, dict) else {}
                    audio_dict.update(update["path"])
                    raw_asset["audio"] = audio_dict
                    changed = True
            if changed:
                path = collection_paths[source_file]
                if path.suffix.lower() not in (".yaml", ".yml"):
                    warnings.append(
                        f"cannot rewrite TOML collection {source_file}; upgrade metadata manually"
                    )
                    continue
                updated_files[path] = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)
        for update in updates:
            coll_path = collection_paths.get(update["source_file"])
            if coll_path is not None and coll_path.suffix.lower() == ".toml":
                warnings.append(
                    f"cannot rewrite TOML collection {update['source_file']}; "
                    f"copy discovered audio metadata for {update['asset_id']} manually"
                )
        if undeclared_entries:
            indexed_path = root / "collections" / "indexed.yaml"
            new_doc: dict[str, Any]
            if indexed_path.is_file():
                existing_doc = yaml.safe_load(indexed_path.read_text(encoding="utf-8"))
                if isinstance(existing_doc, dict) and isinstance(existing_doc.get("assets"), list):
                    new_doc = existing_doc
                    new_doc["assets"].extend(undeclared_entries)
                else:
                    new_doc = {
                        "schema_version": 1,
                        "collection": {"id": "indexed.assets", "name": "Indexed Assets"},
                        "assets": undeclared_entries,
                    }
            else:
                new_doc = {
                    "schema_version": 1,
                    "collection": {"id": "indexed.assets", "name": "Indexed Assets"},
                    "assets": undeclared_entries,
                }
            updated_files[indexed_path] = yaml.safe_dump(
                new_doc, sort_keys=False, allow_unicode=True
            )
        written: list[str] = []
        if write:
            for path, content in updated_files.items():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
                written.append(str(path))
        data = {
            "pack_id": loaded.id,
            "path": str(root),
            "write": write,
            "dry_run": not write,
            "updates": updates,
            "new_assets": undeclared_entries,
            "written": written,
            "warnings": warnings,
        }
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json)
    human = [
        (
            f"{data['pack_id']}: {len(updates)} metadata update(s), "
            f"{len(undeclared_entries)} new asset(s) ({'written' if write else 'dry run'})"
        ),
        *[f"  update: {item['uid']}" for item in updates],
        *[f"  new: {item['path']}" for item in undeclared_entries],
        *[f"  wrote: {path}" for path in written],
        *[f"  warning: {warn}" for warn in warnings],
    ]
    _emit(data, human, as_json)


# ---- migration -------------------------------------------------------------

_LEGACY_STANDARD_KEYS = {
    "id",
    "source",
    "path",
    "instrument",
    "style",
    "bpm",
    "bars",
    "key",
    "sample_rate",
    "duration",
    "tags",
}


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _positive_number(value: Any) -> float | int | None:
    if not _is_number(value):
        return None
    number = float(value)
    return value if number > 0 else None


def _select_keys(raw: Any, allowed: set[str]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    return {key: value for key, value in raw.items() if key in allowed and value is not None}


def _map_legacy_asset(
    index: int,
    raw: dict[str, Any],
    *,
    asset_path: str,
    used_ids: set[str],
    warnings: list[str],
) -> dict[str, Any]:
    raw_id = raw.get("id")
    if not isinstance(raw_id, str) or not raw_id.strip():
        raw_id = f"sample-{index + 1}"
        warnings.append(f"legacy entry {index} had no id; assigned {raw_id!r}")
    candidate = raw_id.strip()
    if ":" in candidate or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", candidate):
        safe = re.sub(r"[^A-Za-z0-9._-]+", "-", candidate.replace(":", "-")).strip("-._")
        safe = safe or f"sample-{index + 1}"
        if not safe[0].isalnum():
            safe = f"s-{safe}"
        if safe != candidate:
            warnings.append(f"legacy asset id {raw_id!r} sanitized to {safe!r}")
        if isinstance(raw.get("id"), str):
            raw = {**raw, "legacy_id": raw["id"]}
        candidate = safe
    asset_id = _unique_asset_id(candidate, used_ids)
    if asset_id != candidate:
        warnings.append(f"duplicate legacy asset id {candidate!r} renamed to {asset_id!r}")
        raw = {**raw, "legacy_id": raw.get("legacy_id", candidate)}

    tags = raw.get("tags")
    tags_list = [str(tag) for tag in tags] if isinstance(tags, list) else []
    instrument = raw.get("instrument") if isinstance(raw.get("instrument"), str) else None
    name = raw.get("name") if isinstance(raw.get("name"), str) and raw["name"].strip() else None
    if name is None:
        name = asset_id.replace("-", " ").replace("_", " ").title() or asset_id

    kind = raw.get("kind")
    valid_kinds = {
        "one-shot",
        "loop",
        "phrase",
        "stem",
        "texture",
        "fx",
        "midi",
        "pattern",
        "impulse-response",
        "preset",
    }
    if not isinstance(kind, str) or kind not in valid_kinds:
        kind = "one-shot"

    asset: dict[str, Any] = {
        "id": asset_id,
        "name": name,
        "path": asset_path,
        "kind": kind,
    }
    if instrument:
        asset["instrument"] = instrument
    if isinstance(raw.get("category"), str):
        asset["category"] = raw["category"]
    if isinstance(raw.get("description"), str):
        asset["description"] = raw["description"]
    if tags_list:
        asset["tags"] = tags_list

    music = _select_keys(
        raw.get("music"),
        {
            "bpm",
            "key",
            "chord",
            "bars",
            "time_signature",
            "root_note",
            "midi_note",
            "tuning_hz",
        },
    )
    if _positive_number(raw.get("bpm")) is not None:
        music.setdefault("bpm", raw["bpm"])
    if isinstance(raw.get("key"), str):
        music.setdefault("key", raw["key"])
    if isinstance(raw.get("chord"), str):
        music.setdefault("chord", raw["chord"])
    if _positive_number(raw.get("bars")) is not None:
        music.setdefault("bars", raw["bars"])
    for key in ("time_signature", "root_note"):
        if isinstance(raw.get(key), str):
            music.setdefault(key, raw[key])
    midi_note = raw.get("midi_note")
    if isinstance(midi_note, int) and not isinstance(midi_note, bool) and 0 <= midi_note <= 127:
        music.setdefault("midi_note", midi_note)
    if _positive_number(raw.get("tuning_hz")) is not None:
        music.setdefault("tuning_hz", raw["tuning_hz"])
    if music:
        asset["music"] = music

    audio = _select_keys(
        raw.get("audio"),
        {
            "format",
            "codec",
            "sample_rate",
            "channels",
            "bit_depth",
            "frames",
            "duration",
            "peak_dbfs",
            "rms_dbfs",
            "lufs",
            "dc_offset",
            "sha256",
        },
    )
    sample_rate = raw.get("sample_rate")
    if isinstance(sample_rate, int) and not isinstance(sample_rate, bool) and sample_rate > 0:
        audio.setdefault("sample_rate", sample_rate)
    duration = raw.get("duration")
    if isinstance(duration, (int, float)) and not isinstance(duration, bool) and duration > 0:
        audio.setdefault("duration", duration)
    channels = raw.get("channels")
    if isinstance(channels, int) and not isinstance(channels, bool) and channels > 0:
        audio.setdefault("channels", channels)
    if audio:
        asset["audio"] = audio

    loop = _select_keys(
        raw.get("loop"),
        {"enabled", "start_frame", "end_frame", "crossfade_ms", "seamless"},
    )
    if loop:
        asset["loop"] = loop
    quality = _select_keys(
        raw.get("quality"),
        {"status", "qc_passed", "score", "checks", "analysis"},
    )
    if quality:
        asset["quality"] = quality
    elif isinstance(raw.get("verified"), bool) or isinstance(raw.get("qc_passed"), bool):
        status = "verified" if raw.get("verified") is True else "unknown"
        quality = {"status": status}
        if isinstance(raw.get("qc_passed"), bool):
            quality["qc_passed"] = raw["qc_passed"]
        asset["quality"] = quality
    provenance = _select_keys(
        raw.get("provenance"), {"type", "provider", "model", "parent_assets", "processing"}
    )
    if provenance:
        asset["provenance"] = provenance
    rights = _select_keys(raw.get("rights"), {"license", "redistribution"})
    if rights:
        asset["rights"] = rights
    if isinstance(raw.get("reuse_notes"), str):
        asset["reuse_notes"] = raw["reuse_notes"]
    if isinstance(raw.get("extensions"), dict):
        asset["extensions"] = raw["extensions"]

    # Preserve every extra top-level legacy field (source, style, mood, analysis, ...).
    canonical_keys = {
        "id",
        "name",
        "path",
        "kind",
        "instrument",
        "category",
        "description",
        "tags",
        "music",
        "audio",
        "loop",
        "quality",
        "provenance",
        "rights",
        "reuse_notes",
        "extensions",
    }
    for key, value in raw.items():
        if key in canonical_keys or value is None:
            continue
        asset.setdefault(key, value)
    return asset


def _render_manifest(
    *,
    pack_id: str,
    name: str,
    license_name: str,
    assets_root: str,
) -> str:
    lines = [
        "schema_version = 1",
        "",
        "[pack]",
        f"id = {json.dumps(pack_id)}",
        f"name = {json.dumps(name)}",
        'version = "1.0.0"',
        'description = "Migrated from legacy sample registry"',
        "authors = []",
        f"license = {json.dumps(license_name)}",
        'visibility = "private"',
        'keywords = ["migrated"]',
        "",
        "[collections]",
        'include = ["collections/**/*.yaml", "collections/**/*.yml"]',
        "",
        "[assets]",
        f"root = {json.dumps(assets_root)}",
        "",
        "[build]",
        "strict = true",
        "verify_hashes = false",
        "",
    ]
    return "\n".join(lines)


def _migrate_plan(
    registry_path: Path,
    output_dir: Path,
    *,
    fmt: str,
    pack_id: str | None,
    name: str | None,
    license_name: str,
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    if fmt not in ("yaml", "yml"):
        raise CliError("usage_error", "migration format must be yaml", exit_code=2)
    try:
        raw_text = registry_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise CliError(
            "not_found", f"cannot read legacy registry {registry_path}: {exc}", exit_code=4
        ) from exc
    try:
        raw = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise CliError(
            "validation_error",
            f"invalid legacy registry JSON at {registry_path}: {exc.msg} "
            f"(line {exc.lineno}, column {exc.colno})",
            exit_code=3,
        ) from exc
    if isinstance(raw, dict) and "samples" in raw:
        raw = raw["samples"]
    if not isinstance(raw, list):
        raise CliError(
            "validation_error",
            "legacy registry JSON must be a list of sample metadata objects",
            exit_code=3,
        )

    output_resolved = output_dir.expanduser().resolve()
    legacy_base = registry_path.expanduser().resolve().parent
    resolved_paths: list[Path | None] = []
    for entry in raw:
        if not isinstance(entry, dict):
            resolved_paths.append(None)
            continue
        raw_path = entry.get("path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            resolved_paths.append(None)
            continue
        path = Path(raw_path).expanduser()
        if not path.is_absolute():
            candidate = legacy_base / path
            path = candidate if candidate.exists() or not path.exists() else path
        resolved_paths.append(path.resolve(strict=False))
    existing_resolved = [path for path in resolved_paths if path is not None]
    if existing_resolved:
        try:
            common_root = Path(os.path.commonpath([str(path.parent) for path in existing_resolved]))
        except ValueError:
            common_root = output_resolved
    else:
        common_root = output_resolved
    try:
        assets_root = os.path.relpath(common_root, output_resolved).replace(os.sep, "/")
    except ValueError:
        assets_root = "."
    if assets_root == "":
        assets_root = "."
    warnings: list[str] = []
    if assets_root == ".." or assets_root.startswith("../"):
        warnings.append(
            "legacy audio paths resolve outside the pack directory via assets.root="
            f"{assets_root!r}; link or copy audio into the pack before publishing"
        )

    used_ids: set[str] = set()
    assets: list[dict[str, Any]] = []
    for index, entry in enumerate(raw):
        if not isinstance(entry, dict):
            raise CliError(
                "validation_error",
                f"legacy registry entry {index} is not an object",
                exit_code=3,
            )
        resolved = resolved_paths[index]
        if resolved is not None:
            try:
                asset_path = os.path.relpath(resolved, common_root).replace(os.sep, "/")
            except ValueError:
                asset_path = resolved.name
        else:
            raw_id = str(entry.get("id", f"sample-{index + 1}"))
            safe = re.sub(r"[^A-Za-z0-9._-]+", "-", raw_id.replace(":", "-")).strip("-._")
            asset_path = f"unresolved/{safe or f'sample-{index + 1}'}.wav"
        if asset_path.startswith("../") or asset_path == "..":
            asset_path = resolved.name if resolved is not None else asset_path
        assets.append(
            _map_legacy_asset(
                index,
                entry,
                asset_path=asset_path,
                used_ids=used_ids,
                warnings=warnings,
            )
        )

    slug = _slug(output_resolved.name, "pack")
    resolved_pack_id = pack_id or f"migrated/{slug}"
    if not pack_id_is_valid(resolved_pack_id):
        raise CliError(
            "validation_error",
            f"invalid migrated pack id {resolved_pack_id!r}; expected lowercase namespace/name",
            exit_code=3,
        )
    display_name = name or output_resolved.name.replace("-", " ").replace("_", " ").title() or slug
    manifest_text = _render_manifest(
        pack_id=resolved_pack_id,
        name=display_name,
        license_name=license_name,
        assets_root=assets_root,
    )
    collection_doc = {
        "schema_version": 1,
        "collection": {
            "id": "migrated.samples",
            "name": "Migrated Samples",
            "description": "Samples migrated from a legacy registry.json.",
        },
        "assets": assets,
    }
    try:
        manifest_obj = PackManifest.model_validate(
            {
                "schema_version": 1,
                "pack": {
                    "id": resolved_pack_id,
                    "name": display_name,
                    "version": "1.0.0",
                    "description": "Migrated from legacy sample registry",
                    "authors": [],
                    "license": license_name,
                    "visibility": "private",
                    "keywords": ["migrated"],
                },
                "collections": {"include": ["collections/**/*.yaml", "collections/**/*.yml"]},
                "assets": {"root": assets_root},
                "build": {"strict": True, "verify_hashes": False},
            }
        )
        CollectionFile.model_validate(collection_doc)
        for asset_dict in assets:
            Asset.model_validate(asset_dict)
    except ValidationError as exc:
        raise CliError(
            "validation_error",
            f"migration produced invalid pack metadata: {exc}",
            exit_code=3,
            details=exc.errors(),
        ) from exc
    del manifest_obj
    collection_text = yaml.safe_dump(collection_doc, sort_keys=False, allow_unicode=True)
    files = [
        {"path": "pack.toml", "content": manifest_text},
        {"path": "collections/samples.yaml", "content": collection_text},
    ]
    plan = {
        "dry_run": True,
        "output": str(output_resolved),
        "pack_id": resolved_pack_id,
        "format": fmt,
        "assets_root": assets_root,
        "assets": len(assets),
        "files": files,
        "warnings": list(dict.fromkeys(warnings)),
        "written": [],
    }
    return plan, files


@pack_app.command("migrate")
def pack_migrate(
    from_path: Path = typer.Option(..., "--from", help="Legacy registry.json to convert."),
    output: Path = typer.Option(..., "--output", "-o", help="Output pack directory."),
    fmt: str = typer.Option("yaml", "--format", help="Collection source format (yaml)."),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Print the output plan without writing files."
    ),
    pack_id: str | None = typer.Option(None, "--pack-id", help="Override migrated pack id."),
    name: str | None = typer.Option(None, "--name", help="Override migrated pack name."),
    license_name: str = typer.Option("unknown", "--license", help="License for the manifest."),
    force: bool = typer.Option(False, "--force", help="Overwrite existing migrated files."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Convert a legacy registry.json into a TK Pack v1 source tree."""
    _load_runtime()
    try:
        plan, files = _migrate_plan(
            from_path,
            output,
            fmt=fmt,
            pack_id=pack_id,
            name=name,
            license_name=license_name or "unknown",
        )
        if not dry_run:
            output_resolved = output.expanduser().resolve()
            if output_resolved.exists() and not output_resolved.is_dir():
                raise CliError(
                    "validation_error",
                    f"output path exists and is not a directory: {output_resolved}",
                    exit_code=3,
                )
            targets = [output_resolved / entry["path"] for entry in files]
            if not force and any(target.exists() for target in targets):
                raise CliError(
                    "conflict",
                    f"output already contains migrated pack files: {output_resolved} "
                    "(pass --force to overwrite)",
                    exit_code=3,
                )
            written: list[str] = []
            for entry in files:
                target = output_resolved / entry["path"]
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(entry["content"], encoding="utf-8")
                written.append(str(target))
            plan["written"] = written
            plan["dry_run"] = False
            # Confirm the written source is readable and structurally valid.
            loaded = load_pack(output_resolved)
            plan["pack_id"] = loaded.id
            plan["assets"] = len(loaded.assets)
        data = plan
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json)
    if dry_run:
        human = [
            (
                f"Dry run: would write pack {data['pack_id']} to {data['output']} "
                f"({data['assets']} assets)"
            ),
            *[f"  {entry['path']}" for entry in files],
            *[f"  warning: {warning}" for warning in data["warnings"]],
        ]
    else:
        human = [
            (f"Migrated {data['assets']} asset(s) into {data['output']} ({data['pack_id']})"),
            *[f"  wrote {path}" for path in data["written"]],
            *[f"  warning: {warning}" for warning in data["warnings"]],
        ]
    _emit(data, human, as_json)
