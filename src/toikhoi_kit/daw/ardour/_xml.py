"""Ardour XML time helpers (superclocks and beat ticks)."""

from __future__ import annotations

import re

from toikhoi_kit.core import SUPERCLOCK_PER_SECOND

# Ardour stores beat-domain region lengths in ticks of 1920 per quarter note.
ARDOUR_TICKS_PER_BEAT = 1920
_TIME_RE = re.compile(r"^([ab])(\d+)$")


def parse_ardour_time(
    value: str | None,
    *,
    bpm: float | None = None,
    superclocks_per_second: int = SUPERCLOCK_PER_SECOND,
) -> int:
    """Convert an Ardour ``a<superclocks>`` or ``b<ticks>`` token to superclocks."""
    if value is None:
        raise ValueError("missing Ardour time value")
    text = str(value).strip()
    if "@" in text:
        text = text.split("@", 1)[0]
    match = _TIME_RE.match(text)
    if not match:
        raise ValueError(f"Unsupported Ardour time value: {value!r}")
    unit, raw = match.group(1), int(match.group(2))
    if unit == "a":
        return raw
    if raw == 0:
        return 0
    if bpm is None or bpm <= 0:
        raise ValueError(f"Tempo required to convert beat time: {value!r}")
    seconds = (raw / ARDOUR_TICKS_PER_BEAT) * 60.0 / bpm
    return round(seconds * superclocks_per_second)


def parse_ardour_length(
    value: str | None,
    *,
    bpm: float | None = None,
    superclocks_per_second: int = SUPERCLOCK_PER_SECOND,
) -> tuple[int, int | None]:
    """Parse ``<length>@<position>`` into ``(length_superclocks, position_superclocks)``."""
    if value is None:
        raise ValueError("missing Ardour length value")
    main, sep, position = str(value).partition("@")
    length = parse_ardour_time(
        main, bpm=bpm, superclocks_per_second=superclocks_per_second
    )
    pos = (
        parse_ardour_time(
            position, bpm=bpm, superclocks_per_second=superclocks_per_second
        )
        if sep and position
        else None
    )
    return length, pos


def superclocks_to_seconds_at(
    superclocks: int, superclocks_per_second: int = SUPERCLOCK_PER_SECOND
) -> float:
    return superclocks / superclocks_per_second


def superclocks_to_samples_at(
    superclocks: int,
    *,
    sample_rate: int,
    superclocks_per_second: int = SUPERCLOCK_PER_SECOND,
) -> int:
    return round(superclocks / superclocks_per_second * sample_rate)
