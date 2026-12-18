"""Lyrics artifact JSON exporter."""

from __future__ import annotations

import json

from ..models import LyricsArtifact


def export_json(artifact: LyricsArtifact) -> str:
    """Serialize a lyrics artifact as pretty UTF-8 JSON."""
    return json.dumps(artifact.to_dict(), indent=2, ensure_ascii=False) + "\n"
