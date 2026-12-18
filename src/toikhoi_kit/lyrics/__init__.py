"""Lyrics transcription, SQLite cache and arrangement context."""

from __future__ import annotations

from typing import Any

__all__ = [
    "INCLUDE_KEYS",
    "PROFILES",
    "LyricLine",
    "LyricWord",
    "LyricsArtifact",
    "LyricsNotFoundError",
    "LyricsProviderError",
    "LyricsValidationError",
    "ProviderTaskState",
    "bars_to_window_ms",
    "build_cache_key",
    "build_context",
    "build_phrases",
    "compute_statistics",
    "context_for_audio",
    "export_json",
    "export_lrc",
    "export_srt",
    "export_txt",
    "find_gaps",
    "flat_words",
    "hash_audio",
    "infer_sections",
    "line_summaries",
    "lines_for_audio",
    "load_artifact",
    "lyrics_text",
    "normalize_raw",
    "parse_bars",
    "parse_duration_ms",
    "parse_time_signature",
    "show_lyrics",
    "slice_artifact",
    "transcribe_audio",
    "validate_artifact",
    "window_from_options",
    "words_for_audio",
]

_LAZY = {
    "INCLUDE_KEYS": ("analysis", "INCLUDE_KEYS"),
    "PROFILES": ("analysis", "PROFILES"),
    "bars_to_window_ms": ("analysis", "bars_to_window_ms"),
    "build_context": ("analysis", "build_context"),
    "build_phrases": ("analysis", "build_phrases"),
    "compute_statistics": ("analysis", "compute_statistics"),
    "find_gaps": ("analysis", "find_gaps"),
    "flat_words": ("analysis", "flat_words"),
    "infer_sections": ("analysis", "infer_sections"),
    "line_summaries": ("analysis", "line_summaries"),
    "lyrics_text": ("analysis", "lyrics_text"),
    "parse_bars": ("analysis", "parse_bars"),
    "parse_duration_ms": ("analysis", "parse_duration_ms"),
    "parse_time_signature": ("analysis", "parse_time_signature"),
    "slice_artifact": ("analysis", "slice_artifact"),
    "window_from_options": ("analysis", "window_from_options"),
    "LyricLine": ("models", "LyricLine"),
    "LyricWord": ("models", "LyricWord"),
    "LyricsArtifact": ("models", "LyricsArtifact"),
    "build_cache_key": ("cache", "build_cache_key"),
    "hash_audio": ("cache", "hash_audio"),
    "LyricsNotFoundError": ("errors", "LyricsNotFoundError"),
    "LyricsProviderError": ("errors", "LyricsProviderError"),
    "LyricsValidationError": ("errors", "LyricsValidationError"),
    "normalize_raw": ("normalize", "normalize_raw"),
    "ProviderTaskState": ("providers", "ProviderTaskState"),
    "validate_artifact": ("validate", "validate_artifact"),
    "export_json": ("exporters", "export_json"),
    "export_lrc": ("exporters", "export_lrc"),
    "export_srt": ("exporters", "export_srt"),
    "export_txt": ("exporters", "export_txt"),
    "context_for_audio": ("service", "context_for_audio"),
    "lines_for_audio": ("service", "lines_for_audio"),
    "load_artifact": ("service", "load_artifact"),
    "show_lyrics": ("service", "show_lyrics"),
    "transcribe_audio": ("service", "transcribe_audio"),
    "words_for_audio": ("service", "words_for_audio"),
}


def __getattr__(name: str) -> Any:
    target = _LAZY.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from importlib import import_module

    module = import_module(f".{target[0]}", __name__)
    value = getattr(module, target[1])
    globals()[name] = value
    return value
