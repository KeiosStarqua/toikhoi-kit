"""Shared output/error helpers for the TK Pack CLI command modules."""

from __future__ import annotations

import json
import re
import sqlite3
import sys
from typing import Any, NoReturn

import typer


def _stdout_is_tty() -> bool:
    from .output import _stdout_is_tty as output_is_tty

    return output_is_tty()


def _json_mode(as_json: bool = False) -> bool:
    return as_json or not _stdout_is_tty()


def _emit(data: Any, human: str | list[str], as_json: bool = False) -> None:
    if _json_mode(as_json):
        typer.echo(json.dumps(data, indent=2, ensure_ascii=False, default=str))
        return
    for line in [human] if isinstance(human, str) else human:
        typer.echo(line)


class CliError(Exception):
    """Structured CLI error mapped to an envelope and exit code."""

    def __init__(
        self,
        code: str,
        message: str,
        exit_code: int | None = None,
        *,
        pack_id: str | None = None,
        suggestion: str | None = None,
        details: Any = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.exit_code = exit_code if exit_code is not None else _ERROR_EXIT_CODES.get(code, 1)
        self.pack_id = pack_id
        self.suggestion = suggestion
        self.details = details


_ERROR_EXIT_CODES = {
    "error": 1,
    "internal_error": 1,
    "qc_failed": 1,
    "playback_unavailable": 1,
    "usage_error": 2,
    "validation_error": 3,
    "conflict": 3,
    "not_found": 4,
    "auth_error": 5,
    "source_unavailable": 5,
    "compile_failed": 6,
    "integrity_error": 7,
    "incompatible_schema": 8,
    "stale_catalog": 9,
}


def _fail_structured(
    code: str,
    message: str,
    *,
    as_json: bool = False,
    exit_code: int | None = None,
    pack_id: str | None = None,
    suggestion: str | None = None,
    details: Any = None,
) -> NoReturn:
    envelope: dict[str, Any] = {
        "schema_version": 1,
        "ok": False,
        "error": {"code": code, "message": message},
    }
    if pack_id is not None:
        envelope["error"]["pack_id"] = pack_id
    if suggestion is not None:
        envelope["error"]["suggestion"] = suggestion
    if details is not None:
        envelope["error"]["details"] = details
    if _json_mode(as_json or "--json" in sys.argv):
        typer.echo(json.dumps(envelope, ensure_ascii=False, default=str), err=True)
    else:
        typer.echo(f"error: {message}", err=True)
        if suggestion:
            typer.echo(f"hint: {suggestion}", err=True)
    raise typer.Exit(exit_code if exit_code is not None else _ERROR_EXIT_CODES.get(code, 1))


def _raise_for_exception(
    exc: BaseException,
    *,
    as_json: bool = False,
    pack_id: str | None = None,
    context: str | None = None,
) -> NoReturn:
    """Map an exception to the structured CLI error contract."""
    from ..packs.diagnostics import (
        PackConflictError,
        PackNotFoundError,
        PackValidationError,
        StaleCatalogError,
    )
    from ..packs.sources import redact_url

    if isinstance(exc, CliError):
        _fail_structured(
            exc.code,
            exc.message,
            as_json=as_json,
            exit_code=exc.exit_code,
            pack_id=exc.pack_id or pack_id,
            suggestion=exc.suggestion,
            details=exc.details,
        )
    if isinstance(exc, PackValidationError):
        diagnostics = [d.as_dict() for d in exc.diagnostics]
        codes = {d.code for d in exc.diagnostics}
        if "PACK_UNSUPPORTED_SCHEMA" in codes:
            code, exit_code = "incompatible_schema", 8
        elif "PACK_HASH_MISMATCH" in codes:
            code, exit_code = "integrity_error", 7
        else:
            code, exit_code = "validation_error", 3
        _fail_structured(
            code,
            str(exc),
            as_json=as_json,
            exit_code=exit_code,
            pack_id=pack_id,
            suggestion="Run tk pack validate <path> for all diagnostics.",
            details=diagnostics or None,
        )
    if isinstance(exc, PackConflictError):
        _fail_structured("conflict", str(exc), as_json=as_json, pack_id=pack_id)
    if isinstance(exc, PackNotFoundError):
        _fail_structured("not_found", str(exc), as_json=as_json, pack_id=pack_id)
    if isinstance(exc, StaleCatalogError):
        _fail_structured(
            "stale_catalog",
            str(exc),
            as_json=as_json,
            suggestion="Run tk pack build or tk catalog rebuild.",
        )
    if isinstance(exc, FileNotFoundError):
        _fail_structured("not_found", str(exc), as_json=as_json, pack_id=pack_id)
    if isinstance(exc, PermissionError):
        _fail_structured("source_unavailable", str(exc), as_json=as_json, pack_id=pack_id)
    if isinstance(exc, sqlite3.DatabaseError):
        _fail_structured(
            "integrity_error",
            f"catalog database error: {exc}",
            as_json=as_json,
            suggestion="Run tk catalog verify and tk catalog rebuild.",
        )
    if isinstance(exc, ValueError):
        message = str(exc)
        code = "validation_error"
        exit_code = 3
        lowered = message.lower()
        if "credentialed" in lowered or "authentication" in lowered or "unauthorized" in lowered:
            code, exit_code = "auth_error", 5
        elif "cannot fetch" in lowered or "sha256" in lowered and "mismatch" in lowered:
            code, exit_code = "integrity_error", 7
        elif "does not exist" in lowered or "not found" in lowered:
            code, exit_code = "not_found", 4
        elif "clone failed" in lowered or "failed to fetch" in lowered or "download" in lowered:
            code, exit_code = "source_unavailable", 5
        # Redact any URL userinfo in surfaced messages.
        safe_message = re.sub(
            r"(?P<scheme>[a-zA-Z][a-zA-Z0-9+.-]*://)[^/@\s]+@", r"\g<scheme>***@", message
        )
        if "://" in safe_message:
            for token in safe_message.split():
                if "://" in token and token.rstrip(".,;)") == token:
                    safe_message = safe_message.replace(token, redact_url(token))
        _fail_structured(
            code,
            safe_message,
            as_json=as_json,
            pack_id=pack_id,
            details={"context": context} if context else None,
        )
    message = str(exc) or type(exc).__name__
    _fail_structured(
        "internal_error",
        message,
        as_json=as_json,
        pack_id=pack_id,
        details={"context": context, "type": type(exc).__name__} if context else None,
    )
