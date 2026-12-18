"""Chord parsing, key spelling and roman-numeral helpers."""

from __future__ import annotations

import re
from dataclasses import dataclass

LETTERS = ("C", "D", "E", "F", "G", "A", "B")
NATURAL_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}

_SHARP_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
_FLAT_NAMES = ("C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B")

QUALITY_INTERVALS: dict[str, tuple[int, ...]] = {
    "maj": (0, 4, 7),
    "m": (0, 3, 7),
    "maj7": (0, 4, 7, 11),
    "m7": (0, 3, 7, 10),
    "7": (0, 4, 7, 10),
    "m7b5": (0, 3, 6, 10),
    "dim": (0, 3, 6),
    "dim7": (0, 3, 6, 9),
    "aug": (0, 4, 8),
    "sus2": (0, 2, 7),
    "sus4": (0, 5, 7),
    "6": (0, 4, 7, 9),
    "m6": (0, 3, 7, 9),
    "add9": (0, 4, 7, 14),
}

QUALITY_SUFFIX: dict[str, str] = {
    "maj": "",
    "m": "m",
    "maj7": "maj7",
    "m7": "m7",
    "7": "7",
    "m7b5": "m7b5",
    "dim": "dim",
    "dim7": "dim7",
    "aug": "aug",
    "sus2": "sus2",
    "sus4": "sus4",
    "6": "6",
    "m6": "m6",
    "add9": "add9",
}

_QUALITY_ALIASES: dict[str, str] = {
    "": "maj",
    "maj": "maj",
    "major": "maj",
    "M": "maj",
    "m": "m",
    "min": "m",
    "minor": "m",
    "maj7": "maj7",
    "M7": "maj7",
    "m7": "m7",
    "min7": "m7",
    "minor7": "m7",
    "7": "7",
    "dom7": "7",
    "m7b5": "m7b5",
    "min7b5": "m7b5",
    "dim": "dim",
    "dim7": "dim7",
    "aug": "aug",
    "+": "aug",
    "sus2": "sus2",
    "sus4": "sus4",
    "6": "6",
    "m6": "m6",
    "min6": "m6",
    "add9": "add9",
}

# Semitone offset (0..11) -> diatonic degree offset from the chord root.
_INTERVAL_DEGREE = {0: 0, 1: 1, 2: 1, 3: 2, 4: 2, 5: 3, 6: 4, 7: 4, 8: 5, 9: 5, 10: 6, 11: 6}

CHORD_RE = re.compile(r"^([A-Ga-g])([#b♯♭]?)(.*)$")
_KEY_RE = re.compile(r"^([A-Ga-g][#b♯♭]?)(?:\s+(major|maj|minor|min)|(m|min|minor|maj|major))?$")
_ROMAN_RE = re.compile(r"^([b#♭♯]?)([ivIV]+)(.*)$")


def _signed_accidental(diff: int) -> str:
    if diff > 0:
        return "#" * diff
    return "b" * (-diff)


def _signed_diff(target_pc: int, natural_pc: int) -> int:
    diff = (target_pc - natural_pc) % 12
    if diff > 6:
        diff -= 12
    return diff


def _normalize_accidental(acc: str) -> str:
    if acc in ("♯", "#"):
        return "#"
    if acc in ("♭", "b"):
        return "b"
    return ""


def _canonical_root(letter: str, acc: str) -> str:
    return letter.upper() + _normalize_accidental(acc)


@dataclass(frozen=True)
class Chord:
    """A parsed chord symbol.

    ``root_pc`` is the root pitch class (0 = C), ``intervals`` are semitone
    offsets from the root, and ``symbol`` is the canonical symbol.
    """

    root_pc: int
    root_name: str
    quality: str
    intervals: tuple[int, ...]
    symbol: str

    @property
    def pitch_classes(self) -> tuple[int, ...]:
        return tuple((self.root_pc + interval) % 12 for interval in self.intervals)

    @property
    def note_names(self) -> list[str]:
        """Spell the chord tones by stacking thirds above the parsed root."""
        return [_spell_interval(self.root_name, self.root_pc, i) for i in self.intervals]


def _spell_interval(root_name: str, root_pc: int, interval: int) -> str:
    root_letter_idx = LETTERS.index(root_name[0].upper())
    degree = _INTERVAL_DEGREE[interval % 12] + 7 * (interval // 12)
    letter = LETTERS[(root_letter_idx + degree) % 7]
    target_pc = (root_pc + interval) % 12
    diff = _signed_diff(target_pc, NATURAL_PC[letter])
    return letter + _signed_accidental(diff)


def parse_chord(symbol: str) -> Chord:
    """Parse a chord symbol such as ``"Dbmaj7"``, ``"Bbm7"`` or ``"F#m7b5"``."""
    if not isinstance(symbol, str) or not symbol.strip():
        raise ValueError(f"Invalid chord symbol: {symbol!r}")
    text = symbol.strip()
    match = CHORD_RE.match(text)
    if not match:
        raise ValueError(f"Invalid chord symbol: {symbol!r}")
    letter, accidental_raw, quality_raw = match.groups()
    root_name = _canonical_root(letter, accidental_raw)
    accidental = _normalize_accidental(accidental_raw)
    root_pc = (NATURAL_PC[letter.upper()] + {"": 0, "#": 1, "b": -1}[accidental]) % 12

    quality_text = quality_raw.strip()
    if quality_text not in _QUALITY_ALIASES:
        raise ValueError(f"Unknown chord quality {quality_text!r} in symbol {symbol!r}")
    quality = _QUALITY_ALIASES[quality_text]
    intervals = QUALITY_INTERVALS[quality]
    canonical = root_name + QUALITY_SUFFIX[quality]
    return Chord(
        root_pc=root_pc,
        root_name=root_name,
        quality=quality,
        intervals=intervals,
        symbol=canonical,
    )


@dataclass(frozen=True)
class KeyInfo:
    """Parsed key with diatonic scale spelling and accidental preference."""

    name: str
    tonic_name: str
    tonic_pc: int
    mode: str
    fifths: int
    scale_intervals: tuple[int, ...]
    scale_pcs: tuple[int, ...]
    scale_names: tuple[str, ...]
    prefer_flat: bool

    def spell_pc(self, pc: int) -> str:
        pc %= 12
        for scale_pc, name in zip(self.scale_pcs, self.scale_names):
            if scale_pc == pc:
                return name
        return (_FLAT_NAMES if self.prefer_flat else _SHARP_NAMES)[pc]

    def note_name(self, pitch: int) -> str:
        pc = int(pitch) % 12
        octave = int(pitch) // 12 - 1
        return f"{self.spell_pc(pc)}{octave}"

    @property
    def scale_pc_set(self) -> frozenset[int]:
        return frozenset(self.scale_pcs)


_MAJOR_FIFTHS = {"F": -1, "C": 0, "G": 1, "D": 2, "A": 3, "E": 4, "B": 5}
_MAJOR_INTERVALS = (0, 2, 4, 5, 7, 9, 11)
_MINOR_INTERVALS = (0, 2, 3, 5, 7, 8, 10)


def parse_key(key: str) -> KeyInfo:
    """Parse key strings like ``"C major"``, ``"Db major"``, ``"F# minor"`` or ``"Am"``."""
    if not isinstance(key, str) or not key.strip():
        raise ValueError(f"Invalid key: {key!r}")
    text = key.strip()
    match = _KEY_RE.match(text)
    if not match:
        raise ValueError(f"Invalid key: {key!r}")
    tonic_raw, spaced_mode, joined_mode = match.groups()
    mode_word = (spaced_mode or joined_mode or "major").lower()
    mode = "minor" if mode_word in ("m", "min", "minor") else "major"

    tonic_match = re.match(r"^([A-Ga-g])([#b♯♭]?)$", tonic_raw)
    assert tonic_match is not None
    letter = tonic_match.group(1).upper()
    accidental = _normalize_accidental(tonic_match.group(2))
    acc_value = {"": 0, "#": 1, "b": -1}[accidental]
    tonic_pc = (NATURAL_PC[letter] + acc_value) % 12
    tonic_name = letter + accidental

    fifths_major = _MAJOR_FIFTHS[letter] + 7 * acc_value
    fifths = fifths_major - 3 if mode == "minor" else fifths_major
    intervals = _MINOR_INTERVALS if mode == "minor" else _MAJOR_INTERVALS

    letter_idx = LETTERS.index(letter)
    scale_pcs: list[int] = []
    scale_names: list[str] = []
    for degree, interval in enumerate(intervals):
        pc = (tonic_pc + interval) % 12
        scale_letter = LETTERS[(letter_idx + degree) % 7]
        diff = _signed_diff(pc, NATURAL_PC[scale_letter])
        scale_pcs.append(pc)
        scale_names.append(scale_letter + _signed_accidental(diff))

    name = f"{tonic_name} {mode}"
    return KeyInfo(
        name=name,
        tonic_name=tonic_name,
        tonic_pc=tonic_pc,
        mode=mode,
        fifths=fifths,
        scale_intervals=intervals,
        scale_pcs=tuple(scale_pcs),
        scale_names=tuple(scale_names),
        prefer_flat=fifths < 0,
    )


def key_for_tonic(pc: int, mode: str = "major", prefer_flat: bool | None = None) -> KeyInfo:
    """Pick a conventional key spelling for a tonic pitch class."""
    pc %= 12
    candidates_major = {
        0: "C",
        1: "Db",
        2: "D",
        3: "Eb",
        4: "E",
        5: "F",
        6: "Gb",
        7: "G",
        8: "Ab",
        9: "A",
        10: "Bb",
        11: "B",
    }
    candidates_sharp_major = {
        1: "C#",
        2: "D",
        3: "D#",
        4: "E",
        5: "F",
        6: "F#",
        7: "G",
        8: "G#",
        9: "A",
        10: "A#",
        11: "B",
    }
    if prefer_flat is True:
        tonic = candidates_major[pc]
    elif prefer_flat is False:
        tonic = candidates_sharp_major.get(pc, candidates_major[pc])
    else:
        tonic = candidates_major[pc]
    return parse_key(f"{tonic} {mode}")


def parse_roman(numeral: str, key_info: KeyInfo) -> str:
    """Turn a roman-numeral chord (e.g. ``"vi"``) into a chord symbol in ``key_info``."""
    if not isinstance(numeral, str) or not numeral.strip():
        raise ValueError(f"Invalid roman numeral: {numeral!r}")
    text = numeral.strip()
    # Allow separators like "bVII" but not whitespace.
    match = _ROMAN_RE.match(text)
    if not match:
        raise ValueError(f"Invalid roman numeral: {numeral!r}")
    acc_raw, roman_raw, suffix = match.groups()
    roman_lower = roman_raw.lower()
    degrees = {"i": 0, "ii": 1, "iii": 2, "iv": 3, "v": 4, "vi": 5, "vii": 6}
    if roman_lower not in degrees:
        raise ValueError(f"Invalid roman numeral: {numeral!r}")
    degree = degrees[roman_lower]
    acc = _normalize_accidental(acc_raw)
    acc_value = {"": 0, "#": 1, "b": -1}[acc]
    root_pc = (key_info.tonic_pc + key_info.scale_intervals[degree] + acc_value) % 12
    root_name = key_info.spell_pc(root_pc)

    suffix = suffix.strip()
    if suffix in ("", ):
        quality = "maj" if roman_raw.isupper() else "m"
    elif suffix in ("°", "o", "dim"):
        quality = "dim"
    elif suffix in ("°7", "o7", "dim7"):
        quality = "dim7"
    elif suffix in ("ø", "ø7", "m7b5"):
        quality = "m7b5"
    else:
        quality_text = suffix
        if quality_text not in _QUALITY_ALIASES:
            raise ValueError(f"Unknown roman numeral quality in {numeral!r}")
        quality = _QUALITY_ALIASES[quality_text]
    return root_name + QUALITY_SUFFIX[quality]


def respell_chord(chord: Chord, key_info: KeyInfo) -> Chord:
    """Return the chord with its root spelling aligned to the target key."""
    root_name = key_info.spell_pc(chord.root_pc)
    symbol = root_name + QUALITY_SUFFIX[chord.quality]
    return Chord(
        root_pc=chord.root_pc,
        root_name=root_name,
        quality=chord.quality,
        intervals=chord.intervals,
        symbol=symbol,
    )
