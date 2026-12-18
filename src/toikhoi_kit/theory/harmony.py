"""Key-aware harmony engine: progressions, melody analysis, voicings and basslines."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..midi import Note, read_midi
from .chords import (
    _FLAT_NAMES,
    _SHARP_NAMES,
    QUALITY_SUFFIX,
    Chord,
    KeyInfo,
    key_for_tonic,
    parse_chord,
    parse_key,
    parse_roman,
    respell_chord,
)

COMMON_PROGRESSIONS: tuple[tuple[str, ...], ...] = (
    ("I", "V", "vi", "IV"),
    ("vi", "IV", "I", "V"),
    ("I", "vi", "IV", "V"),
    ("ii", "V", "I", "I"),
)
DEFAULT_PROGRESSION = COMMON_PROGRESSIONS[0]

_MAJOR_DEGREE_LABELS = (
    "I",
    "bII",
    "II",
    "bIII",
    "III",
    "IV",
    "bV",
    "V",
    "bVI",
    "VI",
    "bVII",
    "VII",
)
_MINOR_DEGREE_LABELS = (
    "I",
    "bII",
    "II",
    "III",
    "#III",
    "IV",
    "#IV",
    "V",
    "VI",
    "#VI",
    "VII",
    "#VII",
)
_MINOR_QUALITIES = frozenset({"m", "m7", "m7b5", "m6", "dim", "dim7"})


@dataclass
class ChordAnalysis:
    """One chord's place in a progression analysis."""

    symbol: str
    degree_label: str
    parsed: Chord
    diatonic: bool
    notes: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)


@dataclass
class ProgressionReport:
    """Result of :meth:`HarmonyEngine.validate_progression`.

    ``ok`` is ``True`` when every chord symbol parses. Non-diatonic (but
    valid, e.g. borrowed) chords are reported as warnings in ``issues`` and
    marked ``diatonic=False`` on the item; they do not make ``ok`` false.
    """

    ok: bool
    key: str
    items: list[ChordAnalysis]
    issues: list[str]


@dataclass
class MelodyAnalysis:
    """Summary of a melody's notes, pitch classes and range."""

    notes: list[Note]
    pitch_classes: list[int]
    low_pitch: int
    high_pitch: int
    note_names: list[str]


def _coerce_notes(melody: str | Path | Sequence[Note] | object) -> list[Note]:
    """Normalize a MIDI path, Note list, MidiClip or (start, duration, pitch) tuples."""
    if isinstance(melody, (str, Path)):
        return list(read_midi(melody).notes)
    if isinstance(melody, Note):
        return [melody]
    if hasattr(melody, "notes") and not isinstance(melody, (list, tuple)):
        melody = melody.notes  # type: ignore[union-attr]
    notes: list[Note] = []
    for item in melody:  # type: ignore[union-attr]
        if isinstance(item, Note):
            notes.append(item)
        elif isinstance(item, (tuple, list)):
            if len(item) not in (3, 4):
                raise ValueError("melody tuple items must be (start, duration, pitch[, velocity])")
            start, duration, pitch = item[0], item[1], item[2]
            velocity = item[3] if len(item) == 4 else 100
            notes.append(
                Note(
                    start=float(start),
                    duration=float(duration),
                    pitch=int(pitch),
                    velocity=int(velocity),
                )
            )
        elif all(hasattr(item, attr) for attr in ("start", "duration", "pitch")):
            obj: Any = item
            notes.append(
                Note(
                    start=float(obj.start),
                    duration=float(obj.duration),
                    pitch=int(obj.pitch),
                    velocity=int(getattr(item, "velocity", 100)),
                )
            )
        else:
            raise ValueError(f"Unsupported melody item: {item!r}")
    return notes


class HarmonyEngine:
    """Harmony helper bound to a key, tempo and meter."""

    def __init__(self, key: str = "C major", bpm: float = 120.0, beats_per_bar: int = 4) -> None:
        if bpm <= 0:
            raise ValueError("bpm must be positive")
        if beats_per_bar <= 0:
            raise ValueError("beats_per_bar must be positive")
        self._key_info: KeyInfo = parse_key(key)
        self.key: str = self._key_info.name
        self.bpm: float = float(bpm)
        self.beats_per_bar: int = int(beats_per_bar)

    @property
    def tonic_pc(self) -> int:
        return self._key_info.tonic_pc

    @property
    def mode(self) -> str:
        return self._key_info.mode

    @property
    def scale_pcs(self) -> tuple[int, ...]:
        return self._key_info.scale_pcs

    @property
    def scale_names(self) -> tuple[str, ...]:
        return self._key_info.scale_names

    def _resolve_chord(self, token: str) -> Chord:
        """Resolve either a chord symbol or a roman numeral in this key."""
        try:
            return parse_chord(token)
        except ValueError:
            symbol = parse_roman(token, self._key_info)
            return parse_chord(symbol)

    def parse_chord(self, symbol: str) -> Chord:
        return parse_chord(symbol)

    def note_name(self, pitch: int) -> str:
        return self._key_info.note_name(pitch)

    def degree_label(self, chord: Chord) -> str:
        """Roman-numeral degree label of ``chord`` relative to this key."""
        offset = (chord.root_pc - self._key_info.tonic_pc) % 12
        table = _MINOR_DEGREE_LABELS if self._key_info.mode == "minor" else _MAJOR_DEGREE_LABELS
        label = table[offset]
        if chord.quality in _MINOR_QUALITIES:
            label = "".join(ch.lower() if ch in "IV" else ch for ch in label)
        if chord.quality in ("dim", "dim7"):
            label += "°"
        elif chord.quality == "m7b5":
            label += "ø7"
        return label

    # ---- progression analysis -----------------------------------------
    def validate_progression(self, chords: Sequence[str]) -> ProgressionReport:
        """Parse chords and mark diatonic status; non-diatonic chords are warnings."""
        items: list[ChordAnalysis] = []
        issues: list[str] = []
        parse_failed = False
        scale = set(self._key_info.scale_pcs)

        for raw in chords:
            token = raw.symbol if isinstance(raw, Chord) else str(raw)
            try:
                chord = raw if isinstance(raw, Chord) else self.parse_chord(token)
            except ValueError as exc:
                parse_failed = True
                issues.append(f"Could not parse chord {token!r}: {exc}")
                continue
            diatonic = set(chord.pitch_classes).issubset(scale)
            item_issues: list[str] = []
            if not diatonic:
                message = (
                    f"Chord {chord.symbol!r} ({self.degree_label(chord)}) is non-diatonic "
                    f"to {self.key}"
                )
                item_issues.append(message)
                issues.append(message)
            items.append(
                ChordAnalysis(
                    symbol=chord.symbol,
                    degree_label=self.degree_label(chord),
                    parsed=chord,
                    diatonic=diatonic,
                    notes=chord.note_names,
                    issues=item_issues,
                )
            )
        return ProgressionReport(ok=not parse_failed, key=self.key, items=items, issues=issues)

    # ---- progression generation ---------------------------------------
    def suggest_chords(
        self, bars: int = 4, progression: Sequence[str] | str | None = None
    ) -> list[str]:
        """Return ``bars`` diatonic chord symbols from a common progression pattern."""
        if bars <= 0:
            raise ValueError("bars must be positive")
        if progression is None:
            tokens = list(DEFAULT_PROGRESSION)
        elif isinstance(progression, str):
            text = progression.replace(",", " ")
            parts = text.split()
            if len(parts) == 1 and "-" in text:
                parts = [p for p in text.split("-") if p]
            tokens = parts
        else:
            tokens = list(progression)
        if not tokens:
            raise ValueError("progression must not be empty")

        symbols: list[str] = []
        for token in tokens:
            try:
                symbol = parse_roman(token, self._key_info)
            except ValueError:
                chord = parse_chord(token)
                symbol = chord.symbol
            symbols.append(symbol)
        return [symbols[i % len(symbols)] for i in range(bars)]

    def analyze_melody(self, melody: object) -> MelodyAnalysis:
        """Summarize a MIDI path, Note list or (start, duration, pitch) list."""
        notes = _coerce_notes(melody)
        pitches = [n.pitch for n in notes]
        return MelodyAnalysis(
            notes=notes,
            pitch_classes=[p % 12 for p in pitches],
            low_pitch=min(pitches) if pitches else 0,
            high_pitch=max(pitches) if pitches else 0,
            note_names=[self._key_info.note_name(p) for p in pitches],
        )

    def generate_bassline(
        self,
        progression: Sequence[str] | None = None,
        bars_per_chord: int = 1,
        octave: int = 2,
        pattern: str = "roots",
    ) -> list[Note]:
        """Generate beat-based bass notes from chord roots in ``octave`` (C2 = MIDI 36)."""
        if bars_per_chord < 1:
            raise ValueError("bars_per_chord must be >= 1")
        if octave < -1 or octave > 8:
            raise ValueError("octave must be between -1 and 8")
        if pattern not in ("roots", "root_fifth", "pulse"):
            raise ValueError("pattern must be 'roots', 'root_fifth' or 'pulse'")

        chords = list(progression) if progression is not None else self.suggest_chords(4)
        if not chords:
            raise ValueError("progression must not be empty")
        base = 12 * (int(octave) + 1)
        chord_span = bars_per_chord * self.beats_per_bar
        notes: list[Note] = []

        def _add(start: float, duration: float, pitch: int) -> None:
            if not 0 <= pitch <= 127:
                raise ValueError(f"bass pitch {pitch} out of MIDI range; choose another octave")
            notes.append(Note(start=start, duration=duration, pitch=pitch))

        for index, token in enumerate(chords):
            chord = self._resolve_chord(token if isinstance(token, str) else token.symbol)
            root = base + chord.root_pc
            fifth = root + 7
            chord_start = index * chord_span
            if pattern == "roots":
                _add(chord_start, float(chord_span), root)
            elif pattern == "root_fifth":
                half = self.beats_per_bar / 2.0
                for bar in range(bars_per_chord):
                    bar_start = chord_start + bar * self.beats_per_bar
                    _add(bar_start, half, root)
                    _add(bar_start + half, half, fifth)
            else:  # pulse
                pulse_beats = 0.5
                count = max(1, round(chord_span / pulse_beats))
                for step in range(count):
                    _add(chord_start + step * pulse_beats, pulse_beats, root)
        notes.sort(key=lambda n: (n.start, n.pitch))
        return notes

    def generate_voicings(
        self, chord: str | Chord, inversion: int = 0, octave: int = 4
    ) -> list[int]:
        """Return closed-position MIDI pitches for ``chord`` with ``inversion`` applied."""
        if octave < -1 or octave > 8:
            raise ValueError("octave must be between -1 and 8")
        parsed = chord if isinstance(chord, Chord) else self.parse_chord(chord)
        inversion = int(inversion)
        if not 0 <= inversion < len(parsed.intervals):
            raise ValueError(f"inversion must be between 0 and {len(parsed.intervals) - 1}")
        base = 12 * (int(octave) + 1) + parsed.root_pc
        pitches = sorted(base + interval for interval in parsed.intervals)
        for _ in range(inversion):
            pitches.append(pitches.pop(0) + 12)
            pitches.sort()
        if any(not 0 <= p <= 127 for p in pitches):
            raise ValueError("voicing pitch out of MIDI range; choose another octave")
        return [int(p) for p in pitches]

    def detect_dissonance(
        self,
        melody_notes: object,
        chord: str | Chord,
        max_interval_semitones: int = 1,
    ) -> list[dict[str, object]]:
        """Flag non-chord melody tones that clash by <= N semitones or are out of key."""
        if max_interval_semitones < 0:
            raise ValueError("max_interval_semitones must be >= 0")
        parsed = chord if isinstance(chord, Chord) else self.parse_chord(chord)
        chord_pcs = set(parsed.pitch_classes)
        scale = set(self._key_info.scale_pcs)
        flagged: list[dict[str, object]] = []
        for note in _coerce_notes(melody_notes):
            pc = note.pitch % 12
            if pc in chord_pcs:
                continue
            interval = min(
                min((pc - chord_pc) % 12, (chord_pc - pc) % 12) for chord_pc in chord_pcs
            )
            reason: str | None = None
            if interval <= max_interval_semitones:
                reason = f"within {max_interval_semitones} semitone(s) of a chord tone"
            elif pc not in scale:
                reason = f"non-diatonic pitch class {pc} outside {self.key}"
            if reason is not None:
                flagged.append(
                    {
                        "pitch": note.pitch,
                        "time": note.start,
                        "start": note.start,
                        "name": self._key_info.note_name(note.pitch),
                        "chord": parsed.symbol,
                        "interval_semitones": int(interval),
                        "reason": reason,
                    }
                )
        return flagged

    # ---- key / progression transposition -------------------------------
    def transpose(self, target_key: str) -> HarmonyEngine:
        """Return a new engine in ``target_key`` keeping bpm and meter."""
        info = parse_key(target_key)
        return HarmonyEngine(info.name, bpm=self.bpm, beats_per_bar=self.beats_per_bar)

    def transpose_progression(self, chords: Sequence[str], semitones: int) -> list[str]:
        """Shift each chord root by ``semitones`` and spell in the transposed key."""
        target_info = key_for_tonic(
            (self._key_info.tonic_pc + int(semitones)) % 12, self._key_info.mode
        )
        result: list[str] = []
        for token in chords:
            chord = self._resolve_chord(token if isinstance(token, str) else token.symbol)
            shifted = Chord(
                root_pc=(chord.root_pc + int(semitones)) % 12,
                root_name=chord.root_name,
                quality=chord.quality,
                intervals=chord.intervals,
                symbol=chord.symbol,
            )
            result.append(respell_chord(shifted, target_info).symbol)
        return result

    def to_key(self, chords: Sequence[str], target_key: str) -> list[str]:
        """Transpose a progression from this engine's key into ``target_key``."""
        target_info = parse_key(target_key)
        delta = (target_info.tonic_pc - self._key_info.tonic_pc) % 12
        result: list[str] = []
        for token in chords:
            chord = self._resolve_chord(token if isinstance(token, str) else token.symbol)
            shifted = Chord(
                root_pc=(chord.root_pc + delta) % 12,
                root_name=chord.root_name,
                quality=chord.quality,
                intervals=chord.intervals,
                symbol=chord.symbol,
            )
            result.append(respell_chord(shifted, target_info).symbol)
        return result


# ---- module-level conveniences ---------------------------------------
def validate_progression(
    chords: Sequence[str], key: str = "C major", bpm: float = 120.0, beats_per_bar: int = 4
) -> ProgressionReport:
    return HarmonyEngine(key, bpm=bpm, beats_per_bar=beats_per_bar).validate_progression(chords)


def suggest_chords(
    bars: int = 4, progression: Sequence[str] | str | None = None, *, key: str = "C major"
) -> list[str]:
    return HarmonyEngine(key).suggest_chords(bars=bars, progression=progression)


def analyze_melody(melody: object, *, key: str = "C major") -> MelodyAnalysis:
    return HarmonyEngine(key).analyze_melody(melody)


def generate_bassline(
    progression: Sequence[str] | None = None,
    bars_per_chord: int = 1,
    octave: int = 2,
    pattern: str = "roots",
    *,
    key: str = "C major",
    bpm: float = 120.0,
    beats_per_bar: int = 4,
) -> list[Note]:
    engine = HarmonyEngine(key, bpm=bpm, beats_per_bar=beats_per_bar)
    return engine.generate_bassline(
        progression=progression,
        bars_per_chord=bars_per_chord,
        octave=octave,
        pattern=pattern,
    )


def generate_voicings(chord: str | Chord, inversion: int = 0, octave: int = 4) -> list[int]:
    return HarmonyEngine().generate_voicings(chord, inversion=inversion, octave=octave)


def detect_dissonance(
    melody_notes: object,
    chord: str | Chord,
    max_interval_semitones: int = 1,
    *,
    key: str = "C major",
) -> list[dict[str, object]]:
    return HarmonyEngine(key).detect_dissonance(
        melody_notes, chord, max_interval_semitones=max_interval_semitones
    )


def transpose(
    engine_or_key: HarmonyEngine | str,
    target_key: str,
    *,
    bpm: float = 120.0,
    beats_per_bar: int = 4,
) -> HarmonyEngine:
    if isinstance(engine_or_key, HarmonyEngine):
        return engine_or_key.transpose(target_key)
    return HarmonyEngine(engine_or_key, bpm=bpm, beats_per_bar=beats_per_bar).transpose(target_key)


def transpose_progression(
    chords: Sequence[str], semitones: int, *, key: str | None = None
) -> list[str]:
    if key is not None:
        return HarmonyEngine(key).transpose_progression(chords, semitones)
    table = _FLAT_NAMES if semitones < 0 else _SHARP_NAMES
    result: list[str] = []
    for token in chords:
        chord = parse_chord(token)
        result.append(table[(chord.root_pc + int(semitones)) % 12] + QUALITY_SUFFIX[chord.quality])
    return result


def to_key(chords: Sequence[str], target_key: str, *, source_key: str = "C major") -> list[str]:
    return HarmonyEngine(source_key).to_key(chords, target_key)
