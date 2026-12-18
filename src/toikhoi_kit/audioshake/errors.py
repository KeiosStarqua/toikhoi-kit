"""Errors for the AudioShake service adapter."""

from __future__ import annotations


class AudioShakeServiceError(Exception):
    """Normalized AudioShake failure with a coarse cause kind."""

    def __init__(
        self,
        message: str,
        *,
        kind: str = "provider",
        status: int | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.kind = kind
        self.status = status


__all__ = ["AudioShakeServiceError"]
