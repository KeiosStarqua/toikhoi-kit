"""Content-addressed lyrics cache keys."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .models import SCHEMA_VERSION


def hash_audio(path: str | Path) -> str:
    """SHA-256 of file bytes (renaming a file keeps the same hash)."""
    with Path(path).open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def build_cache_key(
    audio_hash: str,
    provider: str,
    model: str,
    language: str,
    *,
    schema_version: int = SCHEMA_VERSION,
) -> str:
    """Stable hash of audio content plus provider configuration."""
    payload = {
        "audio_hash": audio_hash,
        "provider": provider,
        "model": model,
        "language": language,
        "schema_version": schema_version,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
