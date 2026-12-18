"""`tk` command line interface for toikhoi-kit.

The Typer application lives in :mod:`toikhoi_kit.cli.app`; this package keeps the
``toikhoi_kit.cli:app`` entry point stable.
"""

from __future__ import annotations

from .app import app
from .output import _stdout_is_tty

__all__ = ["_stdout_is_tty", "app"]

if __name__ == "__main__":  # pragma: no cover
    app()
