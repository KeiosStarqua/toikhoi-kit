"""Registration config for local, git and HTTP packs (``packs.toml``)."""

from __future__ import annotations

import json
import os
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from .diagnostics import (
    PackConflictError,
    PackDiagnostic,
    PackNotFoundError,
    PackValidationError,
)
from .loader import load_pack
from .models import pack_id_is_valid
from .paths import config_dir as default_config_dir

__all__ = ["FreshnessMode", "PackRegistry", "RegisteredPack"]

FreshnessMode = Literal["auto", "strict", "manual"]
SourceType = Literal["local", "git", "http"]

DEFAULT_PRIORITY = 100


@dataclass(frozen=True)
class RegisteredPack:
    """One pack entry in ``packs.toml``."""

    id: str
    source: str
    source_type: SourceType = "local"
    revision: str | None = None
    enabled: bool = True
    priority: int = DEFAULT_PRIORITY

    @property
    def path(self) -> Path:
        """Local source path as an absolute Path."""
        return Path(self.source).expanduser().resolve()


def _config_error(message: str) -> PackValidationError:
    return PackValidationError(
        [
            PackDiagnostic(
                code="PACK_INVALID_CONFIG",
                severity="error",
                source_file="packs.toml",
                message=message,
            )
        ]
    )


def _quote(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _normalize_source_key(pack: RegisteredPack, config_dir: Path) -> str:
    if pack.source_type == "local":
        path = Path(pack.source).expanduser()
        if not path.is_absolute():
            path = config_dir / path
        return f"local:{path.resolve()}"
    return f"{pack.source_type}:{pack.source.strip()}"


def _infer_source_type(source: str) -> SourceType:
    text = source.strip()
    if text.startswith(("http://", "https://")):
        return "http"
    if text.startswith("git+") or text.endswith(".git"):
        return "git"
    return "local"


def _parse_entry(raw: Any, index: int) -> RegisteredPack:
    if not isinstance(raw, dict):
        raise _config_error(f"packs[{index}] must be a table")
    allowed = {"id", "source", "source_type", "revision", "enabled", "priority"}
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise _config_error(f"packs[{index}] has unknown keys: {', '.join(unknown)}")
    pack_id = raw.get("id")
    source = raw.get("source")
    if not isinstance(pack_id, str) or not pack_id_is_valid(pack_id):
        raise _config_error(
            f"packs[{index}].id must be lowercase namespace/name matching the pack id pattern"
        )
    if not isinstance(source, str) or not source.strip():
        raise _config_error(f"packs[{index}].source must be a non-empty string")
    source_type = raw.get("source_type", "local")
    if source_type not in ("local", "git", "http"):
        raise _config_error(f"packs[{index}].source_type must be local, git or http")
    revision = raw.get("revision")
    if revision is not None and (not isinstance(revision, str) or not revision.strip()):
        raise _config_error(f"packs[{index}].revision must be a non-empty string")
    enabled = raw.get("enabled", True)
    if not isinstance(enabled, bool):
        raise _config_error(f"packs[{index}].enabled must be a boolean")
    priority = raw.get("priority", DEFAULT_PRIORITY)
    if isinstance(priority, bool) or not isinstance(priority, int):
        raise _config_error(f"packs[{index}].priority must be an integer")
    return RegisteredPack(
        id=pack_id,
        source=source,
        source_type=source_type,
        revision=revision,
        enabled=enabled,
        priority=priority,
    )


class PackRegistry:
    """Read/write ``packs.toml`` registration config with atomic updates."""

    def __init__(
        self,
        config_dir: Path | None = None,
        *,
        packs_file: Path | None = None,
    ) -> None:
        self.config_dir = Path(config_dir) if config_dir is not None else default_config_dir()
        self.config_dir = self.config_dir.expanduser()
        self.packs_file = (
            Path(packs_file) if packs_file is not None else self.config_dir / "packs.toml"
        )

    def _read_config(self) -> tuple[FreshnessMode, list[RegisteredPack]]:
        if not self.packs_file.exists():
            return "auto", []
        try:
            raw = tomllib.loads(self.packs_file.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise _config_error(f"cannot read {self.packs_file}: {exc}") from exc
        allowed = {"schema_version", "freshness", "packs"}
        unknown = sorted(set(raw) - allowed)
        if unknown:
            raise _config_error(f"unknown top-level keys: {', '.join(unknown)}")
        if raw.get("schema_version") != 1:
            raise _config_error(
                f"unsupported schema_version {raw.get('schema_version')!r}; expected 1"
            )
        freshness = raw.get("freshness", "auto")
        if freshness not in ("auto", "strict", "manual"):
            raise _config_error("freshness must be auto, strict or manual")
        raw_packs = raw.get("packs", [])
        if not isinstance(raw_packs, list):
            raise _config_error("packs must be an array of tables")
        entries: list[RegisteredPack] = []
        by_id: dict[str, RegisteredPack] = {}
        for index, item in enumerate(raw_packs):
            entry = _parse_entry(item, index)
            if entry.id in by_id:
                previous = by_id[entry.id]
                if _normalize_source_key(previous, self.config_dir) != _normalize_source_key(
                    entry, self.config_dir
                ):
                    raise PackConflictError(
                        f"pack id {entry.id!r} is registered from different sources "
                        f"({previous.source!r} and {entry.source!r})"
                    )
                entries = [e for e in entries if e.id != entry.id]
            by_id[entry.id] = entry
            entries.append(entry)
        return freshness, entries  # type: ignore[return-value]

    def _write_config(self, freshness: FreshnessMode, entries: list[RegisteredPack]) -> None:
        lines = ["schema_version = 1", f"freshness = {_quote(freshness)}", ""]
        for entry in sorted(entries, key=lambda e: (e.priority, e.id)):
            lines.append("[[packs]]")
            lines.append(f"id = {_quote(entry.id)}")
            lines.append(f"source = {_quote(entry.source)}")
            lines.append(f"source_type = {_quote(entry.source_type)}")
            if entry.revision is not None:
                lines.append(f"revision = {_quote(entry.revision)}")
            lines.append(f"enabled = {'true' if entry.enabled else 'false'}")
            lines.append(f"priority = {entry.priority}")
            lines.append("")
        text = "\n".join(lines).rstrip("\n") + "\n"
        self.packs_file.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".packs.toml.", dir=str(self.packs_file.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, self.packs_file)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    @property
    def freshness(self) -> FreshnessMode:
        """Configured catalog freshness mode."""
        return self._read_config()[0]

    def set_freshness(self, mode: FreshnessMode) -> None:
        """Set catalog freshness mode."""
        if mode not in ("auto", "strict", "manual"):
            raise ValueError("freshness must be auto, strict or manual")
        _, entries = self._read_config()
        self._write_config(mode, entries)

    def list_packs(self) -> list[RegisteredPack]:
        """List registered packs ordered by priority then id."""
        _, entries = self._read_config()
        return sorted(entries, key=lambda e: (e.priority, e.id))

    def add(
        self,
        pack_id: str | Path,
        source: str | Path | None = None,
        *,
        source_type: SourceType | None = None,
        revision: str | None = None,
        enabled: bool = True,
        priority: int = DEFAULT_PRIORITY,
    ) -> RegisteredPack:
        """Register or update a pack, validating its manifest and checking conflicts."""
        target_id: str | None
        if source is None:
            source = str(pack_id)
            target_id = None
        else:
            target_id = str(pack_id)
        source_text = str(source)
        resolved_type = source_type or _infer_source_type(source_text)
        if resolved_type not in ("local", "git", "http"):
            raise ValueError("source_type must be local, git or http")
        if resolved_type in ("git", "http") and "://" in source_text:
            from urllib.parse import urlsplit

            from .sources import redact_url

            parts = urlsplit(source_text.removeprefix("git+"))
            if parts.username is not None or parts.password is not None:
                raise ValueError(
                    f"refusing to store credentialed source URL: {redact_url(source_text)}"
                )
        if resolved_type == "local":
            local_path = Path(source_text).expanduser()
            if not local_path.is_absolute():
                local_path = Path.cwd() / local_path
            local_path = local_path.resolve()
            loaded = load_pack(local_path)
            stored_source = str(local_path)
        else:
            from .sources import resolve_source

            checkout = resolve_source(source_text, source_type=resolved_type, revision=revision)
            loaded = load_pack(checkout)
            stored_source = source_text
        manifest_id = loaded.id
        if target_id is not None and target_id != manifest_id:
            raise PackValidationError(
                [
                    PackDiagnostic(
                        code="PACK_ID_MISMATCH",
                        severity="error",
                        source_file="pack.toml",
                        message=(
                            f"manifest pack id {manifest_id!r} does not match "
                            f"registered id {target_id!r}"
                        ),
                    )
                ]
            )
        entry = RegisteredPack(
            id=manifest_id,
            source=stored_source,
            source_type=resolved_type,
            revision=revision,
            enabled=enabled,
            priority=priority,
        )
        freshness, entries = self._read_config()
        existing = next((e for e in entries if e.id == manifest_id), None)
        if existing is not None:
            if _normalize_source_key(existing, self.config_dir) != _normalize_source_key(
                entry, self.config_dir
            ):
                raise PackConflictError(
                    f"pack id {manifest_id!r} is already registered from source "
                    f"{existing.source!r}; remove it before adding {stored_source!r}"
                )
            entries = [e for e in entries if e.id != manifest_id]
        entries.append(entry)
        self._write_config(freshness, entries)
        return entry

    def remove(self, pack_id: str) -> None:
        """Unregister a pack; unknown ids raise PackNotFoundError."""
        freshness, entries = self._read_config()
        if not any(e.id == pack_id for e in entries):
            raise PackNotFoundError(f"pack not registered: {pack_id}")
        remaining = [e for e in entries if e.id != pack_id]
        self._write_config(freshness, remaining)

    def info(self, pack_id: str) -> RegisteredPack:
        """Return one registered pack or raise PackNotFoundError."""
        _, entries = self._read_config()
        for entry in entries:
            if entry.id == pack_id:
                return entry
        raise PackNotFoundError(f"pack not registered: {pack_id}")

    def set_enabled(self, pack_id: str, enabled: bool) -> RegisteredPack:
        """Enable or disable a registered pack."""
        freshness, entries = self._read_config()
        updated: list[RegisteredPack] = []
        found: RegisteredPack | None = None
        for entry in entries:
            if entry.id == pack_id:
                found = RegisteredPack(
                    id=entry.id,
                    source=entry.source,
                    source_type=entry.source_type,
                    revision=entry.revision,
                    enabled=enabled,
                    priority=entry.priority,
                )
                updated.append(found)
            else:
                updated.append(entry)
        if found is None:
            raise PackNotFoundError(f"pack not registered: {pack_id}")
        self._write_config(freshness, updated)
        return found

    def enable(self, pack_id: str) -> RegisteredPack:
        """Enable a registered pack."""
        return self.set_enabled(pack_id, True)

    def disable(self, pack_id: str) -> RegisteredPack:
        """Disable a registered pack."""
        return self.set_enabled(pack_id, False)

    def source_path(self, pack_id: str, *, cache_dir: Path | None = None) -> Path:
        """Resolve the local checkout path for a registered pack."""
        entry = self.info(pack_id)
        if entry.source_type == "local":
            path = Path(entry.source).expanduser()
            if not path.is_absolute():
                path = self.config_dir / path
            return path.resolve()
        from .sources import resolve_source

        return resolve_source(
            entry.source,
            source_type=entry.source_type,
            revision=entry.revision,
            cache_dir=cache_dir,
        )
