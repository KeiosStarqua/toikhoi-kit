"""AudioShake authentication helpers: API key storage and SDK login session."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..infrastructure import secrets
from .errors import LyricsProviderError, LyricsValidationError


def _sdk_auth() -> Any:
    try:
        from audioshake import auth
    except ImportError as exc:  # pragma: no cover - dependency is pinned
        raise LyricsProviderError(f"missing dependency: {exc}") from exc
    return auth


def _wrap_auth_error(exc: Exception, action: str) -> LyricsProviderError:
    if isinstance(exc, LyricsProviderError):
        return exc
    message = str(exc) or type(exc).__name__
    return LyricsProviderError(f"AudioShake {action} failed: {message}")


def set_api_key(api_key: str) -> dict[str, Any]:
    """Store an API key in Kit's owner-only credentials file."""
    try:
        path = secrets.save_audioshake_api_key(api_key)
    except ValueError as exc:
        raise LyricsValidationError(str(exc)) from exc
    except OSError as exc:
        raise LyricsProviderError(f"could not store AudioShake API key: {exc}") from exc
    return {"stored": True, "path": str(path), "credential": "api_key"}


def login(
    *,
    open_browser: bool = True,
    timeout: float = 300.0,
    on_url: Callable[[str], object] | None = None,
) -> dict[str, Any]:
    """Run the AudioShake OAuth device/browser sign-in and cache the session."""
    auth = _sdk_auth()
    try:
        tokens = auth.login(open_browser=open_browser, timeout=timeout, on_url=on_url)
    except Exception as exc:
        raise _wrap_auth_error(exc, "login") from exc
    return {
        "credential": "session",
        "signed_in_as": tokens.describe(),
        "expires_at": tokens.expires_at,
    }


def logout(*, everything: bool = False) -> dict[str, Any]:
    """Revoke/forget the cached SDK session and clear the stored API key."""
    auth = _sdk_auth()
    try:
        auth.logout(everything=everything)
    except Exception as exc:
        raise _wrap_auth_error(exc, "logout") from exc
    cleared = secrets.clear_audioshake_api_key()
    return {
        "signed_out": True,
        "cleared_api_key": cleared,
        "credentials_path": str(secrets.credentials_path()),
    }


def whoami() -> dict[str, Any]:
    """Report which credential AudioShake requests would use (never echoes secrets)."""
    api_key_source = secrets.audioshake_credential_source()
    session: dict[str, Any] | None = None
    session_error: str | None = None
    try:
        tokens = _sdk_auth().get_valid_token()
    except Exception as exc:  # noqa: BLE001 - surface session failure alongside API key state
        tokens = None
        session_error = str(exc) or type(exc).__name__
    if tokens is not None:
        session = {
            "signed_in_as": tokens.describe(),
            "expires_at": tokens.expires_at,
        }
    credential = "api_key" if api_key_source else ("session" if session else None)
    data: dict[str, Any] = {
        "credential": credential,
        "api_key_source": api_key_source,
        "signed_in_as": session["signed_in_as"] if session else None,
        "expires_at": session["expires_at"] if session else None,
        "credentials_path": str(secrets.credentials_path()),
    }
    if session_error:
        data["session_error"] = session_error
    return data


__all__ = ["login", "logout", "set_api_key", "whoami"]
