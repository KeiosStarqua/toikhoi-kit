"""Manifest/collection discovery, validation and asset normalization."""

from __future__ import annotations

import copy
import hashlib
import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from ..theory import parse_key
from .diagnostics import PackDiagnostic, PackValidationError
from .models import (
    Asset,
    CollectionFile,
    PackManifest,
)

__all__ = [
    "LoadedAsset",
    "LoadedCollection",
    "LoadedPack",
    "PackValidator",
    "SourceFileState",
    "ValidationResult",
    "discover_manifest",
    "load_pack",
    "pack_fingerprint",
    "scan_source_files",
]

MANIFEST_FILENAMES = ("pack.toml", "pack.yaml", "pack.yml")
_TOML_ASSET_HEADER = re.compile(r"^\s*\[\[\s*assets\s*\]\]\s*(?:#.*)?$")


def _error(
    code: str,
    message: str,
    *,
    source_file: str | None = None,
    source_pointer: str | None = None,
    asset_id: str | None = None,
) -> PackDiagnostic:
    return PackDiagnostic(
        code=code,
        severity="error",
        source_file=source_file,
        source_pointer=source_pointer,
        asset_id=asset_id,
        message=message,
    )


def _warning(
    code: str,
    message: str,
    *,
    source_file: str | None = None,
    source_pointer: str | None = None,
    asset_id: str | None = None,
) -> PackDiagnostic:
    return PackDiagnostic(
        code=code,
        severity="warning",
        source_file=source_file,
        source_pointer=source_pointer,
        asset_id=asset_id,
        message=message,
    )


def _loc_str(loc: tuple[Any, ...]) -> str:
    return ".".join(str(part) for part in loc)


def _loc_pointer(loc: tuple[Any, ...]) -> str:
    return "".join(f"/{str(part).replace('~', '~0').replace('/', '~1')}" for part in loc)


def _pydantic_diags(
    exc: ValidationError,
    *,
    code: str,
    source_file: str,
    pointer_prefix: str = "",
    asset_id: str | None = None,
    path_code: bool = False,
) -> list[PackDiagnostic]:
    diagnostics: list[PackDiagnostic] = []
    for err in exc.errors():
        loc = tuple(err.get("loc", ()))
        msg = str(err.get("msg", "invalid value"))
        loc_text = _loc_str(loc)
        message = f"{loc_text}: {msg}" if loc_text else msg
        diag_code = code
        if path_code and loc and any(str(part) == "path" for part in loc):
            diag_code = "PACK_INVALID_PATH"
        diagnostics.append(
            PackDiagnostic(
                code=diag_code,
                severity="error",
                source_file=source_file,
                source_pointer=(pointer_prefix or "") + _loc_pointer(loc) or None,
                asset_id=asset_id,
                message=message,
            )
        )
    return diagnostics


def _resolve_root(pack_dir: str | Path) -> Path:
    root = Path(pack_dir).expanduser()
    if not root.exists():
        raise PackValidationError(
            [_error("PACK_MISSING_FILE", f"pack directory does not exist: {root}")]
        )
    if not root.is_dir():
        raise PackValidationError(
            [_error("PACK_INVALID_PATH", f"pack path is not a directory: {root}")]
        )
    return root.resolve()


def discover_manifest(pack_dir: str | Path) -> Path:
    """Find exactly one manifest (``pack.toml`` preferred) in a pack directory."""
    root = _resolve_root(pack_dir)
    found = [root / name for name in MANIFEST_FILENAMES if (root / name).is_file()]
    if not found:
        raise PackValidationError(
            [
                _error(
                    "PACK_MISSING_FILE",
                    "no pack manifest (pack.toml, pack.yaml or pack.yml) found in pack root",
                )
            ]
        )
    if len(found) > 1:
        names = ", ".join(path.name for path in found)
        raise PackValidationError(
            [
                _error(
                    "PACK_DUPLICATE_MANIFEST",
                    f"multiple pack manifests found: {names}",
                )
            ]
        )
    return found[0]


def _parse_structured(
    path: Path, *, source_file: str, invalid_code: str
) -> tuple[dict[str, Any] | None, str | None, list[PackDiagnostic]]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return (
            None,
            None,
            [_error(invalid_code, f"cannot read {source_file}: {exc}", source_file=source_file)],
        )
    suffix = path.suffix.lower()
    if suffix == ".toml":
        try:
            data = tomllib.loads(text)
        except tomllib.TOMLDecodeError as exc:
            return (
                None,
                text,
                [_error(invalid_code, f"invalid TOML: {exc}", source_file=source_file)],
            )
    elif suffix in (".yaml", ".yml"):
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            return (
                None,
                text,
                [_error(invalid_code, f"invalid YAML: {exc}", source_file=source_file)],
            )
    else:
        return (
            None,
            text,
            [
                _error(
                    invalid_code,
                    f"unsupported file extension {suffix!r}; expected .toml, .yaml or .yml",
                    source_file=source_file,
                )
            ],
        )
    if not isinstance(data, dict):
        return (
            None,
            text,
            [
                _error(
                    invalid_code,
                    "file must contain a mapping at the top level",
                    source_file=source_file,
                )
            ],
        )
    return data, text, []


def _load_manifest(
    root: Path,
) -> tuple[Path, str, PackManifest | None, list[PackDiagnostic]]:
    try:
        manifest_path = discover_manifest(root)
    except PackValidationError as exc:
        return root / MANIFEST_FILENAMES[0], "", None, list(exc.diagnostics)
    source_file = manifest_path.name
    raw, text, parse_diags = _parse_structured(
        manifest_path, source_file=source_file, invalid_code="PACK_INVALID_MANIFEST"
    )
    if parse_diags or raw is None:
        return manifest_path, text or "", None, parse_diags
    assert raw is not None
    if raw.get("schema_version") != 1:
        return (
            manifest_path,
            text or "",
            None,
            [
                _error(
                    "PACK_UNSUPPORTED_SCHEMA",
                    f"unsupported schema_version {raw.get('schema_version')!r}; expected 1",
                    source_file=source_file,
                )
            ],
        )
    try:
        manifest = PackManifest.model_validate(raw)
    except ValidationError as exc:
        return (
            manifest_path,
            text or "",
            None,
            _pydantic_diags(exc, code="PACK_INVALID_MANIFEST", source_file=source_file),
        )
    return manifest_path, text or "", manifest, []


def _line_map(suffix: str, text: str) -> dict[int, int]:
    """Map raw collection ``assets`` indexes to 1-based source lines."""
    if suffix.lower() in (".yaml", ".yml"):
        try:
            node = yaml.compose(text)
        except yaml.YAMLError:
            return {}
        if isinstance(node, yaml.MappingNode):
            for key_node, value_node in node.value:
                if (
                    isinstance(key_node, yaml.ScalarNode)
                    and key_node.value == "assets"
                    and isinstance(value_node, yaml.SequenceNode)
                ):
                    return {
                        index: item.start_mark.line + 1
                        for index, item in enumerate(value_node.value)
                    }
        return {}
    if suffix.lower() == ".toml":
        lines = [
            lineno
            for lineno, line in enumerate(text.splitlines(), start=1)
            if _TOML_ASSET_HEADER.match(line)
        ]
        return {index: lineno for index, lineno in enumerate(lines)}
    return {}


def _collection_file_list(
    root: Path, manifest: PackManifest
) -> tuple[list[Path], list[PackDiagnostic]]:
    diagnostics: list[PackDiagnostic] = []
    excluded: set[Path] = set()
    for pattern in manifest.collections.exclude:
        try:
            excluded.update(path.resolve() for path in root.glob(pattern))
        except (ValueError, NotImplementedError) as exc:
            diagnostics.append(
                _error(
                    "PACK_INVALID_PATH",
                    f"invalid exclude glob {pattern!r}: {exc}",
                    source_file=root.name,
                )
            )
    matched: dict[str, Path] = {}
    for pattern in manifest.collections.include:
        try:
            candidates = list(root.glob(pattern))
        except (ValueError, NotImplementedError) as exc:
            diagnostics.append(
                _error(
                    "PACK_INVALID_PATH",
                    f"invalid collection glob {pattern!r}: {exc}",
                    source_file=root.name,
                )
            )
            continue
        for candidate in candidates:
            try:
                rel = candidate.relative_to(root)
            except ValueError:
                rel = candidate
            rel_posix = rel.as_posix()
            resolved = candidate.resolve()
            if resolved in excluded:
                continue
            if resolved != root and root not in resolved.parents:
                diagnostics.append(
                    _error(
                        "PACK_INVALID_PATH",
                        f"collection path escapes pack root: {rel_posix}",
                        source_file=rel_posix,
                    )
                )
                continue
            if not resolved.is_file():
                continue
            matched[rel_posix] = resolved
    return [matched[key] for key in sorted(matched)], diagnostics


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True)
class SourceFileState:
    """Stat and content fingerprint for one source metadata file."""

    source_file: str
    file_type: str
    path: Path
    file_size: int
    mtime_ns: int
    sha256: str


def _state_for(root: Path, path: Path, file_type: str) -> SourceFileState:
    stat = path.stat()
    try:
        rel = path.relative_to(root).as_posix()
    except ValueError:
        rel = path.name
    return SourceFileState(
        source_file=rel,
        file_type=file_type,
        path=path,
        file_size=stat.st_size,
        mtime_ns=stat.st_mtime_ns,
        sha256=_file_sha256(path),
    )


def _metadata_fingerprint(states: list[SourceFileState]) -> str:
    payload = json.dumps(
        [[s.source_file, s.file_type, s.file_size, s.mtime_ns, s.sha256] for s in states],
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True)
class SourceScan:
    """Manifest plus discovered collection files without parsing collections."""

    root: Path
    manifest_path: Path
    manifest: PackManifest
    collection_paths: list[Path]
    source_files: list[SourceFileState]
    fingerprint: str


def _scan_source(pack_dir: str | Path) -> tuple[SourceScan | None, list[PackDiagnostic]]:
    root = Path(pack_dir).expanduser()
    if not root.exists() or not root.is_dir():
        return None, [
            _error(
                "PACK_MISSING_FILE" if not root.exists() else "PACK_INVALID_PATH",
                (
                    f"pack directory does not exist: {root}"
                    if not root.exists()
                    else f"pack path is not a directory: {root}"
                ),
            )
        ]
    root = root.resolve()
    manifest_path, _text, manifest, diagnostics = _load_manifest(root)
    if diagnostics or manifest is None:
        return None, diagnostics
    collection_paths, coll_diags = _collection_file_list(root, manifest)
    if coll_diags:
        return None, coll_diags
    states = [_state_for(root, manifest_path, "manifest")]
    states.extend(_state_for(root, path, "collection") for path in collection_paths)
    return (
        SourceScan(
            root=root,
            manifest_path=manifest_path,
            manifest=manifest,
            collection_paths=collection_paths,
            source_files=states,
            fingerprint=_metadata_fingerprint(states),
        ),
        [],
    )


def scan_source_files(pack_dir: str | Path) -> SourceScan:
    """Scan a pack's manifest and collection files with stat/content fingerprints."""
    scan, diagnostics = _scan_source(pack_dir)
    if diagnostics or scan is None:
        raise PackValidationError(diagnostics or [_error("PACK_INVALID_MANIFEST", "invalid pack")])
    return scan


def pack_fingerprint(pack_dir: str | Path) -> str:
    """Fingerprint a pack's manifest and collection files by stat and content hash."""
    return scan_source_files(pack_dir).fingerprint


def _merge_value(base: Any, override: Any) -> Any:
    if isinstance(base, dict) and isinstance(override, dict):
        result = copy.deepcopy(base)
        for key, value in override.items():
            if key in result and isinstance(result[key], dict) and isinstance(value, dict):
                result[key] = _merge_value(result[key], value)
            else:
                result[key] = copy.deepcopy(value)
        return result
    return copy.deepcopy(override)


def merge_defaults(defaults: dict[str, Any], asset: dict[str, Any]) -> dict[str, Any]:
    """Merge collection defaults into an asset with recursive object merging."""
    merged = _merge_value(defaults, asset)
    if not isinstance(merged, dict):  # pragma: no cover - validated inputs
        return copy.deepcopy(asset)
    return merged


@dataclass(frozen=True)
class LoadedAsset:
    """Normalized asset with resolved path, source mapping and availability."""

    asset: Asset
    pack_id: str
    uid: str
    collection_id: str
    relative_path: str
    resolved_path: Path
    available: bool
    sha256: str | None
    declared_sha256: str | None
    source_file: str
    source_pointer: str
    source_line: int | None
    pitch_class: int | None
    musical_mode: str | None
    music_key: str | None

    @property
    def asset_id(self) -> str:
        """Asset id."""
        return self.asset.id

    @property
    def id(self) -> str:
        """Asset id convenience alias."""
        return self.asset.id

    @property
    def metadata(self) -> dict[str, Any]:
        """Full asset metadata including preserved legacy/extra fields."""
        return self.asset.model_dump(mode="json")


@dataclass(frozen=True)
class LoadedCollection:
    """A validated collection file."""

    id: str
    name: str | None
    description: str | None
    source_file: str
    source_pointer: str = "/collection"
    asset_ids: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class LoadedPack:
    """Fully validated local pack with normalized assets."""

    root: Path
    manifest_path: Path
    manifest: PackManifest
    collections: list[LoadedCollection] = field(default_factory=list)
    assets: list[LoadedAsset] = field(default_factory=list)
    source_files: list[SourceFileState] = field(default_factory=list)
    fingerprint: str = ""
    diagnostics: list[PackDiagnostic] = field(default_factory=list)

    @property
    def id(self) -> str:
        """Pack id from manifest ``[pack].id``."""
        return self.manifest.pack.id

    @property
    def name(self) -> str:
        """Pack name from manifest ``[pack].name``."""
        return self.manifest.pack.name

    @property
    def version(self) -> str:
        """Pack version from manifest ``[pack].version``."""
        return self.manifest.pack.version

    @property
    def assets_root(self) -> Path:
        """Authorized absolute assets root from ``[assets].root``."""
        return (self.root / self.manifest.assets.root).resolve()

    @property
    def samples(self) -> list[LoadedAsset]:
        """Compatibility alias for assets."""
        return self.assets

    def get_asset(self, asset_id: str) -> LoadedAsset | None:
        """Return a loaded asset by asset id."""
        for asset in self.assets:
            if asset.asset_id == asset_id:
                return asset
        return None

    def get_sample(self, sample_id: str) -> LoadedAsset | None:
        """Compatibility alias for get_asset."""
        return self.get_asset(sample_id)

    def asset_path(self, asset_id: str) -> Path:
        """Return the resolved absolute path for an asset id."""
        loaded = self.get_asset(asset_id)
        if loaded is None:
            raise ValueError(f"asset {asset_id!r} not found in pack {self.id!r}")
        return loaded.resolved_path

    def sample_path(self, sample_id: str) -> Path:
        """Compatibility alias for asset_path."""
        return self.asset_path(sample_id)


@dataclass(frozen=True)
class ValidationResult:
    """Result of validating a pack directory."""

    ok: bool
    pack: LoadedPack | None
    diagnostics: list[PackDiagnostic] = field(default_factory=list)

    @property
    def errors(self) -> list[PackDiagnostic]:
        """Error-severity diagnostics."""
        return [d for d in self.diagnostics if d.severity == "error"]

    @property
    def warnings(self) -> list[PackDiagnostic]:
        """Warning-severity diagnostics."""
        return [d for d in self.diagnostics if d.severity == "warning"]


def _as_positive_float(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if number > 0 else None


def _as_positive_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if value > 0 else None


def _normalize_key(key: str | None) -> tuple[int | None, str | None]:
    if not key:
        return None, None
    try:
        parsed = parse_key(key)
    except (ValueError, TypeError):
        return None, None
    return parsed.tonic_pc, parsed.mode


def _load_collection(
    root: Path,
    pack_id: str,
    manifest: PackManifest,
    collection_path: Path,
    seen_asset_ids: set[str],
    seen_collection_ids: set[str],
) -> tuple[LoadedCollection | None, list[LoadedAsset], list[PackDiagnostic]]:
    diagnostics: list[PackDiagnostic] = []
    try:
        source_file = collection_path.relative_to(root).as_posix()
    except ValueError:
        source_file = str(collection_path)
    raw, text, parse_diags = _parse_structured(
        collection_path, source_file=source_file, invalid_code="PACK_INVALID_COLLECTION"
    )
    if parse_diags or raw is None:
        return None, [], parse_diags
    assert raw is not None
    if raw.get("schema_version") != 1:
        return (
            None,
            [],
            [
                _error(
                    "PACK_UNSUPPORTED_SCHEMA",
                    f"unsupported schema_version {raw.get('schema_version')!r}; expected 1",
                    source_file=source_file,
                )
            ],
        )
    try:
        collection = CollectionFile.model_validate(raw)
    except ValidationError as exc:
        for err in exc.errors():
            loc = tuple(err.get("loc", ()))
            msg = str(err.get("msg", "invalid value"))
            loc_text = _loc_str(loc)
            message = f"{loc_text}: {msg}" if loc_text else msg
            code = "PACK_INVALID_DEFAULTS" if "defaults" in message else "PACK_INVALID_COLLECTION"
            diagnostics.append(
                _error(
                    code,
                    message,
                    source_file=source_file,
                    source_pointer=_loc_pointer(loc) or None,
                )
            )
        return None, [], diagnostics
    if collection.collection.id in seen_collection_ids:
        return (
            None,
            [],
            [
                _error(
                    "PACK_DUPLICATE_COLLECTION_ID",
                    f"duplicate collection id {collection.collection.id!r}",
                    source_file=source_file,
                    source_pointer="/collection/id",
                )
            ],
        )
    seen_collection_ids.add(collection.collection.id)
    line_map = _line_map(collection_path.suffix, text or "")
    assets_root = (root / manifest.assets.root).resolve()
    loaded_assets: list[LoadedAsset] = []
    asset_ids: list[str] = []
    for index, raw_asset in enumerate(collection.assets):
        pointer = f"/assets/{index}"
        source_line = line_map.get(index)
        raw_id = raw_asset.get("id") if isinstance(raw_asset, dict) else None
        asset_id_hint = raw_id if isinstance(raw_id, str) and raw_id else None
        if not isinstance(raw_asset, dict):
            diagnostics.append(
                _error(
                    "PACK_INVALID_ASSET",
                    "asset entry must be a mapping",
                    source_file=source_file,
                    source_pointer=pointer,
                )
            )
            continue
        merged = merge_defaults(collection.defaults, raw_asset)
        try:
            asset = Asset.model_validate(merged)
        except ValidationError as exc:
            diagnostics.extend(
                _pydantic_diags(
                    exc,
                    code="PACK_INVALID_ASSET",
                    source_file=source_file,
                    pointer_prefix=pointer,
                    asset_id=asset_id_hint,
                    path_code=True,
                )
            )
            continue
        if asset.id in seen_asset_ids:
            diagnostics.append(
                _error(
                    "PACK_DUPLICATE_ASSET_ID",
                    f"duplicate asset id {asset.id!r}",
                    source_file=source_file,
                    source_pointer=pointer,
                    asset_id=asset.id,
                )
            )
            continue
        seen_asset_ids.add(asset.id)
        resolved = (assets_root / asset.path).resolve()
        if resolved != assets_root and assets_root not in resolved.parents:
            diagnostics.append(
                _error(
                    "PACK_INVALID_PATH",
                    f"asset path escapes assets root: {asset.path!r}",
                    source_file=source_file,
                    source_pointer=pointer,
                    asset_id=asset.id,
                )
            )
            continue
        audio = asset.audio
        declared_sha = audio.sha256 if audio is not None else None
        available = resolved.is_file()
        computed_sha: str | None = None
        if available:
            computed_sha = _file_sha256(resolved)
            if manifest.build.verify_hashes and declared_sha and computed_sha != declared_sha:
                diagnostics.append(
                    _error(
                        "PACK_HASH_MISMATCH",
                        f"sha256 mismatch for asset {asset.id!r}: "
                        f"declared {declared_sha}, computed {computed_sha}",
                        source_file=source_file,
                        source_pointer=pointer,
                        asset_id=asset.id,
                    )
                )
                continue
        else:
            diagnostics.append(
                _warning(
                    "PACK_MISSING_FILE",
                    f"asset file is missing: {resolved}",
                    source_file=source_file,
                    source_pointer=pointer,
                    asset_id=asset.id,
                )
            )
        extras = asset.model_extra or {}
        music = asset.music
        legacy_key = extras.get("key")
        music_key = (
            music.key
            if music is not None and music.key is not None
            else (legacy_key if isinstance(legacy_key, str) else None)
        )
        pitch_class, musical_mode = _normalize_key(music_key)
        loaded_assets.append(
            LoadedAsset(
                asset=asset,
                pack_id=pack_id,
                uid=f"{pack_id}:{asset.id}",
                collection_id=collection.collection.id,
                relative_path=asset.path,
                resolved_path=resolved,
                available=available,
                sha256=computed_sha,
                declared_sha256=declared_sha,
                source_file=source_file,
                source_pointer=pointer,
                source_line=source_line,
                pitch_class=pitch_class,
                musical_mode=musical_mode,
                music_key=music_key,
            )
        )
        asset_ids.append(asset.id)
    loaded_collection = LoadedCollection(
        id=collection.collection.id,
        name=collection.collection.name,
        description=collection.collection.description,
        source_file=source_file,
        asset_ids=asset_ids,
    )
    return loaded_collection, loaded_assets, diagnostics


def _collect_pack(pack_dir: str | Path) -> tuple[LoadedPack | None, list[PackDiagnostic]]:
    scan, scan_diags = _scan_source(pack_dir)
    if scan_diags or scan is None:
        return None, scan_diags
    assert scan is not None
    diagnostics: list[PackDiagnostic] = []
    collections: list[LoadedCollection] = []
    assets: list[LoadedAsset] = []
    seen_asset_ids: set[str] = set()
    seen_collection_ids: set[str] = set()
    for path in scan.collection_paths:
        coll, coll_assets, coll_diags = _load_collection(
            scan.root,
            scan.manifest.pack.id,
            scan.manifest,
            path,
            seen_asset_ids,
            seen_collection_ids,
        )
        diagnostics.extend(coll_diags)
        if coll is not None:
            collections.append(coll)
        assets.extend(coll_assets)
    errors = [d for d in diagnostics if d.severity == "error"]
    if errors:
        return None, diagnostics
    warnings = [d for d in diagnostics if d.severity == "warning"]
    loaded = LoadedPack(
        root=scan.root,
        manifest_path=scan.manifest_path,
        manifest=scan.manifest,
        collections=collections,
        assets=assets,
        source_files=scan.source_files,
        fingerprint=scan.fingerprint,
        diagnostics=warnings,
    )
    return loaded, diagnostics


class PackValidator:
    """Validate a pack directory and expose structured diagnostics."""

    def validate(self, pack_dir: str | Path) -> ValidationResult:
        """Validate manifest, collections, assets and paths in ``pack_dir``."""
        pack, diagnostics = _collect_pack(pack_dir)
        errors = [d for d in diagnostics if d.severity == "error"]
        return ValidationResult(ok=not errors, pack=pack, diagnostics=diagnostics)


def load_pack(pack_dir: str | Path) -> LoadedPack:
    """Load and validate a local pack directory, raising on errors."""
    pack, diagnostics = _collect_pack(pack_dir)
    if pack is None or any(d.severity == "error" for d in diagnostics):
        raise PackValidationError(diagnostics)
    return pack
