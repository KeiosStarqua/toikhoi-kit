"""Local lyrics intelligence: filters, lines/words summaries, phrases, gaps, sections.

Everything here is computed from the cached artifact; no API calls are made.
Only provider timestamps are used, never invented ones.
"""

from __future__ import annotations

import itertools
import re
import statistics
from collections.abc import Iterable, Mapping
from dataclasses import replace
from typing import Any

from .models import LyricLine, LyricsArtifact

PROFILES: dict[str, tuple[str, ...]] = {
    "text": ("lyrics",),
    "arrangement": ("lines", "phrases", "gaps", "sections", "statistics"),
    "alignment": ("lines", "words"),
    "full": ("lyrics", "lines", "words", "phrases", "gaps", "sections", "statistics"),
}
INCLUDE_KEYS = ("lyrics", "lines", "words", "phrases", "gaps", "sections", "statistics")

_DURATION_RE = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(ms|s|m|h)?\s*$", re.IGNORECASE)
_MULTIPLIERS = {"ms": 1.0, "s": 1000.0, "m": 60_000.0, "h": 3_600_000.0}


def parse_duration_ms(value: str | float) -> int:
    """Parse ``500ms``, ``30s``, ``2m``, ``1h`` (bare numbers mean seconds)."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value < 0:
            raise ValueError("duration must be non-negative")
        return round(float(value) * 1000)
    match = _DURATION_RE.match(str(value))
    if not match:
        raise ValueError(f"invalid duration {value!r} (use e.g. 500ms, 30s, 2m)")
    amount = float(match.group(1))
    unit = (match.group(2) or "s").lower()
    if amount < 0:
        raise ValueError("duration must be non-negative")
    return round(amount * _MULTIPLIERS[unit])


def parse_bars(value: str) -> tuple[int, int]:
    """Parse a 1-based inclusive bar range ``A:B``."""
    parts = str(value).strip().split(":")
    if len(parts) != 2:
        raise ValueError(f"invalid bar range {value!r} (use A:B, e.g. 8:16)")
    try:
        start, end = int(parts[0]), int(parts[1])
    except ValueError as exc:
        raise ValueError(f"invalid bar range {value!r} (use A:B, e.g. 8:16)") from exc
    if start < 1 or end < start:
        raise ValueError(f"invalid bar range {value!r} (1-based, end >= start)")
    return start, end


def parse_time_signature(value: str) -> tuple[int, int]:
    """Parse ``4/4`` -> ``(4, 4)``."""
    parts = str(value).strip().split("/")
    if len(parts) != 2:
        raise ValueError(f"invalid time signature {value!r} (use N/D, e.g. 4/4)")
    try:
        numerator, denominator = int(parts[0]), int(parts[1])
    except ValueError as exc:
        raise ValueError(f"invalid time signature {value!r} (use N/D, e.g. 4/4)") from exc
    if numerator < 1 or denominator not in (2, 4, 8, 16):
        raise ValueError(f"invalid time signature {value!r}")
    return numerator, denominator


def bars_to_window_ms(
    bars: str | tuple[int, int],
    bpm: float,
    *,
    time_signature: str = "4/4",
) -> tuple[int, int]:
    """Convert an inclusive 1-based bar range to a millisecond window.

    BPM is treated as quarter-note beats per minute; a bar holds
    ``numerator * 4 / denominator`` quarter notes.
    """
    if bpm <= 0:
        raise ValueError("--bpm must be positive when using --bars")
    start_bar, end_bar = parse_bars(bars) if isinstance(bars, str) else bars
    numerator, denominator = parse_time_signature(time_signature)
    bar_ms = 60_000.0 / float(bpm) * (numerator * 4.0 / denominator)
    start_ms = round((start_bar - 1) * bar_ms)
    end_ms = round(end_bar * bar_ms)
    return start_ms, end_ms


def slice_artifact(
    artifact: LyricsArtifact,
    *,
    start_ms: int | None = None,
    end_ms: int | None = None,
) -> LyricsArtifact:
    """Keep lines/words overlapping the time window; untimed items are excluded."""
    if start_ms is None and end_ms is None:
        return artifact
    lines: list[LyricLine] = []
    for line in artifact.lines:
        if not _overlaps(line.start_ms, line.end_ms, start_ms, end_ms):
            continue
        words = tuple(
            word for word in line.words if _overlaps(word.start_ms, word.end_ms, start_ms, end_ms)
        )
        lines.append(replace(line, words=words))
    return replace(artifact, lines=tuple(lines))


def _overlaps(
    item_start: int | None,
    item_end: int | None,
    window_start: int | None,
    window_end: int | None,
) -> bool:
    if item_start is None and item_end is None:
        return False
    start = item_start if item_start is not None else item_end
    end = item_end if item_end is not None else item_start
    assert start is not None and end is not None
    if window_start is not None and end <= window_start:
        return False
    return not (window_end is not None and start >= window_end)


def line_summaries(artifact: LyricsArtifact) -> list[dict[str, Any]]:
    """Line rows for ``lines`` command and context."""
    rows: list[dict[str, Any]] = []
    for line in artifact.lines:
        start_ms, end_ms = line.start_ms, line.end_ms
        duration_ms = (
            max(0, end_ms - start_ms) if start_ms is not None and end_ms is not None else None
        )
        word_count = len(line.words) if line.words else len(line.text.split())
        rows.append(
            {
                "id": line.id,
                "text": line.text,
                "start_ms": start_ms,
                "end_ms": end_ms,
                "duration_ms": duration_ms,
                "word_count": word_count,
            }
        )
    return rows


def flat_words(artifact: LyricsArtifact) -> list[dict[str, Any]]:
    """Flat word rows preserving provider order."""
    rows: list[dict[str, Any]] = []
    for line in artifact.lines:
        for word in line.words:
            rows.append(
                {
                    "text": word.text,
                    "start_ms": word.start_ms,
                    "end_ms": word.end_ms,
                }
            )
    return rows


def lyrics_text(artifact: LyricsArtifact) -> str:
    """Plain lyric text, one line per entry."""
    return "\n".join(line.text for line in artifact.lines if line.text)


def build_phrases(
    artifact: LyricsArtifact,
    *,
    pause_threshold_ms: int = 300,
) -> list[dict[str, Any]]:
    """Group timed words (or lines if no word timings) into vocal phrases."""
    units: list[tuple[str, int, int]] = []
    for line in artifact.lines:
        for word in line.words:
            if word.start_ms is not None and word.end_ms is not None:
                units.append((word.text, word.start_ms, word.end_ms))
    if not units:
        for line in artifact.lines:
            if line.start_ms is not None and line.end_ms is not None:
                units.append((line.text, line.start_ms, line.end_ms))
    if not units:
        return []

    groups: list[list[tuple[str, int, int]]] = []
    current: list[tuple[str, int, int]] = []
    for unit in units:
        if current and unit[1] - current[-1][2] > pause_threshold_ms:
            groups.append(current)
            current = []
        current.append(unit)
    if current:
        groups.append(current)

    phrases: list[dict[str, Any]] = []
    for index, group in enumerate(groups, start=1):
        start_ms = min(item[1] for item in group)
        end_ms = max(item[2] for item in group)
        phrases.append(
            {
                "id": index,
                "start_ms": start_ms,
                "end_ms": end_ms,
                "duration_ms": max(0, end_ms - start_ms),
                "text": " ".join(item[0] for item in group if item[0]),
                "next_gap_ms": None,
            }
        )
    for index in range(len(phrases) - 1):
        gap = phrases[index + 1]["start_ms"] - phrases[index]["end_ms"]
        phrases[index]["next_gap_ms"] = max(0, int(gap))
    return phrases


def find_gaps(
    phrases: Iterable[Mapping[str, Any]],
    *,
    duration_ms: int | None = None,
    min_duration_ms: int = 0,
    max_duration_ms: int | None = None,
) -> list[dict[str, Any]]:
    """Silence gaps between phrases (optionally bounded by duration)."""
    del duration_ms  # trailing/leading silence is not a between-phrase gap
    rows = list(phrases)
    gaps: list[dict[str, Any]] = []
    for previous, following in itertools.pairwise(rows):
        start = previous.get("end_ms")
        end = following.get("start_ms")
        if not isinstance(start, int) or not isinstance(end, int):
            continue
        duration = end - start
        if duration <= 0:
            continue
        if duration < min_duration_ms:
            continue
        if max_duration_ms is not None and duration > max_duration_ms:
            continue
        gaps.append(
            {
                "start_ms": start,
                "end_ms": end,
                "duration_ms": duration,
                "previous_phrase_id": previous.get("id"),
                "next_phrase_id": following.get("id"),
            }
        )
    return gaps


_NORMALIZE_TEXT = re.compile(r"[^\w\s]", re.UNICODE)


def _normalize_line(text: str) -> str:
    return " ".join(_NORMALIZE_TEXT.sub(" ", text.lower()).split())


def infer_sections(artifact: LyricsArtifact) -> list[dict[str, Any]]:
    """Find repeated contiguous line blocks; all sections are marked inferred."""
    norms = [_normalize_line(line.text) for line in artifact.lines]
    n = len(norms)
    if n < 4:
        return []
    candidates: list[tuple[int, int, int]] = []  # (first, second, length)
    for length in range(n // 2, 1, -1):
        for first in range(n - length + 1):
            block = norms[first : first + length]
            if any(not item for item in block):
                continue
            for second in range(first + length, n - length + 1):
                if norms[second : second + length] == block:
                    candidates.append((first, second, length))
                    break
    # Prefer longer blocks, then earlier positions; drop overlapping blocks.
    candidates.sort(key=lambda item: (-item[2], item[0], item[1]))
    used: set[int] = set()
    sections: list[dict[str, Any]] = []
    for first, second, length in candidates:
        span = set(range(first, first + length)) | set(range(second, second + length))
        if span & used:
            continue
        used |= span
        line_ids = [artifact.lines[i].id for i in range(first, first + length)]
        repeat_ids = [artifact.lines[i].id for i in range(second, second + length)]
        timed = [
            artifact.lines[i]
            for i in range(first, second + length)
            if artifact.lines[i].start_ms is not None and artifact.lines[i].end_ms is not None
        ]
        starts = [line.start_ms for line in timed if line.start_ms is not None]
        ends = [line.end_ms for line in timed if line.end_ms is not None]
        start_ms = min(starts) if starts else None
        end_ms = max(ends) if ends else None
        sections.append(
            {
                "type": "repeated_block",
                "start_ms": start_ms,
                "end_ms": end_ms,
                "line_ids": line_ids,
                "repeat_line_ids": repeat_ids,
                "inferred": True,
            }
        )
    sections.sort(key=lambda item: (item["start_ms"] is None, item["start_ms"] or 0))
    return sections


def compute_statistics(
    artifact: LyricsArtifact,
    *,
    phrases: list[dict[str, Any]] | None = None,
    gaps: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Counts and measured lyric coverage; no confidence scores are invented."""
    phrases = phrases if phrases is not None else build_phrases(artifact)
    gaps = gaps if gaps is not None else find_gaps(phrases)
    lines = list(artifact.lines)
    word_count = sum(len(line.words) if line.words else len(line.text.split()) for line in lines)
    intervals: list[tuple[int, int]] = []
    for line in lines:
        for word in line.words:
            if word.start_ms is not None and word.end_ms is not None:
                intervals.append((word.start_ms, word.end_ms))
        if not line.words and line.start_ms is not None and line.end_ms is not None:
            intervals.append((line.start_ms, line.end_ms))
    intervals.sort()
    merged: list[list[int]] = []
    for start, end in intervals:
        if end <= start:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    covered_ms = sum(end - start for start, end in merged)
    duration = artifact.duration_ms
    ratio = round(covered_ms / duration, 4) if duration and duration > 0 else 0.0
    return {
        "word_count": word_count,
        "line_count": len(lines),
        "phrase_count": len(phrases),
        "gap_count": len(gaps),
        "lyric_coverage_ratio": min(1.0, max(0.0, ratio)),
    }


def build_context(
    artifact: LyricsArtifact,
    *,
    bpm: float | None = None,
    profile: str = "full",
    include: str | Iterable[str] | None = None,
    pause_threshold_ms: int = 300,
    min_gap_ms: int = 0,
    max_gap_ms: int | None = None,
) -> dict[str, Any]:
    """Assemble the compact context payload for agents."""
    if include:
        if isinstance(include, str):
            selectors = [part.strip() for part in include.split(",") if part.strip()]
        else:
            selectors = [str(part).strip() for part in include if str(part).strip()]
        unknown = [item for item in selectors if item not in INCLUDE_KEYS]
        if unknown:
            raise ValueError(
                f"unknown context include keys: {', '.join(unknown)} "
                f"(valid: {', '.join(INCLUDE_KEYS)})"
            )
        selected = set(selectors)
    else:
        if profile not in PROFILES:
            raise ValueError(f"unknown context profile {profile!r} (valid: {', '.join(PROFILES)})")
        selected = set(PROFILES[profile])

    lines_rows = line_summaries(artifact)
    phrases = build_phrases(artifact, pause_threshold_ms=pause_threshold_ms)
    gaps = find_gaps(
        phrases,
        duration_ms=artifact.duration_ms,
        min_duration_ms=min_gap_ms,
        max_duration_ms=max_gap_ms,
    )
    data: dict[str, Any] = {
        "language": artifact.language,
        "bpm": bpm,
        "duration_ms": artifact.duration_ms,
    }
    if "lyrics" in selected:
        data["lyrics"] = lyrics_text(artifact)
    if "lines" in selected:
        data["lines"] = lines_rows
    if "words" in selected:
        data["words"] = flat_words(artifact)
    if "phrases" in selected:
        data["phrases"] = phrases
    if "gaps" in selected:
        data["gaps"] = gaps
    if "sections" in selected:
        data["sections"] = infer_sections(artifact)
    if "statistics" in selected:
        data["statistics"] = compute_statistics(artifact, phrases=phrases, gaps=gaps)
    return data


def window_from_options(
    *,
    from_value: str | None = None,
    to_value: str | None = None,
    bars: str | None = None,
    bpm: float | None = None,
    time_signature: str = "4/4",
) -> tuple[int | None, int | None]:
    """Combine --from/--to/--bars options into a millisecond window."""
    if bars is not None:
        if from_value is not None or to_value is not None:
            raise ValueError("use either --bars or --from/--to, not both")
        if bpm is None:
            raise ValueError("--bpm is required when using --bars")
        return bars_to_window_ms(bars, bpm, time_signature=time_signature)
    start = parse_duration_ms(from_value) if from_value is not None else None
    end = parse_duration_ms(to_value) if to_value is not None else None
    if start is not None and end is not None and start >= end:
        raise ValueError("--from must be earlier than --to")
    return start, end


def median(values: Iterable[float]) -> float | None:
    items = list(values)
    return float(statistics.median(items)) if items else None


__all__ = [
    "INCLUDE_KEYS",
    "PROFILES",
    "bars_to_window_ms",
    "build_context",
    "build_phrases",
    "compute_statistics",
    "find_gaps",
    "flat_words",
    "infer_sections",
    "line_summaries",
    "lyrics_text",
    "median",
    "parse_bars",
    "parse_duration_ms",
    "parse_time_signature",
    "slice_artifact",
    "window_from_options",
]
