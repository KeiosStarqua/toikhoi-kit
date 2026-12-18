"""Lyrics artifact validation (timestamps, ordering, structure)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .models import SCHEMA_VERSION, LyricsArtifact


def validate_artifact(artifact: LyricsArtifact | Mapping[str, Any]) -> dict[str, Any]:
    """Check artifact shape and timing consistency; returns an issue list."""
    if isinstance(artifact, Mapping):
        data = artifact
        art = LyricsArtifact.from_dict(artifact)
    else:
        art = artifact
        data = artifact.to_dict()

    issues: list[str] = []
    if data.get("schema_version") != SCHEMA_VERSION:
        issues.append(f"schema_version must be {SCHEMA_VERSION}")
    if data.get("type") != "lyrics":
        issues.append("type must be 'lyrics'")
    if not art.lines:
        issues.append("artifact has no lyric lines")

    previous_start: int | None = None
    previous_end: int | None = None
    for line in art.lines:
        label = f"line {line.id}"
        if not line.text.strip():
            issues.append(f"{label}: empty text")
        if line.start_ms is None or line.end_ms is None:
            issues.append(f"{label}: missing line timestamps")
        else:
            if line.start_ms < 0:
                issues.append(f"{label}: negative start_ms")
            if line.end_ms < line.start_ms:
                issues.append(f"{label}: end_ms before start_ms")
            if art.duration_ms is not None and line.end_ms > art.duration_ms:
                issues.append(f"{label}: ends after duration_ms")
            if previous_start is not None and line.start_ms < previous_start:
                issues.append(f"{label}: starts before previous line")
            if previous_end is not None and line.start_ms < previous_end:
                issues.append(f"{label}: overlaps previous line")
            previous_start = line.start_ms
            previous_end = line.end_ms
        for index, word in enumerate(line.words, start=1):
            wlabel = f"{label} word {index}"
            if not word.text.strip():
                issues.append(f"{wlabel}: empty text")
            if word.start_ms is None or word.end_ms is None:
                issues.append(f"{wlabel}: missing timestamps")
                continue
            if word.start_ms < 0:
                issues.append(f"{wlabel}: negative start_ms")
            if word.end_ms < word.start_ms:
                issues.append(f"{wlabel}: end_ms before start_ms")
            if line.start_ms is not None and word.start_ms < line.start_ms:
                issues.append(f"{wlabel}: starts before line")
            if line.end_ms is not None and word.end_ms > line.end_ms:
                issues.append(f"{wlabel}: ends after line")
    return {
        "ok": not issues,
        "issues": issues,
        "line_count": len(art.lines),
        "word_count": sum(len(line.words) for line in art.lines),
    }


__all__ = ["validate_artifact"]
