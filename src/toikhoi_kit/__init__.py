"""toikhoi-kit: a programmable music production toolkit."""

from __future__ import annotations

from typing import Any

__version__ = "0.1.0"
__all__ = ["AudioBuffer", "TempoMap", "__version__"]


def __getattr__(name: str) -> Any:
    """Load core audio types lazily so `tk --version` and light commands start fast."""
    if name in {"AudioBuffer", "TempoMap"}:
        from . import core

        value = getattr(core, name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
