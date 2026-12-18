"""Music theory: chord parsing, key-aware progressions, melodies and voicings."""

from .chords import Chord, KeyInfo, parse_chord, parse_key, parse_roman, respell_chord
from .harmony import (
    COMMON_PROGRESSIONS,
    ChordAnalysis,
    HarmonyEngine,
    MelodyAnalysis,
    ProgressionReport,
    analyze_melody,
    detect_dissonance,
    generate_bassline,
    generate_voicings,
    suggest_chords,
    to_key,
    transpose,
    transpose_progression,
    validate_progression,
)

__all__ = [
    "COMMON_PROGRESSIONS",
    "Chord",
    "ChordAnalysis",
    "HarmonyEngine",
    "KeyInfo",
    "MelodyAnalysis",
    "ProgressionReport",
    "analyze_melody",
    "detect_dissonance",
    "generate_bassline",
    "generate_voicings",
    "parse_chord",
    "parse_key",
    "parse_roman",
    "respell_chord",
    "suggest_chords",
    "to_key",
    "transpose",
    "transpose_progression",
    "validate_progression",
]
