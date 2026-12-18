"""Deterministic offline provider for tests and pipeline wiring."""

from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Any

import numpy as np

from toikhoi_kit.core import SAMPLE_RATE, AudioBuffer, GenerationJob, MusicRequest

from .base import JobStore, ProviderError

_NOTE_SEMITONES = {
    "C": 0,
    "C#": 1,
    "Db": 1,
    "D": 2,
    "D#": 3,
    "Eb": 3,
    "E": 4,
    "F": 5,
    "F#": 6,
    "Gb": 6,
    "G": 7,
    "G#": 8,
    "Ab": 8,
    "A": 9,
    "A#": 10,
    "Bb": 10,
    "B": 11,
}


def _root_frequency(key: str | None) -> float:
    """Pick a deterministic octave-4 root frequency for a key name."""
    if not key:
        return 440.0
    token = key.strip().split()[0].split("/")[0]
    if not token:
        return 440.0
    note = token[0].upper() + token[1:2]
    if len(token) > 1 and token[1] in "#b":
        note = token[:2]
        note = note[0].upper() + note[1]
    semitone = _NOTE_SEMITONES.get(note, 9)
    return 440.0 * (2.0 ** ((semitone - 9 + (4 - 4) * 12) / 12.0))


class LocalProvider:
    """Offline provider that synthesizes a simple chord from the request."""

    name = "local"

    def __init__(self, name: str = "local", job_store: JobStore | None = None) -> None:
        self.name = name
        self.job_store = job_store if job_store is not None else JobStore()

    def capabilities(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "song_generation": False,
            "offline": True,
            "formats": ["wav"],
        }

    def _duration(self, request: MusicRequest) -> float:
        if request.bars and request.bpm:
            return request.bars * 4 * 60.0 / request.bpm
        if request.duration_seconds:
            return float(request.duration_seconds)
        return 2.0

    def _render(self, request: MusicRequest) -> AudioBuffer:
        duration = max(0.05, min(self._duration(request), 120.0))
        frames = max(1, round(duration * SAMPLE_RATE))
        t = np.arange(frames, dtype=np.float64) / SAMPLE_RATE
        root = _root_frequency(request.key)
        signal = np.zeros(frames, dtype=np.float64)
        for ratio in (1.0, 5 / 4, 3 / 2):
            signal += np.sin(2 * math.pi * root * ratio * t)
        signal *= 0.2 / 3.0
        env = np.minimum(1.0, np.minimum(t / 0.01, (duration - t) / 0.01))
        env = np.clip(env, 0.0, 1.0)
        data = np.tile((signal * env).astype(np.float32), (2, 1))
        return AudioBuffer(data, SAMPLE_RATE)

    def _job_id(self, request: MusicRequest) -> str:
        payload = request.model_dump_json(exclude_none=True)
        return "local-" + hashlib.sha1(payload.encode("utf-8")).hexdigest()[:12]

    def generate(self, request: MusicRequest) -> GenerationJob:
        job = GenerationJob(
            id=self._job_id(request),
            provider=self.name,
            status="succeeded",
            request=request,
            outputs=[],
        )
        self.job_store.put(job)
        return job

    def get_status(self, job_id: str) -> GenerationJob:
        job = self.job_store.get(job_id)
        if job is None:
            raise ProviderError(f"Unknown local job: {job_id}", job_id=job_id)
        return job

    def wait(self, job_id: str, **_: Any) -> GenerationJob:
        return self.get_status(job_id)

    def _resolve(self, job: GenerationJob | str) -> GenerationJob:
        if isinstance(job, str):
            return self.get_status(job)
        return job

    def wait_and_download(
        self, job: GenerationJob | str, out_dir: str | Path, fmt: str = "wav"
    ) -> list[Path]:
        if fmt != "wav":
            raise ProviderError(f"LocalProvider only writes wav, not {fmt!r}")
        resolved = self._resolve(job)
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{resolved.id}.{fmt}"
        self._render(resolved.request).save(path)
        resolved.outputs = [str(path)]
        resolved.status = "succeeded"
        self.job_store.put(resolved)
        return [path]

    def download(
        self, job: GenerationJob | str, out_path: str | Path, fmt: str = "wav"
    ) -> Path:
        if fmt != "wav":
            raise ProviderError(f"LocalProvider only writes wav, not {fmt!r}")
        resolved = self._resolve(job)
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        self._render(resolved.request).save(out)
        if str(out) not in resolved.outputs:
            resolved.outputs.append(str(out))
        self.job_store.put(resolved)
        return out


__all__ = ["LocalProvider"]
