"""Waveform boundary/click QC for audio assets and exports."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

import numpy as np

from ..core import AudioBuffer
from ._util import ensure_buffer

WAVEFORM_LIMITS = {
    "start_limit": 0.005,
    "start8_limit": 0.020,
    "end_limit": 0.005,
    "end8_limit": 0.020,
    "dc_limit": 0.001,
    "clip_level": 0.999,
}


def waveform_report(
    buffer: AudioBuffer,
    *,
    start_limit: float = 0.005,
    start8_limit: float = 0.020,
    end_limit: float = 0.005,
    end8_limit: float = 0.020,
    dc_limit: float = 0.001,
    clip_level: float = 0.999,
) -> dict:
    """Measure peak/RMS/DC/clipping and flag abrupt non-zero waveform edges."""
    buf = ensure_buffer(buffer)
    data = np.asarray(buf.data, dtype=np.float32)
    if data.ndim != 2 or data.shape[0] == 0 or data.shape[1] == 0:
        return {
            "empty": True,
            "duration_seconds": 0.0,
            "sample_rate": int(buf.sample_rate),
            "channels": int(buf.channels),
            "frames": 0,
            "flags": [],
            "boundary_ok": True,
        }
    absd = np.abs(data)
    mono = data.mean(axis=0)
    peak = float(absd.max())
    rms = float(np.sqrt(np.mean(data.astype(np.float64) ** 2)))
    step = np.abs(np.diff(mono)) if len(mono) > 1 else np.zeros(1, dtype=np.float32)
    sr = int(buf.sample_rate)
    rec = {
        "sample_rate": sr,
        "channels": int(data.shape[0]),
        "frames": int(data.shape[1]),
        "duration_seconds": round(data.shape[1] / max(sr, 1), 5),
        "peak_dbfs": round(20 * np.log10(max(peak, 1e-9)), 3),
        "rms_dbfs": round(20 * np.log10(max(rms, 1e-9)), 3),
        "crest_db": round(20 * np.log10(max(peak, 1e-9) / max(rms, 1e-9)), 3),
        "dc_offset": round(float(np.max(np.abs(data.mean(axis=1)))), 6),
        "clipping_ratio": float((absd >= clip_level).mean()),
        "start_abs": round(float(absd[:, 0].max()), 6),
        "start_8_abs": round(float(absd[:, :8].max()), 6),
        "end_abs": round(float(absd[:, -1].max()), 6),
        "end_8_abs": round(float(absd[:, -8:].max()), 6),
        "max_step": round(float(step.max()), 5),
        "max_step_time": round(float(int(np.argmax(step)) / max(sr, 1)), 5),
    }
    flags = []
    if rec["start_abs"] > start_limit or rec["start_8_abs"] > start8_limit:
        flags.append("start_boundary_click_risk")
    if rec["end_abs"] > end_limit or rec["end_8_abs"] > end8_limit:
        flags.append("end_boundary_click_risk")
    if rec["clipping_ratio"] > 0:
        flags.append("clipping")
    if rec["dc_offset"] > dc_limit:
        flags.append("dc_offset")
    rec["flags"] = flags
    rec["boundary_ok"] = not any(f.startswith(("start_", "end_")) for f in flags)
    return rec


def scan_waveforms(
    paths: Iterable[str | Path],
    *,
    start_limit: float = 0.005,
    start8_limit: float = 0.020,
    end_limit: float = 0.005,
    end8_limit: float = 0.020,
    dc_limit: float = 0.001,
    clip_level: float = 0.999,
) -> dict:
    """Audit WAV/FLAC/AIFF files (expanding directories) and return a JSON-friendly report."""
    found: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            found.extend(
                sorted(
                    q
                    for q in p.rglob("*")
                    if q.is_file() and q.suffix.lower() in {".wav", ".flac", ".aif", ".aiff"}
                )
            )
        elif p.is_file():
            found.append(p)
    files = []
    for p in found:
        try:
            rec = waveform_report(
                AudioBuffer.load(p),
                start_limit=start_limit,
                start8_limit=start8_limit,
                end_limit=end_limit,
                end8_limit=end8_limit,
                dc_limit=dc_limit,
                clip_level=clip_level,
            )
        except (
            OSError,
            RuntimeError,
            ValueError,
        ) as exc:  # unreadable file is a QC finding, not a crash
            rec = {"path": str(p), "flags": ["unreadable"], "boundary_ok": False, "error": str(exc)}
        rec["path"] = str(p)
        files.append(rec)
    flagged = [f for f in files if f.get("flags")]
    return {
        "limits": {
            "start_limit": start_limit,
            "start8_limit": start8_limit,
            "end_limit": end_limit,
            "end8_limit": end8_limit,
            "dc_limit": dc_limit,
            "clip_level": clip_level,
        },
        "summary": {
            "files": len(files),
            "flagged": len(flagged),
            "start_boundary_issues": sum(
                1 for f in files if "start_boundary_click_risk" in f.get("flags", [])
            ),
            "end_boundary_issues": sum(
                1 for f in files if "end_boundary_click_risk" in f.get("flags", [])
            ),
            "clipping": sum(1 for f in files if "clipping" in f.get("flags", [])),
            "dc_offset": sum(1 for f in files if "dc_offset" in f.get("flags", [])),
        },
        "files": files,
        "ok": not flagged,
    }
