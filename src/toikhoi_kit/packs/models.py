"""Strict Pydantic models for the TK Pack System v1.0."""

from __future__ import annotations

import re
from pathlib import PurePosixPath, PureWindowsPath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

__all__ = [
    "Asset",
    "AssetKind",
    "AssetsConfig",
    "AudioInfo",
    "BuildConfig",
    "CollectionFile",
    "CollectionMeta",
    "CollectionsConfig",
    "Compatibility",
    "LoopInfo",
    "MusicInfo",
    "PackManifest",
    "PackMeta",
    "ProvenanceInfo",
    "QualityInfo",
    "QualityStatus",
    "RightsInfo",
    "pack_id_is_valid",
]

PackIdPattern = re.compile(r"^[a-z0-9][a-z0-9._-]*/[a-z0-9][a-z0-9._-]*$")
CollectionIdPattern = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")

AssetKind = Literal[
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
]
QualityStatus = Literal["unknown", "raw", "processed", "verified", "rejected"]


def is_absolute_or_unsafe_ref(value: str, *, allow_parent: bool = False) -> bool:
    """Return True when a path/glob is absolute, UNC/drive, ``~`` or NUL and unsafe."""
    if not value or "\x00" in value:
        return True
    if value.startswith(("/", "\\", "~")):
        return True
    if _WINDOWS_DRIVE_RE.match(value):
        return True
    if PurePosixPath(value).is_absolute() or PureWindowsPath(value).is_absolute():
        return True
    if not allow_parent:
        segments = value.replace("\\", "/").split("/")
        if any(segment == ".." for segment in segments):
            return True
    return False


def pack_id_is_valid(value: str) -> bool:
    """Return True for a strict lowercase ``namespace/pack-name`` pack id."""
    return bool(PackIdPattern.fullmatch(value))


class PackMeta(BaseModel):
    """Manifest ``[pack]`` metadata."""

    model_config = ConfigDict(extra="forbid", strict=True)

    id: str
    name: str
    version: str
    description: str | None = None
    authors: list[str] = Field(default_factory=list)
    license: str
    visibility: Literal["public", "private"] = "private"
    keywords: list[str] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def _check_id(cls, value: str) -> str:
        if ":" in value:
            raise ValueError("pack id must not contain ':'")
        if not pack_id_is_valid(value):
            raise ValueError(
                "pack id must be lowercase namespace/name matching "
                "^[a-z0-9][a-z0-9._-]*/[a-z0-9][a-z0-9._-]*$"
            )
        return value

    @field_validator("name", "version", "license")
    @classmethod
    def _check_non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("value must not be empty")
        return value


class Compatibility(BaseModel):
    """Optional ``[compatibility]`` metadata."""

    model_config = ConfigDict(extra="forbid", strict=True)

    kit: str | None = None

    @field_validator("kit")
    @classmethod
    def _check_kit(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("compatibility.kit must not be empty")
        return value


class CollectionsConfig(BaseModel):
    """Manifest ``[collections]`` glob configuration."""

    model_config = ConfigDict(extra="forbid", strict=True)

    include: list[str] = Field(min_length=1)
    exclude: list[str] = Field(default_factory=list)

    @field_validator("include", "exclude")
    @classmethod
    def _check_globs(cls, values: list[str]) -> list[str]:
        for pattern in values:
            if not pattern.strip():
                raise ValueError("collection glob must not be empty")
            if is_absolute_or_unsafe_ref(pattern):
                raise ValueError(f"collection glob must be relative and safe: {pattern!r}")
        return values


class AssetsConfig(BaseModel):
    """Manifest ``[assets]`` root directory configuration."""

    model_config = ConfigDict(extra="forbid", strict=True)

    root: str = "."

    @field_validator("root")
    @classmethod
    def _check_root(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("assets.root must not be empty")
        # assets.root may contain '..' for metadata-linked private packs; it must stay relative.
        if is_absolute_or_unsafe_ref(value, allow_parent=True):
            raise ValueError(f"assets.root must be relative and safe: {value!r}")
        return value


class BuildConfig(BaseModel):
    """Manifest ``[build]`` settings."""

    model_config = ConfigDict(extra="forbid", strict=True)

    strict: bool = True
    verify_hashes: bool = False


class PackManifest(BaseModel):
    """Pack manifest parsed from ``pack.toml``/``pack.yaml``/``pack.yml``."""

    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal[1]
    pack: PackMeta
    compatibility: Compatibility | None = None
    collections: CollectionsConfig
    assets: AssetsConfig = Field(default_factory=AssetsConfig)
    build: BuildConfig = Field(default_factory=BuildConfig)
    extensions: dict[str, Any] = Field(default_factory=dict)


class CollectionMeta(BaseModel):
    """Collection metadata mapping."""

    model_config = ConfigDict(extra="forbid", strict=True)

    id: str
    name: str | None = None
    description: str | None = None

    @field_validator("id")
    @classmethod
    def _check_id(cls, value: str) -> str:
        if not CollectionIdPattern.fullmatch(value):
            raise ValueError("collection id must match ^[A-Za-z0-9][A-Za-z0-9._-]*$")
        return value


class CollectionFile(BaseModel):
    """Collection metadata file with defaults and raw asset entries."""

    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal[1]
    collection: CollectionMeta
    defaults: dict[str, Any] = Field(default_factory=dict)
    assets: list[dict[str, Any]]

    @model_validator(mode="after")
    def _check_defaults(self) -> CollectionFile:
        for forbidden in ("id", "path"):
            if forbidden in self.defaults:
                raise ValueError(f"collection defaults must not define {forbidden!r}")
        return self


class MusicInfo(BaseModel):
    """Nested musical metadata."""

    model_config = ConfigDict(extra="forbid", strict=True)

    bpm: float | None = Field(default=None, gt=0)
    key: str | None = None
    chord: str | None = None
    bars: float | None = Field(default=None, gt=0)
    time_signature: str | None = None
    root_note: str | None = None
    midi_note: int | None = Field(default=None, ge=0, le=127)
    tuning_hz: float | None = Field(default=None, gt=0)


class AudioInfo(BaseModel):
    """Nested audio metadata; legacy fields are preserved as extras."""

    model_config = ConfigDict(extra="allow", strict=True)

    format: str | None = None
    codec: str | None = None
    sample_rate: int | None = Field(default=None, gt=0)
    channels: int | None = Field(default=None, gt=0)
    bit_depth: int | None = Field(default=None, gt=0)
    frames: int | None = Field(default=None, ge=0)
    duration: float | None = Field(default=None, gt=0)
    peak_dbfs: float | None = None
    rms_dbfs: float | None = None
    lufs: float | None = None
    dc_offset: float | None = None
    sha256: str | None = None

    @field_validator("sha256")
    @classmethod
    def _check_sha(cls, value: str | None) -> str | None:
        if value is not None and not _SHA256_RE.fullmatch(value):
            raise ValueError("sha256 must be a 64-character hex string")
        return value.lower() if value is not None else None


class LoopInfo(BaseModel):
    """Nested loop metadata."""

    model_config = ConfigDict(extra="forbid", strict=True)

    enabled: bool | None = None
    start_frame: int | None = Field(default=None, ge=0)
    end_frame: int | None = Field(default=None, ge=0)
    crossfade_ms: float | None = Field(default=None, ge=0)
    seamless: bool | None = None

    @model_validator(mode="after")
    def _check_frames(self) -> LoopInfo:
        if (
            self.start_frame is not None
            and self.end_frame is not None
            and self.end_frame < self.start_frame
        ):
            raise ValueError("loop.end_frame must be >= loop.start_frame")
        return self


class QualityInfo(BaseModel):
    """Nested quality-control metadata."""

    model_config = ConfigDict(extra="forbid", strict=True)

    status: QualityStatus = "unknown"
    qc_passed: bool | None = None
    score: float | None = None
    checks: Any = None
    analysis: dict[str, Any] | None = None


class ProvenanceInfo(BaseModel):
    """Nested provenance metadata; legacy fields are preserved as extras."""

    model_config = ConfigDict(extra="allow", strict=True)

    type: str | None = None
    provider: str | None = None
    model: str | None = None
    parent_assets: list[str] = Field(default_factory=list)
    processing: Any = None


class RightsInfo(BaseModel):
    """Nested rights metadata."""

    model_config = ConfigDict(extra="forbid", strict=True)

    license: str | None = None
    redistribution: str | bool | None = None


class Asset(BaseModel):
    """Canonical asset record; unknown top-level legacy keys are preserved."""

    model_config = ConfigDict(extra="allow", strict=True)

    id: str
    name: str
    path: str
    kind: AssetKind
    instrument: str | None = None
    category: str | None = None
    description: str | None = None
    tags: list[str] = Field(default_factory=list)
    music: MusicInfo | None = None
    audio: AudioInfo | None = None
    loop: LoopInfo | None = None
    quality: QualityInfo | None = None
    provenance: ProvenanceInfo | None = None
    rights: RightsInfo | None = None
    reuse_notes: str | None = None
    extensions: dict[str, Any] | None = None

    @field_validator("id")
    @classmethod
    def _check_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("asset id must not be empty")
        if value != value.strip():
            raise ValueError("asset id must not have surrounding whitespace")
        if ":" in value:
            raise ValueError("asset id must not contain ':'")
        return value

    @field_validator("name")
    @classmethod
    def _check_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("asset name must not be empty")
        return value

    @field_validator("path")
    @classmethod
    def _check_path(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("asset path must not be empty")
        if is_absolute_or_unsafe_ref(value):
            raise ValueError(f"asset path must be relative and contain no traversal: {value!r}")
        return value
