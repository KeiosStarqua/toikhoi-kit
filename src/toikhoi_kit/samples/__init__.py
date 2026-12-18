"""Samples: ingest, analysis, chopping and metadata registry."""

from __future__ import annotations

from typing import Any

__all__ = ["Sample", "SampleRegistry"]


def __getattr__(name: str) -> Any:
    if name == "SampleRegistry":
        from .registry import SampleRegistry

        globals()[name] = SampleRegistry
        return SampleRegistry
    if name == "Sample":
        from .sample import Sample

        globals()[name] = Sample
        return Sample
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
