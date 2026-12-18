"""Synthesis: envelopes, oscillators, drum hits and pattern rendering."""

from .drums import DRUM_NOTES, drum_hit, drum_name_for_pitch
from .oscillators import adsr, noise, saw, sine, square, synth_note
from .render import render_drum_pattern

__all__ = [
    "DRUM_NOTES",
    "adsr",
    "drum_hit",
    "drum_name_for_pitch",
    "noise",
    "render_drum_pattern",
    "saw",
    "sine",
    "square",
    "synth_note",
]
