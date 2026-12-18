"""LRC lyric exporter (line timestamps in centiseconds)."""

from __future__ import annotations

from ..models import LyricsArtifact


def _stamp(ms: int) -> str:
    cs_total = max(0, round(ms / 10))
    minutes, remainder = divmod(cs_total, 6000)
    seconds, centis = divmod(remainder, 100)
    return f"[{minutes:02d}:{seconds:02d}.{centis:02d}]"


def export_lrc(artifact: LyricsArtifact) -> str:
    """Export lines with timestamps; skips lines without provider timestamps."""
    rows: list[str] = []
    for line in artifact.lines:
        if line.start_ms is None or not line.text:
            continue
        rows.append(f"{_stamp(line.start_ms)}{line.text}")
    return "\n".join(rows) + ("\n" if rows else "")
