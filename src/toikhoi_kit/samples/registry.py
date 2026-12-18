"""JSON-backed sample metadata registry with atomic saves."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..core import SampleMetadata

if TYPE_CHECKING:
    from .sample import Sample


def _flatten(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, dict):
        out: list[str] = []
        for k, v in value.items():
            out.append(str(k))
            out.extend(_flatten(v))
        return out
    if isinstance(value, (list, tuple, set)):
        out = []
        for item in value:
            out.extend(_flatten(item))
        return out
    return [str(value)]


class SampleRegistry:
    """Store and query :class:`SampleMetadata` records, optionally JSON-backed."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path: Path | None = Path(path) if path is not None else None
        self._items: dict[str, SampleMetadata] = {}
        if self.path is not None and self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid registry JSON at {self.path}: {exc}") from exc
            if isinstance(raw, dict) and "samples" in raw:
                raw = raw["samples"]
            if not isinstance(raw, list):
                raise ValueError("registry JSON must be a list of sample metadata objects")
            for entry in raw:
                metadata = SampleMetadata.model_validate(entry)
                self._items[metadata.id] = metadata

    def register(
        self, sample: Sample | SampleMetadata, *, overwrite: bool = False
    ) -> SampleMetadata:
        """Add a sample's metadata; updates ``path`` from ``Sample.path`` when set."""
        from .sample import Sample

        if isinstance(sample, Sample):
            metadata = sample.metadata.model_copy(deep=True)
            if sample.path is not None:
                metadata.path = str(sample.path)
        elif isinstance(sample, SampleMetadata):
            metadata = sample.model_copy(deep=True)
        else:
            raise TypeError("register expects a Sample or SampleMetadata")
        if metadata.path is not None:
            metadata.path = str(metadata.path)
        if metadata.id in self._items and not overwrite:
            raise ValueError(f"sample id {metadata.id!r} is already registered")
        self._items[metadata.id] = metadata
        if self.path is not None:
            self.save()
        return metadata.model_copy(deep=True)

    def all(self) -> list[SampleMetadata]:
        return [m.model_copy(deep=True) for m in self._items.values()]

    def get(self, id: str) -> SampleMetadata | None:
        metadata = self._items.get(id)
        return metadata.model_copy(deep=True) if metadata is not None else None

    def search(
        self,
        instrument: str | None = None,
        style: str | None = None,
        tags: list[str] | tuple[str, ...] | str | None = None,
        bpm: float | None = None,
        key: str | None = None,
        text: str | None = None,
        bpm_tolerance: float = 0.5,
    ) -> list[SampleMetadata]:
        """Filter by ANDed criteria; instrument/style/text are case-insensitive.

        ``tags`` matches when all requested tags are present (tag subset).
        ``bpm`` matches within +/- ``bpm_tolerance``.
        """
        if bpm_tolerance < 0:
            raise ValueError("bpm_tolerance must be non-negative")
        wanted_tags = [str(t).lower() for t in ([tags] if isinstance(tags, str) else (tags or []))]
        needle = text.lower() if text else None
        results: list[SampleMetadata] = []
        for metadata in self._items.values():
            if instrument is not None and (
                metadata.instrument is None or instrument.lower() not in metadata.instrument.lower()
            ):
                continue
            if style is not None and (
                metadata.style is None or style.lower() not in metadata.style.lower()
            ):
                continue
            if tags is not None:
                have = {str(t).lower() for t in metadata.tags}
                if not all(tag in have for tag in wanted_tags):
                    continue
            if bpm is not None and (
                metadata.bpm is None or abs(float(metadata.bpm) - float(bpm)) > bpm_tolerance
            ):
                continue
            if key is not None and (
                metadata.key is None or key.lower() not in metadata.key.lower()
            ):
                continue
            if needle is not None:
                extras = metadata.model_extra or {}
                haystack = [
                    metadata.id,
                    metadata.source,
                    metadata.instrument or "",
                    metadata.style or "",
                    metadata.path or "",
                    " ".join(str(t) for t in metadata.tags),
                    " ".join(_flatten(extras)),
                ]
                if needle not in " ".join(haystack).lower():
                    continue
            results.append(metadata.model_copy(deep=True))
        return results

    def save(self, path: str | Path | None = None) -> Path:
        """Atomically write the registry as a JSON list, returning the path."""
        target = Path(path) if path is not None else self.path
        if target is None:
            raise ValueError("no path configured for registry save")
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = [m.model_dump(mode="json") for m in self._items.values()]
        tmp_name: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                "w",
                encoding="utf-8",
                dir=target.parent,
                prefix=f".{target.name}.",
                suffix=".tmp",
                delete=False,
            ) as handle:
                tmp_name = handle.name
                json.dump(payload, handle, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, target)
        except Exception:
            if tmp_name is not None:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
            raise
        self.path = target
        return target

    def __len__(self) -> int:
        return len(self._items)

    def __contains__(self, id: object) -> bool:
        return id in self._items


__all__ = ["SampleRegistry"]
