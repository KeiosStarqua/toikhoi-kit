"""Structured pack diagnostics and error types."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

__all__ = [
    "PackConflictError",
    "PackDiagnostic",
    "PackNotFoundError",
    "PackValidationError",
    "StaleCatalogError",
]

Severity = Literal["error", "warning"]


class PackDiagnostic(BaseModel):
    """One structured validation or build diagnostic."""

    model_config = ConfigDict(extra="forbid")

    code: str
    severity: Severity = "error"
    source_file: str | None = None
    source_pointer: str | None = None
    asset_id: str | None = None
    message: str

    def as_dict(self) -> dict[str, Any]:
        """Return a plain JSON-serializable diagnostic mapping."""
        return self.model_dump()


class PackValidationError(ValueError):
    """Validation failure carrying structured diagnostics."""

    def __init__(self, diagnostics: list[PackDiagnostic], message: str | None = None) -> None:
        self.diagnostics = list(diagnostics)
        if message is None:
            errors = [d for d in self.diagnostics if d.severity == "error"] or self.diagnostics
            detail = errors[0].message if errors else "invalid pack"
            message = f"pack validation failed: {detail}"
            if len(errors) > 1:
                message += f" (+{len(errors) - 1} more)"
        super().__init__(message)

    @property
    def errors(self) -> list[PackDiagnostic]:
        """Error-severity diagnostics."""
        return [d for d in self.diagnostics if d.severity == "error"]

    @property
    def warnings(self) -> list[PackDiagnostic]:
        """Warning-severity diagnostics."""
        return [d for d in self.diagnostics if d.severity == "warning"]


class PackConflictError(ValueError):
    """Pack ID already registered from a different source."""

    code = "conflict"


class PackNotFoundError(ValueError):
    """Unknown pack, asset, collection or source path."""

    code = "not_found"


class StaleCatalogError(ValueError):
    """Catalog is stale or missing while freshness mode forbids rebuilding."""

    code = "stale_catalog"
