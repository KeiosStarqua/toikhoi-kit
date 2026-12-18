"""Runtime secret discovery; secrets are never persisted in SQLite."""

from __future__ import annotations

import os


def audioshake_api_key() -> str | None:
    """Return ``AUDIOSHAKE_API_KEY`` when set, else ``None`` (SDK may use login cache)."""
    value = os.environ.get("AUDIOSHAKE_API_KEY")
    return value.strip() or None if value else None
