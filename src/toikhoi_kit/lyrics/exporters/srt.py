"""SubRip (SRT) subtitle exporter."""

from __future__ import annotations

from ..models import LyricsArtifact


def _stamp(ms: int) -> str:
    total = max(0, int(ms))
    hours, total = divmod(total, 3_600_000)
    minutes, total = divmod(total, 60_000)
    seconds, millis = divmod(total, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def export_srt(artifact: LyricsArtifact) -> str:
    """Export lines as SRT cues; skips lines without start/end timestamps."""
    blocks: list[str] = []
    for line in artifact.lines:
        if line.start_ms is None or line.end_ms is None or not line.text:
            continue
        blocks.append(
            f"{len(blocks) + 1}\n{_stamp(line.start_ms)} --> {_stamp(line.end_ms)}\n{line.text}"
        )
    return "\n\n".join(blocks) + ("\n" if blocks else "")
