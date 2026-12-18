"""Shared Pydantic models for configuration, samples, generation and IR."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class AudioInfo(BaseModel):
    path: str | None = None
    sample_rate: int
    channels: int
    duration: float
    peak_db: float
    rms_db: float
    lufs: float | None = None


class SampleMetadata(BaseModel):
    """Metadata stored in the sample registry."""

    model_config = ConfigDict(extra="allow")

    id: str
    source: str = "unknown"
    path: str | None = None
    instrument: str | None = None
    style: str | None = None
    bpm: float | None = None
    bars: float | None = None
    key: str | None = None
    sample_rate: int | None = None
    duration: float | None = None
    tags: list[str] = Field(default_factory=list)


class MusicRequest(BaseModel):
    """Provider-agnostic music generation request."""

    model_config = ConfigDict(extra="allow")

    instrument: str | None = None
    bpm: float | None = None
    key: str | None = None
    bars: int | None = None
    prompt: str
    style: str | None = None
    duration_seconds: int | None = None


class GenerationJob(BaseModel):
    """Persisted state for an asynchronous generation job."""

    model_config = ConfigDict(extra="allow")

    id: str
    provider: str
    status: Literal["queued", "running", "succeeded", "failed", "cancelled"] = "queued"
    request: MusicRequest
    outputs: list[str] = Field(default_factory=list)
    error: str | None = None


class AutomationPoint(BaseModel):
    """Gain/parameter automation at a bar position."""

    time: float = Field(description="Time in seconds")
    value: float


class ArrangementIR(BaseModel):
    """DAW-agnostic intermediate representation of an arrangement."""

    name: str | None = None
    bpm: float
    key: str | None = None
    beats_per_bar: int = 4
    sections: list[dict[str, Any]] = Field(default_factory=list)
    tracks: list[dict[str, Any]] = Field(default_factory=list)
