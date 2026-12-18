"""Provider raw JSON -> normalized LyricsArtifact.

AudioShake's transcription/alignment JSON schema is not assumed rigidly: common
wrappers (``results.<model>``) and the typical ``lines``/``segments`` + ``words``
shapes are accepted. Unknown fields stay in ``provider.raw.json`` so the parser
can be upgraded without paying for another API call.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from .models import LyricLine, LyricsArtifact, LyricWord

_LINE_KEYS = ("lines", "segments", "phrases", "captions", "transcript")
_WORD_KEYS = ("words", "tokens")
_START_MS_KEYS = ("start_ms",)
_END_MS_KEYS = ("end_ms",)
_START_SEC_KEYS = ("start", "start_time", "startTime", "startSec")
_END_SEC_KEYS = ("end", "end_time", "endTime", "endSec")
_TEXT_KEYS = ("text", "line", "content", "transcript")
_WORD_TEXT_KEYS = ("text", "word", "value", "token")
_LINE_INDEX_KEYS = ("line", "line_id", "lineId", "line_index", "lineIndex")


def normalize_raw(
    raw: Any,
    *,
    provider: str,
    model: str,
    language: str = "auto",
) -> LyricsArtifact:
    """Convert provider JSON into the Kit lyrics artifact."""
    payload = _unwrap(raw)
    lines = _extract_lines(payload)
    normalized = tuple(line for index, line in enumerate(lines, start=1) if line.text or line.words)
    # Re-number after dropping empty rows.
    numbered = tuple(replace(line, id=index) for index, line in enumerate(normalized, start=1))
    duration_ms = _extract_duration_ms(raw)
    if duration_ms is None:
        ends = [line.end_ms for line in numbered if line.end_ms is not None]
        if ends:
            duration_ms = max(ends)
    if not language or language == "auto":
        detected = _extract_language(raw)
        if detected:
            language = detected
    return LyricsArtifact(
        provider=provider,
        model=model,
        language=language,
        duration_ms=duration_ms,
        lines=numbered,
    )


def _extract_language(raw: Any) -> str | None:
    if not isinstance(raw, Mapping):
        return None
    value = raw.get("language")
    if isinstance(value, str) and value.strip():
        return value.strip().lower()
    results = raw.get("results")
    if isinstance(results, Mapping):
        for nested in results.values():
            found = _extract_language(nested)
            if found:
                return found
    return None


def _unwrap(raw: Any) -> Any:
    payload = raw
    if isinstance(payload, Mapping):
        results = payload.get("results")
        if isinstance(results, Mapping):
            for key in ("transcription", "alignment", "lyrics", "result", "data"):
                value = results.get(key)
                if isinstance(value, (Mapping, list)):
                    payload = value
                    break
            else:
                nested = [value for value in results.values() if isinstance(value, (Mapping, list))]
                payload = nested[0] if len(nested) == 1 else results
        elif isinstance(results, list):
            payload = results
        else:
            for key in ("transcription", "alignment", "lyrics", "result", "data"):
                value = payload.get(key)
                if isinstance(value, (Mapping, list)):
                    payload = value
                    break
    return payload


def _extract_lines(payload: Any) -> list[LyricLine]:
    if isinstance(payload, str):
        return [
            LyricLine(id=i, text=text.strip())
            for i, text in enumerate(payload.splitlines(), start=1)
            if text.strip()
        ]
    if isinstance(payload, list):
        lines: list[LyricLine] = []
        for item in payload:
            if isinstance(item, Mapping):
                lines.append(_line_from_mapping(item))
            elif isinstance(item, str) and item.strip():
                lines.append(LyricLine(id=len(lines) + 1, text=item.strip()))
        return lines
    if not isinstance(payload, Mapping):
        raise ValueError("provider response did not contain lyrics lines")  # noqa: TRY004

    for key in _LINE_KEYS:
        value = payload.get(key)
        if isinstance(value, list):
            lines = []
            for item in value:
                if isinstance(item, Mapping):
                    lines.append(_line_from_mapping(item))
                elif isinstance(item, str) and item.strip():
                    lines.append(LyricLine(id=len(lines) + 1, text=item.strip()))
            return lines

    words = _extract_words(_first(payload, _WORD_KEYS))
    if words:
        return _lines_from_words(words)

    text = _first(payload, _TEXT_KEYS)
    if isinstance(text, str) and text.strip():
        start_ms = _time_ms(payload, _START_MS_KEYS, _START_SEC_KEYS)
        end_ms = _time_ms(payload, _END_MS_KEYS, _END_SEC_KEYS)
        return [LyricLine(id=1, text=text.strip(), start_ms=start_ms, end_ms=end_ms)]
    return []


def _line_from_mapping(item: Mapping[str, Any]) -> LyricLine:
    words = _extract_words(_first(item, _WORD_KEYS))
    text_value = _first(item, _TEXT_KEYS)
    text = str(text_value).strip() if isinstance(text_value, str) else ""
    if not text and words:
        text = " ".join(word.text for word in words if word.text)
    start_ms = _time_ms(item, _START_MS_KEYS, _START_SEC_KEYS)
    end_ms = _time_ms(item, _END_MS_KEYS, _END_SEC_KEYS)
    if start_ms is None and words:
        starts = [word.start_ms for word in words if word.start_ms is not None]
        if starts:
            start_ms = min(starts)
    if end_ms is None and words:
        ends = [word.end_ms for word in words if word.end_ms is not None]
        if ends:
            end_ms = max(ends)
    return LyricLine(id=0, text=text, start_ms=start_ms, end_ms=end_ms, words=words)


def _extract_words(value: Any) -> tuple[LyricWord, ...]:
    if not isinstance(value, list):
        return ()
    words: list[LyricWord] = []
    for item in value:
        if isinstance(item, Mapping):
            text_value = _first(item, _WORD_TEXT_KEYS)
            text = str(text_value).strip() if text_value is not None else ""
            if not text:
                continue
            words.append(
                LyricWord(
                    text=text,
                    start_ms=_time_ms(item, _START_MS_KEYS, _START_SEC_KEYS),
                    end_ms=_time_ms(item, _END_MS_KEYS, _END_SEC_KEYS),
                )
            )
        elif isinstance(item, str) and item.strip():
            words.append(LyricWord(text=item.strip()))
    return tuple(words)


def _lines_from_words(words: Sequence[LyricWord]) -> list[LyricLine]:
    # No explicit line grouping: keep one line instead of inventing line breaks.
    text = " ".join(word.text for word in words if word.text)
    starts = [word.start_ms for word in words if word.start_ms is not None]
    ends = [word.end_ms for word in words if word.end_ms is not None]
    return [
        LyricLine(
            id=1,
            text=text,
            start_ms=min(starts) if starts else None,
            end_ms=max(ends) if ends else None,
            words=tuple(words),
        )
    ]


def _first(mapping: Mapping[str, Any], keys: Sequence[str]) -> Any:
    for key in keys:
        value = mapping.get(key)
        if value is not None:
            return value
    return None


def _time_ms(
    mapping: Mapping[str, Any],
    ms_keys: Sequence[str],
    sec_keys: Sequence[str],
) -> int | None:
    for key in ms_keys:
        if key in mapping and mapping[key] is not None:
            value = _as_float(mapping[key])
            if value is not None:
                return round(value)
    for key in sec_keys:
        if key in mapping and mapping[key] is not None:
            value = _as_float(mapping[key])
            if value is not None:
                return round(value * 1000)
    return None


def _as_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def _extract_duration_ms(raw: Any) -> int | None:
    if not isinstance(raw, Mapping):
        return None
    for key in ("duration_ms",):
        value = _as_float(raw.get(key))
        if value is not None:
            return round(value)
    for key in ("duration", "duration_seconds", "durationSeconds"):
        value = _as_float(raw.get(key))
        if value is not None:
            return round(value * 1000)
    results = raw.get("results")
    if isinstance(results, Mapping):
        for value in results.values():
            if isinstance(value, Mapping):
                found = _extract_duration_ms(value)
                if found is not None:
                    return found
    return None


__all__ = ["normalize_raw"]
