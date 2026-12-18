"""`tk` command line interface for toikhoi-kit.

``main`` is the console-script entry point; it fast-paths ``--version`` before
importing Typer or any command module. ``app`` stays available for tests and
programmatic use.
"""

from __future__ import annotations

import os
import sys
from typing import Any

_NUMERIC_THREAD_ENV_VARS = (
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
)


def _limit_numeric_threads() -> None:
    """Default numeric libraries to one thread unless the environment overrides it."""
    for name in _NUMERIC_THREAD_ENV_VARS:
        os.environ.setdefault(name, "1")


def main(argv: list[str] | None = None) -> None:
    """Console entry point for the `tk` CLI."""
    _limit_numeric_threads()
    args = sys.argv[1:] if argv is None else argv
    if args == ["--version"]:
        from .. import __version__

        print(f"toikhoi-kit {__version__}")
        return
    from .app import app

    app()


def __getattr__(name: str) -> Any:
    if name == "app":
        from .app import app

        globals()["app"] = app
        return app
    if name == "_stdout_is_tty":
        from .output import _stdout_is_tty

        globals()["_stdout_is_tty"] = _stdout_is_tty
        return _stdout_is_tty
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = ["_stdout_is_tty", "app", "main"]


if __name__ == "__main__":  # pragma: no cover
    main()
