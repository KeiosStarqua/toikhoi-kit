"""Default config, share and cache locations for the pack system."""

from __future__ import annotations

import os
from pathlib import Path

__all__ = ["cache_dir", "config_dir", "share_dir"]


def _xdg_or(env_override: str, xdg_var: str, fallback: str) -> Path:
    override = os.environ.get(env_override)
    if override:
        return Path(override).expanduser()
    xdg = os.environ.get(xdg_var)
    base = Path(xdg).expanduser() if xdg else Path.home() / fallback
    return base / "toikhoi-kit"


def config_dir() -> Path:
    """Return ``~/.config/toikhoi-kit`` respecting XDG and env overrides."""
    return _xdg_or("TOIKHOI_KIT_CONFIG_DIR", "XDG_CONFIG_HOME", ".config")


def cache_dir() -> Path:
    """Return ``~/.cache/toikhoi-kit`` respecting XDG and env overrides."""
    return _xdg_or("TOIKHOI_KIT_CACHE_DIR", "XDG_CACHE_HOME", ".cache")


def share_dir() -> Path:
    """Return ``~/.local/share/toikhoi-kit`` respecting XDG and env overrides."""
    return _xdg_or("TOIKHOI_KIT_SHARE_DIR", "XDG_DATA_HOME", ".local/share")
