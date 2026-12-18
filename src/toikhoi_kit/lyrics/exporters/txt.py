"""Plain-text lyrics exporter."""

from __future__ import annotations

from ..models import LyricsArtifact


def export_txt(artifact: LyricsArtifact) -> str:
    """Write one lyric line per line of text."""
    lines = [line.text for line in artifact.lines if line.text]
    return "\n".join(lines) + ("\n" if lines else "")
