"""Mixing utilities: gain staging, sidechain, automation and summing."""

from .mix import (
    GAIN_STAGE_MAX_DB,
    GAIN_STAGE_MIN_DB,
    analyze_mix,
    apply_automation,
    apply_gain_stage,
    gain_stage,
    mix_tracks,
    sidechain_duck,
)

__all__ = [
    "GAIN_STAGE_MAX_DB",
    "GAIN_STAGE_MIN_DB",
    "analyze_mix",
    "apply_automation",
    "apply_gain_stage",
    "gain_stage",
    "mix_tracks",
    "sidechain_duck",
]
