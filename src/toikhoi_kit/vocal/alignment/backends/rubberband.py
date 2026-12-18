"""Rubber Band command-line time-stretch backend."""

from __future__ import annotations

import math
import shutil
import subprocess
from pathlib import Path

from ..warp import WarpPoint, validate_warp_points
from .base import BackendUnavailableError

_UNAVAILABLE = "Rubber Band CLI is not installed (rubberband executable not found on PATH)"


class RubberBandBackend:
    """Invoke the external ``rubberband`` CLI for stretching and time maps."""

    def __init__(self, executable: str | None = None, timeout: float = 120.0) -> None:
        self.executable = executable
        self.timeout = float(timeout)

    def _resolve_executable(self) -> str:
        candidate = self.executable or "rubberband"
        resolved = shutil.which(candidate)
        if resolved is None:
            raise BackendUnavailableError(_UNAVAILABLE)
        return resolved

    def available(self) -> bool:
        return shutil.which(self.executable or "rubberband") is not None

    def stretch(self, source: Path, destination: Path, duration_ratio: float) -> Path:
        if not math.isfinite(float(duration_ratio)) or float(duration_ratio) <= 0.0:
            raise ValueError("duration_ratio must be positive and finite")
        exe = self._resolve_executable()
        subprocess.run(
            [exe, "--time", str(duration_ratio), str(source), str(destination)],
            check=True,
            capture_output=True,
            text=True,
            timeout=self.timeout,
        )
        return Path(destination)

    def warp(self, source: Path, destination: Path, points: list[WarpPoint]) -> Path:
        items = validate_warp_points(points)
        exe = self._resolve_executable()
        import tempfile

        with tempfile.TemporaryDirectory(prefix="tk-rubberband-map-") as tmp:
            map_path = Path(tmp) / "time-map.txt"
            map_path.write_text(
                "".join(f"{int(p.source_sample)} {int(p.target_sample)}\n" for p in items),
                encoding="utf-8",
            )
            subprocess.run(
                [exe, "--time-map", str(map_path), str(source), str(destination)],
                check=True,
                capture_output=True,
                text=True,
                timeout=self.timeout,
            )
        return Path(destination)


__all__ = ["RubberBandBackend"]
