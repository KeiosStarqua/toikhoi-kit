"""Domain errors for the lyrics engine."""

from __future__ import annotations


class LyricsError(Exception):
    """Base error for lyrics persistence, provider and analysis failures."""


class LyricsNotFoundError(LyricsError):
    """No matching cached artifact or source file was found."""


class LyricsValidationError(LyricsError):
    """Invalid input or unsupported option value."""


class LyricsProviderError(LyricsError):
    """Remote transcription provider failure."""

    def __init__(
        self,
        message: str,
        *,
        ambiguous: bool = False,
        retryable: bool = False,
        status: int | None = None,
    ) -> None:
        super().__init__(message)
        self.ambiguous = ambiguous
        self.retryable = retryable
        self.status = status
