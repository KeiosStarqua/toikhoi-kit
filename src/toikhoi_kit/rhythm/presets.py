"""YAML drum-pattern presets shipped in ``presets/drums``."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import yaml

if TYPE_CHECKING:
    from .pattern import DrumPattern


def _preset_dir() -> Path:
    # Installed wheel ships presets under toikhoi_kit/presets; checkouts keep them at repo root.
    package_presets = Path(__file__).resolve().parents[1] / "presets" / "drums"
    if package_presets.is_dir():
        return package_presets
    root = Path(__file__).resolve().parents[3] / "presets" / "drums"
    if root.is_dir():
        return root
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "presets" / "drums"
        if candidate.is_dir():
            return candidate
    return root


def list_presets() -> list[str]:
    """Names of available drum presets (without ``.yaml``)."""
    folder = _preset_dir()
    if not folder.is_dir():
        return []
    return sorted(p.stem for p in folder.glob("*.yaml"))


def load_preset(name: str, bpm: float | None = None, bars: int | None = None) -> DrumPattern:
    """Load a named YAML drum preset, optionally overriding ``bpm`` or ``bars``."""
    from .pattern import DrumPattern

    folder = _preset_dir()
    path = folder / f"{name}.yaml"
    if not path.is_file():
        available = ", ".join(list_presets()) or "none"
        raise ValueError(f"unknown drum preset {name!r}; available: {available}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    pattern = DrumPattern(
        bpm=data.get("bpm", 120.0) if bpm is None else bpm,
        bars=data.get("bars", 2) if bars is None else bars,
        steps_per_bar=data.get("steps_per_bar", 16),
        beats_per_bar=data.get("beats_per_bar", 4),
        seed=data.get("seed", 0),
    )
    for instrument, steps in (data.get("instruments") or {}).items():
        pattern.set(instrument, steps)
    return pattern


__all__ = ["list_presets", "load_preset"]
