"""Lyrics artifact and job models.

Timestamps in artifacts are integer milliseconds. Missing provider timestamps stay
``None`` instead of being fabricated.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

SCHEMA_VERSION = 1
ARTIFACT_TYPE = "lyrics"


@dataclass(frozen=True)
class LyricWord:
    """One timed or untimed lyric word."""

    text: str
    start_ms: int | None = None
    end_ms: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"text": self.text, "start_ms": self.start_ms, "end_ms": self.end_ms}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> LyricWord:
        return cls(
            text=str(data.get("text", "")),
            start_ms=_optional_int(data.get("start_ms")),
            end_ms=_optional_int(data.get("end_ms")),
        )


@dataclass(frozen=True)
class LyricLine:
    """One lyric line with optional word timings."""

    id: int
    text: str
    start_ms: int | None = None
    end_ms: int | None = None
    words: tuple[LyricWord, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "text": self.text,
            "start_ms": self.start_ms,
            "end_ms": self.end_ms,
            "words": [word.to_dict() for word in self.words],
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> LyricLine:
        words = tuple(
            LyricWord.from_dict(item)
            for item in data.get("words") or ()
            if isinstance(item, Mapping)
        )
        return cls(
            id=int(data.get("id", 0)),
            text=str(data.get("text", "")),
            start_ms=_optional_int(data.get("start_ms")),
            end_ms=_optional_int(data.get("end_ms")),
            words=words,
        )


@dataclass(frozen=True)
class LyricsArtifact:
    """Normalized lyrics output independent of provider response format."""

    provider: str
    model: str
    language: str
    duration_ms: int | None
    lines: tuple[LyricLine, ...] = ()
    schema_version: int = SCHEMA_VERSION
    type: str = ARTIFACT_TYPE

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "type": self.type,
            "provider": self.provider,
            "model": self.model,
            "language": self.language,
            "duration_ms": self.duration_ms,
            "lines": [line.to_dict() for line in self.lines],
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> LyricsArtifact:
        lines = tuple(
            LyricLine.from_dict(item)
            for item in data.get("lines") or ()
            if isinstance(item, Mapping)
        )
        return cls(
            schema_version=int(data.get("schema_version", SCHEMA_VERSION)),
            type=str(data.get("type", ARTIFACT_TYPE)),
            provider=str(data.get("provider", "")),
            model=str(data.get("model", "")),
            language=str(data.get("language", "auto")),
            duration_ms=_optional_int(data.get("duration_ms")),
            lines=lines,
        )


@dataclass
class LyricsJob:
    """Persistent job row; remote ids allow resuming without double billing."""

    id: str
    audio_hash: str
    audio_path: str
    provider: str
    model: str
    language: str
    status: str
    remote_asset_id: str | None = None
    remote_task_id: str | None = None
    duration_ms: int | None = None
    cost_credits: float | None = None
    result_path: str | None = None
    error_message: str | None = None
    created_at: int = 0
    updated_at: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "audio_hash": self.audio_hash,
            "audio_path": self.audio_path,
            "provider": self.provider,
            "model": self.model,
            "language": self.language,
            "remote_asset_id": self.remote_asset_id,
            "remote_task_id": self.remote_task_id,
            "status": self.status,
            "duration_ms": self.duration_ms,
            "cost_credits": self.cost_credits,
            "result_path": self.result_path,
            "error_message": self.error_message,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> LyricsJob:
        data = dict(row)
        return cls(
            id=str(data["id"]),
            audio_hash=str(data["audio_hash"]),
            audio_path=str(data["audio_path"]),
            provider=str(data["provider"]),
            model=str(data["model"]),
            language=str(data["language"]),
            status=str(data["status"]),
            remote_asset_id=_optional_str(data.get("remote_asset_id")),
            remote_task_id=_optional_str(data.get("remote_task_id")),
            duration_ms=_optional_int(data.get("duration_ms")),
            cost_credits=_optional_float(data.get("cost_credits")),
            result_path=_optional_str(data.get("result_path")),
            error_message=_optional_str(data.get("error_message")),
            created_at=int(data.get("created_at") or 0),
            updated_at=int(data.get("updated_at") or 0),
        )


def _optional_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return round(float(value))
    except (TypeError, ValueError):
        return None


def _optional_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _optional_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value)
    return text if text else None


__all__ = [
    "ARTIFACT_TYPE",
    "SCHEMA_VERSION",
    "LyricLine",
    "LyricWord",
    "LyricsArtifact",
    "LyricsJob",
]
