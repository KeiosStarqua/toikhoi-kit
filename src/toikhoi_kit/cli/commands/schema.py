"""TK Pack v1 JSON schema CLI commands."""

# ruff: noqa: BLE001, B008, TC004

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any

import typer

if TYPE_CHECKING:
    import yaml
    from pydantic import ValidationError

    from ...packs import PackManifest, PackValidator
    from ...packs.loader import merge_defaults
    from ...packs.models import Asset, CollectionFile

_PACK_EXPORTS = {"PackManifest", "PackValidator"}
_LOADER_EXPORTS = {"merge_defaults"}
_MODEL_EXPORTS = {"Asset", "CollectionFile"}


def _load_runtime() -> None:
    if "yaml" in globals():
        return
    import yaml
    from pydantic import ValidationError

    from ... import packs
    from ...packs import loader, models

    globals().update({"yaml": yaml, "ValidationError": ValidationError})
    globals().update({name: getattr(packs, name) for name in _PACK_EXPORTS})
    globals().update({name: getattr(loader, name) for name in _LOADER_EXPORTS})
    globals().update({name: getattr(models, name) for name in _MODEL_EXPORTS})


from .._pack_support import (
    CliError,
    _emit,
    _raise_for_exception,
)

schema_app = typer.Typer(no_args_is_help=True, help="TK Pack v1 JSON schemas.")

_SCHEMA_FILES = {
    "pack": "pack-v1.schema.json",
    "collection": "collection-v1.schema.json",
    "sample": "sample-v1.schema.json",
}
_SCHEMA_ORDER = ("pack", "collection", "sample")


def _schemas_dir() -> Path:
    # Installed wheel ships schemas under toikhoi_kit/schemas; checkouts keep them at repo root.
    package_schemas = Path(__file__).resolve().parents[2] / "schemas"
    if package_schemas.is_dir():
        return package_schemas
    repo_schemas = Path(__file__).resolve().parents[4] / "schemas"
    if repo_schemas.is_dir():
        return repo_schemas
    cwd_schemas = Path.cwd() / "schemas"
    if cwd_schemas.is_dir():
        return cwd_schemas
    raise CliError(
        "not_found",
        "schemas directory not found next to the repository or current directory",
        exit_code=4,
    )


def _normalize_schema_name(name: str) -> str:
    value = name.strip().lower()
    for suffix in (".schema.json", ".json"):
        if value.endswith(suffix):
            value = value[: -len(suffix)]
            break
    for suffix in ("-v1", "_v1"):
        if value.endswith(suffix):
            value = value[: -len(suffix)]
            break
    aliases = {
        "pack": "pack",
        "collection": "collection",
        "sample": "sample",
        "asset": "sample",
    }
    if value not in aliases:
        raise CliError(
            "not_found",
            f"unknown schema {name!r}; expected pack, collection, sample or asset",
            exit_code=4,
        )
    return aliases[value]


def _load_schema(name: str) -> dict[str, Any]:
    canonical = _normalize_schema_name(name)
    path = _schemas_dir() / _SCHEMA_FILES[canonical]
    if not path.is_file():
        raise CliError("not_found", f"schema file not found: {path}", exit_code=4)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError("corrupt_schema", f"cannot read schema {path}: {exc}", exit_code=7) from exc
    if not isinstance(data, dict):
        raise CliError("corrupt_schema", f"schema {path} is not a JSON object", exit_code=7)
    return data


def _format_pydantic_errors(exc: ValidationError, prefix: str = "") -> list[dict[str, Any]]:
    details: list[dict[str, Any]] = []
    for err in exc.errors():
        loc = ".".join(str(part) for part in err.get("loc", ()))
        if prefix:
            loc = f"{prefix}.{loc}" if loc else prefix
        details.append(
            {
                "loc": loc,
                "message": str(err.get("msg", "invalid value")),
                "type": err.get("type"),
            }
        )
    return details


def _parse_path(path: Path) -> tuple[Any, str]:
    suffix = path.suffix.lower()
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise CliError("not_found", f"cannot read {path}: {exc}", exit_code=4) from exc
    if suffix == ".json":
        try:
            return json.loads(text), "json"
        except json.JSONDecodeError as exc:
            raise CliError(
                "validation_error",
                f"invalid JSON in {path}: {exc.msg} (line {exc.lineno}, column {exc.colno})",
                exit_code=3,
            ) from exc
    if suffix == ".toml":
        try:
            return tomllib.loads(text), "toml"
        except tomllib.TOMLDecodeError as exc:
            raise CliError(
                "validation_error", f"invalid TOML in {path}: {exc}", exit_code=3
            ) from exc
    if suffix in (".yaml", ".yml"):
        try:
            return yaml.safe_load(text), "yaml"
        except yaml.YAMLError as exc:
            raise CliError(
                "validation_error", f"invalid YAML in {path}: {exc}", exit_code=3
            ) from exc
    # Unknown extension: attempt JSON first, then YAML.
    try:
        return json.loads(text), "json"
    except json.JSONDecodeError:
        try:
            return yaml.safe_load(text), "yaml"
        except yaml.YAMLError as exc:
            raise CliError(
                "validation_error",
                f"cannot parse {path} as JSON or YAML: {exc}",
                exit_code=3,
            ) from exc


def _detect_document_kind(data: dict[str, Any]) -> str:
    if "pack" in data or "collections" in data:
        return "pack"
    if "collection" in data or ("assets" in data and "schema_version" in data):
        return "collection"
    if {"id", "name", "path", "kind"} <= set(data):
        return "sample"
    if "id" in data and "path" in data:
        return "sample"
    raise CliError(
        "validation_error",
        "cannot determine schema; expected a pack manifest, collection, or asset document",
        exit_code=3,
    )


@schema_app.command("list")
def schema_list(as_json: bool = typer.Option(False, "--json")) -> None:
    """List available TK Pack v1 schemas."""
    _load_runtime()
    try:
        directory = _schemas_dir()
        rows: list[dict[str, Any]] = []
        for name in _SCHEMA_ORDER:
            path = directory / _SCHEMA_FILES[name]
            schema = _load_schema(name)
            rows.append(
                {
                    "name": name,
                    "file": path.name,
                    "title": schema.get("title"),
                    "path": str(path),
                    "aliases": ["asset"] if name == "sample" else [],
                }
            )
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json)
    human = [f"{row['name']}  {row['file']}  {row.get('title') or ''}".rstrip() for row in rows]
    _emit(rows, human, as_json)


@schema_app.command("show")
def schema_show(
    name: str = typer.Argument(..., help="pack | collection | sample | asset"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Show one JSON schema document."""
    _load_runtime()
    try:
        schema = _load_schema(name)
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json)
    typer.echo(json.dumps(schema, indent=2, ensure_ascii=False))


@schema_app.command("export")
def schema_export(
    name: str = typer.Argument(..., help="pack | collection | sample | asset"),
    fmt: str = typer.Option("json", "--format", help="Export format (json)."),
    out: Path | None = typer.Option(None, "--out", "-o", "--output", help="Output file."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Export a schema as JSON (optionally to a file)."""
    _load_runtime()
    try:
        if fmt != "json":
            raise CliError("usage_error", "schema export only supports --format json", exit_code=2)
        canonical = _normalize_schema_name(name)
        schema = _load_schema(canonical)
        if out is not None:
            target = out.expanduser()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                json.dumps(schema, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json)
    if out is None:
        typer.echo(json.dumps(schema, indent=2, ensure_ascii=False))
        return
    data = {"name": canonical, "format": "json", "out": str(target)}
    _emit(data, f"Wrote {target}", as_json)


@schema_app.command("validate")
def schema_validate(
    target: str = typer.Argument(..., help="Manifest, collection, asset or pack directory."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Validate JSON/TOML/YAML source against the pack/collection/asset models."""
    _load_runtime()
    path = Path(target).expanduser()
    try:
        if not path.exists():
            raise CliError("not_found", f"path does not exist: {path}", exit_code=4)
        if path.is_dir():
            result = PackValidator().validate(path)
            if not result.ok or result.pack is None:
                codes = {d.code for d in result.errors}
                code = (
                    "incompatible_schema"
                    if "PACK_UNSUPPORTED_SCHEMA" in codes
                    else "integrity_error"
                    if "PACK_HASH_MISMATCH" in codes
                    else "validation_error"
                )
                raise CliError(
                    code,
                    "pack validation failed: "
                    + (result.errors[0].message if result.errors else "invalid pack"),
                    exit_code={"incompatible_schema": 8, "integrity_error": 7}.get(code, 3),
                    details=[d.as_dict() for d in result.diagnostics],
                )
            data = {
                "ok": True,
                "path": str(path.resolve()),
                "schema": "pack",
                "format": "directory",
                "pack_id": result.pack.id,
                "assets": len(result.pack.assets),
                "warnings": [d.as_dict() for d in result.warnings],
            }
            _emit(
                data,
                [
                    f"OK  {path} (pack {result.pack.id}, {len(result.pack.assets)} assets)",
                    *[f"warning: {d.code}: {d.message}" for d in result.warnings],
                ],
                as_json,
            )
            return
        document, source_format = _parse_path(path)
        if not isinstance(document, dict):
            raise CliError(
                "validation_error",
                f"{path}: document must be a mapping at the top level",
                exit_code=3,
            )
        kind = _detect_document_kind(document)
        schema_version = document.get("schema_version")
        if schema_version is not None and schema_version != 1:
            raise CliError(
                "incompatible_schema",
                f"unsupported schema_version {schema_version!r}; expected 1",
                exit_code=8,
            )
        if kind == "pack":
            try:
                manifest = PackManifest.model_validate(document)
            except ValidationError as exc:
                raise CliError(
                    "validation_error",
                    f"pack manifest validation failed: {exc.errors()[0].get('msg', exc)}",
                    exit_code=3,
                    details=_format_pydantic_errors(exc),
                ) from exc
            summary: dict[str, Any] = {
                "pack_id": manifest.pack.id,
                "name": manifest.pack.name,
                "version": manifest.pack.version,
            }
        elif kind == "collection":
            try:
                collection = CollectionFile.model_validate(document)
            except ValidationError as exc:
                raise CliError(
                    "validation_error",
                    f"collection validation failed: {exc.errors()[0].get('msg', exc)}",
                    exit_code=3,
                    details=_format_pydantic_errors(exc),
                ) from exc
            details: list[dict[str, Any]] = []
            seen_ids: set[str] = set()
            for index, raw_asset in enumerate(collection.assets):
                if not isinstance(raw_asset, dict):
                    details.append(
                        {
                            "loc": f"assets.{index}",
                            "message": "asset entry must be a mapping",
                            "type": "mapping_type",
                        }
                    )
                    continue
                merged = merge_defaults(collection.defaults, raw_asset)
                try:
                    asset = Asset.model_validate(merged)
                except ValidationError as exc:
                    details.extend(_format_pydantic_errors(exc, prefix=f"assets.{index}"))
                    continue
                if asset.id in seen_ids:
                    details.append(
                        {
                            "loc": f"assets.{index}.id",
                            "message": f"duplicate asset id {asset.id!r}",
                            "type": "duplicate_id",
                        }
                    )
                seen_ids.add(asset.id)
            if details:
                raise CliError(
                    "validation_error",
                    f"collection validation failed: {details[0]['message']}",
                    exit_code=3,
                    details=details,
                )
            summary = {
                "collection_id": collection.collection.id,
                "assets": len(collection.assets),
            }
        else:
            try:
                asset = Asset.model_validate(document)
            except ValidationError as exc:
                raise CliError(
                    "validation_error",
                    f"asset validation failed: {exc.errors()[0].get('msg', exc)}",
                    exit_code=3,
                    details=_format_pydantic_errors(exc),
                ) from exc
            summary = {"asset_id": asset.id, "kind": asset.kind}
        data = {
            "ok": True,
            "path": str(path.resolve()),
            "schema": kind,
            "format": source_format,
            **summary,
        }
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json)
    schema_label = "sample" if kind == "sample" else kind
    _emit(
        data,
        [f"OK  {path} ({schema_label}, {source_format})"],
        as_json,
    )
