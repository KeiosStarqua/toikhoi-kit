"""MIDI note model and file I/O (beat-based timing, 960 PPQ by default)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import mido

from ..core.timebase import PPQ


@dataclass(frozen=True)
class Note:
    """A MIDI note. ``start`` and ``duration`` are in quarter-note beats."""

    start: float
    duration: float
    pitch: int
    velocity: int = 100

    def __post_init__(self) -> None:
        if not 0 <= self.pitch <= 127:
            raise ValueError("pitch must be 0..127")
        if not 0 <= self.velocity <= 127:
            raise ValueError("velocity must be 0..127")
        if self.start < 0 or self.duration <= 0:
            raise ValueError("start must be >= 0 and duration > 0")

    @property
    def end(self) -> float:
        return self.start + self.duration


@dataclass
class MidiClip:
    bpm: float
    notes: list[Note] = field(default_factory=list)
    name: str = ""
    ticks_per_beat: int = PPQ


def write_midi(
    path: str | Path,
    notes: list[Note],
    bpm: float = 120.0,
    program: int = 0,
    channel: int = 0,
    is_drum: bool = False,
    name: str = "",
    ticks_per_beat: int = PPQ,
) -> Path:
    """Write notes to a type-0 Standard MIDI File."""
    if bpm <= 0:
        raise ValueError("bpm must be positive")
    if not 0 <= channel <= 15:
        raise ValueError("channel must be 0..15")
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    ch = 9 if is_drum else channel

    midi = mido.MidiFile(type=0, ticks_per_beat=ticks_per_beat)
    track = mido.MidiTrack()
    midi.tracks.append(track)
    if name:
        track.append(mido.MetaMessage("track_name", name=name, time=0))
    track.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(bpm), time=0))
    track.append(mido.Message("program_change", channel=ch, program=program, time=0))

    # (tick, order, message); note_off sorts before note_on at the same tick.
    events: list[tuple[int, int, mido.Message]] = []
    for n in notes:
        on = round(n.start * ticks_per_beat)
        off = round(n.end * ticks_per_beat)
        events.append(
            (on, 1, mido.Message("note_on", channel=ch, note=n.pitch, velocity=n.velocity))
        )
        events.append((off, 0, mido.Message("note_off", channel=ch, note=n.pitch, velocity=0)))
    events.sort(key=lambda item: (item[0], item[1]))
    last = 0
    for tick, _, msg in events:
        track.append(msg.copy(time=max(0, tick - last)))
        last = tick
    track.append(mido.MetaMessage("end_of_track", time=0))
    midi.save(str(out))
    return out


def read_midi(path: str | Path) -> MidiClip:
    """Read a Standard MIDI File into beat-based notes (tempo from first set_tempo)."""
    midi = mido.MidiFile(str(path))
    tpb = midi.ticks_per_beat
    bpm = 120.0
    tempo_found = False
    notes: list[Note] = []
    active: dict[tuple[int, int], tuple[int, int]] = {}  # (ch, pitch) -> (tick, velocity)
    name = ""
    abs_tick = 0
    for msg in mido.merge_tracks(midi.tracks):
        abs_tick += msg.time
        if msg.type == "set_tempo" and not tempo_found:
            bpm = float(mido.tempo2bpm(msg.tempo))
            tempo_found = True
        elif msg.type == "track_name" and not name:
            name = msg.name
        elif msg.type == "note_on" and msg.velocity > 0:
            active[(msg.channel, msg.note)] = (abs_tick, msg.velocity)
        elif msg.type == "note_off" or (msg.type == "note_on" and msg.velocity == 0):
            key = (msg.channel, msg.note)
            if key in active:
                on_tick, vel = active.pop(key)
                start = on_tick / tpb
                length = max(1, abs_tick - on_tick) / tpb
                notes.append(Note(start=start, duration=length, pitch=msg.note, velocity=vel))
    notes.sort(key=lambda n: (n.start, n.pitch))
    return MidiClip(bpm=bpm, notes=notes, name=name, ticks_per_beat=tpb)


__all__ = ["MidiClip", "Note", "read_midi", "write_midi"]
