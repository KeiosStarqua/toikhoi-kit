"""Search query and result models for the pack catalog."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

__all__ = ["SearchHit", "SearchQuery", "SearchResult"]


class SearchQuery(BaseModel):
    """Structured catalogue search request."""

    model_config = ConfigDict(extra="forbid")

    text: str | None = None
    pack_ids: list[str] = Field(default_factory=list)
    collection_ids: list[str] = Field(default_factory=list)
    kind: str | None = None
    instrument: str | None = None
    category: str | None = None
    bpm: float | None = Field(default=None, gt=0)
    bpm_tolerance: float = Field(default=0.0, ge=0)
    key: str | None = None
    chord: str | None = None
    tags: list[str] = Field(default_factory=list)
    verified: bool | None = None
    qc_passed: bool | None = None
    loopable: bool | None = None
    available: bool | None = None
    limit: int = Field(default=20, ge=1)
    offset: int = Field(default=0, ge=0)


class SearchHit(BaseModel):
    """One ranked asset search result."""

    model_config = ConfigDict(extra="forbid")

    uid: str
    id: str
    pack_id: str
    asset_id: str
    collection_id: str
    name: str
    kind: str
    instrument: str | None = None
    category: str | None = None
    tags: list[str] = Field(default_factory=list)
    bpm: float | None = None
    key: str | None = None
    chord: str | None = None
    available: bool = False
    path: str
    source_file: str
    source_pointer: str
    source_line: int | None = None
    score: float = 0.0
    match_reasons: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def source(self) -> dict[str, Any]:
        """Source navigation mapping."""
        return {
            "source_file": self.source_file,
            "source_pointer": self.source_pointer,
            "source_line": self.source_line,
        }


class SearchResult(BaseModel):
    """Search response envelope matching the v1 JSON shape."""

    model_config = ConfigDict(extra="forbid")

    schema_version: int = 1
    ok: bool = True
    catalog_generation: int = 0
    query: dict[str, Any] = Field(default_factory=dict)
    total: int = 0
    limit: int = 20
    offset: int = 0
    results: list[SearchHit] = Field(default_factory=list)
