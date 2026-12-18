"""Runtime secret discovery and local credential storage.

Priority for AudioShake credentials: explicit argument > ``AUDIOSHAKE_API_KEY`` >
stored API key (``credentials.json``, mode 600) > SDK cached login session.
Secrets are never written to SQLite.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def credentials_path() -> Path:
    """User config file for Kit-managed provider credentials."""
    override = os.environ.get("TOIKHOI_KIT_CREDENTIALS")
    if override:
        return Path(override).expanduser()
    raw = os.environ.get("XDG_CONFIG_HOME")
    base = Path(raw).expanduser() if raw else Path.home() / ".config"
    return base / "toikhoi-kit" / "credentials.json"


def _read_store(path: Path | None = None) -> dict[str, Any]:
    target = path or credentials_path()
    if not target.is_file():
        return {}
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_store(data: dict[str, Any], path: Path | None = None) -> Path:
    target = path or credentials_path()
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        target.parent.chmod(0o700)
    except OSError:  # pragma: no cover - non-POSIX filesystems
        pass
    tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        os.replace(tmp, target)
        target.chmod(0o600)
    except Exception:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    return target


def audioshake_api_key() -> str | None:
    """API key from env first, then Kit's stored credentials file."""
    value = os.environ.get("AUDIOSHAKE_API_KEY")
    if value and value.strip():
        return value.strip()
    return stored_audioshake_api_key()


def stored_audioshake_api_key() -> str | None:
    """Return the stored AudioShake API key without exposing other entries."""
    data = _read_store()
    entry = data.get("audioshake")
    if isinstance(entry, dict):
        value = entry.get("api_key")
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def save_audioshake_api_key(api_key: str) -> Path:
    """Persist an AudioShake API key with owner-only permissions."""
    key = (api_key or "").strip()
    if not key:
        raise ValueError("AudioShake API key must not be empty")
    data = _read_store()
    entry = data.get("audioshake")
    if not isinstance(entry, dict):
        entry = {}
    entry["api_key"] = key
    data["audioshake"] = entry
    return _write_store(data)


def clear_audioshake_api_key() -> bool:
    """Remove the stored API key; returns True when one existed."""
    target = credentials_path()
    data = _read_store(target)
    entry = data.get("audioshake")
    if not isinstance(entry, dict) or "api_key" not in entry:
        return False
    entry.pop("api_key", None)
    if entry:
        data["audioshake"] = entry
        _write_store(data, target)
    else:
        data.pop("audioshake", None)
        if data:
            _write_store(data, target)
        else:
            try:
                target.unlink()
            except OSError:
                pass
    return True


def audioshake_credential_source() -> str | None:
    """Describe where the API key would come from, without revealing the key."""
    value = os.environ.get("AUDIOSHAKE_API_KEY")
    if value and value.strip():
        return "env:AUDIOSHAKE_API_KEY"
    if stored_audioshake_api_key():
        return f"config:{credentials_path()}"
    return None
