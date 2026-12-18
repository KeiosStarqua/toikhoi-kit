"""Transactional alignment edits for Ardour sessions.

Storage lives under ``<session_dir>/.toikhoi/alignment/`` with ``plans``,
``backups``, ``transactions``, ``reports`` and ``cache`` subdirectories.
Session XML is only replaced atomically on commit; backups restore exact bytes.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .alignment_writer import (
    _add_sources,
    _audio_content_hash,
    _audio_dir_for,
    _ensure_not_locked,
    _find_region,
    _region_stem,
    _replace_region_source_in_root,
    _resolve_session,
    _shift_region_in_root,
    _unique_audio_filename,
    _validate_number,
    atomic_write_bytes,
    fingerprint_session,
    read_plan_operations,
    validate_staged_session,
)
from .session import ArdourSession

if TYPE_CHECKING:
    from toikhoi_kit.core import AudioBuffer

SessionInput = ArdourSession | str | Path

_BACKUP_ID = re.compile(r"^backup-(\d+)$")
_TX_ID = re.compile(r"^tx-(\d+)$")
_STORAGE_DIRS = ("plans", "backups", "transactions", "reports", "cache")


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _sha256_repr(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _session_parts(session: SessionInput) -> tuple[ET.Element, Path, Path, str]:
    root, file, session_dir, name = _resolve_session(session)
    if file is None or session_dir is None:
        raise ValueError("an Ardour session path or ArdourSession is required")
    return root, file, session_dir, name


def alignment_root(session_or_path: SessionInput) -> Path:
    """Return ``<session_dir>/.toikhoi/alignment``."""
    _, _, session_dir, _ = _session_parts(session_or_path)
    return session_dir / ".toikhoi" / "alignment"


def _ensure_alignment_dirs(session_or_path: SessionInput) -> Path:
    root_dir = alignment_root(session_or_path)
    for name in _STORAGE_DIRS:
        (root_dir / name).mkdir(parents=True, exist_ok=True)
    return root_dir


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    data = json.dumps(payload, indent=2, sort_keys=True).encode("utf-8") + b"\n"
    atomic_write_bytes(path, data)


def _read_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise TypeError(f"expected JSON object in {path}")
    return data


def _write_new_file(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "xb") as handle:
        handle.write(data)


def _copy_new_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    created = False
    try:
        with open(src, "rb") as source:
            fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            created = True
            with os.fdopen(fd, "wb") as target:
                shutil.copyfileobj(source, target)
                target.flush()
                os.fsync(target.fileno())
    except BaseException:
        if created:
            try:
                dst.unlink()
            except OSError:
                pass
        raise


def _allocate_dir(base: Path, prefix: str, width: int = 3) -> tuple[str, Path]:
    base.mkdir(parents=True, exist_ok=True)
    pattern = re.compile(re.escape(prefix) + r"(\d+)$")
    max_number = 0
    for child in base.iterdir():
        if not child.is_dir():
            continue
        match = pattern.match(child.name)
        if match:
            max_number = max(max_number, int(match.group(1)))
    number = max_number + 1
    while True:
        name = f"{prefix}{number:0{width}d}"
        candidate = base / name
        try:
            candidate.mkdir(parents=False, exist_ok=False)
            return name, candidate
        except FileExistsError:
            number += 1


def _id_sort_key(identifier: str, prefix: str) -> tuple[int, str]:
    match = re.match(re.escape(prefix) + r"(\d+)$", identifier)
    return (int(match.group(1)) if match else 0, identifier)


def create_session_backup(
    session: SessionInput,
    *,
    label: str | None = None,
    files: Iterable[str | Path] = (),
) -> dict[str, Any]:
    """Snapshot session XML (+ instant.xml and extra files) without editing backups."""
    _, session_file, session_dir, session_name = _session_parts(session)
    alignment_dir = _ensure_alignment_dirs(session)
    backups_dir = alignment_dir / "backups"
    session_bytes = session_file.read_bytes()
    fingerprint = _sha256_repr(session_bytes)
    backup_id, backup_dir = _allocate_dir(backups_dir, "backup-")
    created_files: list[str] = []
    backup_entries: list[str] = []
    try:
        backup_session = backup_dir / session_file.name
        _write_new_file(backup_session, session_bytes)
        created_files.append(str(backup_session))
        backup_entries.append(session_file.name)
        instant = session_dir / "instant.xml"
        has_instant = instant.is_file()
        if has_instant:
            backup_instant = backup_dir / "instant.xml"
            _write_new_file(backup_instant, instant.read_bytes())
            created_files.append(str(backup_instant))
            backup_entries.append("instant.xml")
        extras: list[dict[str, str]] = []
        for item in files:
            src = Path(item).expanduser()
            if not src.is_absolute():
                src = session_dir / src
            if not src.is_file():
                raise FileNotFoundError(f"backup file not found: {src}")
            try:
                relative = src.resolve().relative_to(session_dir.resolve())
                dest = backup_dir / relative
            except ValueError:
                dest = backup_dir / src.name
            if dest.as_posix() in {Path(p).as_posix() for p in created_files}:
                continue
            _copy_new_file(src, dest)
            created_files.append(str(dest))
            extras.append({"source": str(src), "backup": str(dest)})
        manifest = {
            "backup_id": backup_id,
            "label": label,
            "path": str(backup_dir),
            "session_file": str(session_file),
            "session_dir": str(session_dir),
            "session_name": session_name,
            "session_filename": session_file.name,
            "backup_session_file": str(backup_session),
            "fingerprint": fingerprint,
            "created_at": _now_iso(),
            "created_files": created_files,
            "backup_files": backup_entries,
            "has_instant": has_instant,
            "extra_files": extras,
        }
        _write_json_atomic(backup_dir / "manifest.json", manifest)
        return manifest
    except BaseException:
        shutil.rmtree(backup_dir, ignore_errors=True)
        raise


def list_backups(session: SessionInput) -> list[dict[str, Any]]:
    """List backup manifests for a session, oldest first."""
    try:
        backups_dir = alignment_root(session) / "backups"
    except FileNotFoundError:
        return []
    if not backups_dir.is_dir():
        return []
    backups: list[dict[str, Any]] = []
    for child in backups_dir.iterdir():
        if not child.is_dir():
            continue
        manifest_path = child / "manifest.json"
        if not manifest_path.is_file():
            continue
        manifest = _read_json(manifest_path)
        manifest.setdefault("backup_id", child.name)
        manifest.setdefault("path", str(child))
        backups.append(manifest)
    backups.sort(key=lambda item: _id_sort_key(str(item["backup_id"]), "backup-"))
    return backups


def latest_backup(session: SessionInput) -> dict[str, Any] | None:
    """Return the newest backup manifest, or None when no backups exist."""
    backups = list_backups(session)
    return backups[-1] if backups else None


def _backup_dir(session_dir: Path, backup_id: str) -> Path:
    if not backup_id or Path(backup_id).name != backup_id or backup_id in (".", ".."):
        raise ValueError(f"invalid backup id: {backup_id!r}")
    backup_dir = session_dir / ".toikhoi" / "alignment" / "backups" / backup_id
    if not backup_dir.is_dir():
        raise FileNotFoundError(f"alignment backup not found: {backup_id}")
    return backup_dir


def _load_backup_manifest(session_dir: Path, backup_id: str) -> tuple[Path, dict[str, Any]]:
    backup_dir = _backup_dir(session_dir, backup_id)
    manifest_path = backup_dir / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"backup manifest not found: {manifest_path}")
    return backup_dir, _read_json(manifest_path)


def _backup_session_bytes(session_dir: Path, backup_id: str) -> tuple[dict[str, Any], bytes]:
    backup_dir, manifest = _load_backup_manifest(session_dir, backup_id)
    filename = manifest.get("session_filename")
    if not isinstance(filename, str) or not filename:
        raise ValueError(f"backup manifest has no session_filename: {backup_id}")
    backup_session = backup_dir / filename
    if not backup_session.is_file():
        raise FileNotFoundError(f"backup session XML not found: {backup_session}")
    return manifest, backup_session.read_bytes()


def _restore_from_backup(session_dir: Path, session_file: Path, backup_id: str) -> dict[str, Any]:
    manifest, session_bytes = _backup_session_bytes(session_dir, backup_id)
    backup_dir = _backup_dir(session_dir, backup_id)
    atomic_write_bytes(session_file, session_bytes)
    restored_files = [str(session_file)]
    restored_instant = False
    backup_instant = backup_dir / "instant.xml"
    if backup_instant.is_file():
        instant_path = session_dir / "instant.xml"
        atomic_write_bytes(instant_path, backup_instant.read_bytes())
        restored_files.append(str(instant_path))
        restored_instant = True
    return {
        "manifest": manifest,
        "restored_files": restored_files,
        "restored_instant": restored_instant,
        "fingerprint_after": _sha256_repr(session_bytes),
    }


def _collect_created_audio_files(session_dir: Path) -> list[str]:
    tx_root = session_dir / ".toikhoi" / "alignment" / "transactions"
    if not tx_root.is_dir():
        return []
    found: set[str] = set()
    for child in tx_root.iterdir():
        manifest_path = child / "manifest.json"
        if not child.is_dir() or not manifest_path.is_file():
            continue
        try:
            manifest = _read_json(manifest_path)
        except (OSError, ValueError, json.JSONDecodeError):
            continue
        for raw in manifest.get("created_files", []) or []:
            if isinstance(raw, str) and Path(raw).is_file():
                found.add(raw)
    return sorted(found)


def restore_alignment_backup(
    session_or_path: SessionInput, backup_id: str | None = None
) -> dict[str, Any]:
    """Restore session XML (+ instant.xml) from a backup; keep created audio files."""
    _, session_file, session_dir, _ = _session_parts(session_or_path)
    if backup_id is None:
        latest = latest_backup(session_or_path)
        if latest is None:
            raise FileNotFoundError("no alignment backups found for session")
        backup_id = str(latest["backup_id"])
    restored = _restore_from_backup(session_dir, session_file, backup_id)
    kept = _collect_created_audio_files(session_dir)
    manifest = restored["manifest"]
    return {
        "success": True,
        "backup_id": backup_id,
        "session_file": str(session_file),
        "label": manifest.get("label"),
        "restored_files": restored["restored_files"],
        "restored_instant": restored["restored_instant"],
        "kept_audio_files": kept,
        "fingerprint_after": restored["fingerprint_after"],
    }


restore_backup = restore_alignment_backup


def validate_session_fingerprint(session: SessionInput | Path, expected_hash: str) -> bool:
    """Return True when the session's current XML hashes to ``expected_hash``."""
    if not isinstance(expected_hash, str) or not expected_hash:
        return False
    try:
        actual = fingerprint_session(session)
    except (FileNotFoundError, OSError):
        return False
    return actual == expected_hash


def check_session_fingerprint(session: SessionInput | Path, expected_hash: str) -> str:
    """Raise ValueError when the session fingerprint does not match; return actual."""
    actual = fingerprint_session(session)
    if not isinstance(expected_hash, str) or actual != expected_hash:
        raise ValueError(
            f"session fingerprint mismatch: expected {expected_hash!r}, got {actual!r}"
        )
    return actual


def _plan_fingerprint(plan: dict[str, Any]) -> str:
    session_info = plan.get("session")
    expected: Any = None
    if isinstance(session_info, dict):
        expected = session_info.get("fingerprint")
    if expected is None:
        expected = plan.get("session_fingerprint")
    if expected is None:
        expected = plan.get("fingerprint")
    if not isinstance(expected, str) or not expected:
        raise ValueError("plan is missing the session fingerprint")
    return expected


def _as_audio(raw: Any) -> AudioBuffer:
    from toikhoi_kit.core import AudioBuffer

    if not isinstance(raw, AudioBuffer):
        raise TypeError(f"audio_provider must return AudioBuffer, got {type(raw).__name__}")
    return raw


def stage_alignment_operations(
    session: SessionInput,
    plan: dict[str, Any],
    audio_provider: Callable[[dict[str, Any]], AudioBuffer] | None = None,
) -> dict[str, Any]:
    """Validate a plan against the session fingerprint and stage XML/audio edits."""
    root, session_file, session_dir, session_name = _session_parts(session)
    if not isinstance(plan, dict):
        raise TypeError("plan must be a mapping")
    operations = read_plan_operations(plan)
    expected = _plan_fingerprint(plan)
    check_session_fingerprint(session_file, expected)
    alignment_dir = _ensure_alignment_dirs(session)
    tx_id, tx_dir = _allocate_dir(alignment_dir / "transactions", "tx-")
    staged_audio_dir = tx_dir / "staged_audio"
    try:
        staged_root = ET.fromstring(ET.tostring(root, encoding="utf-8"))
        bpm_audio_dir = _audio_dir_for(staged_root, session_dir, session_name)
        planned_audio: list[dict[str, Any]] = []
        planned_names: set[str] = set()
        processed_operations: list[dict[str, Any]] = []
        for index, operation in enumerate(operations):
            kind = operation["kind"]
            if kind == "NOOP":
                processed_operations.append(dict(operation))
                continue
            if kind == "MANUAL_REVIEW":
                raise ValueError(
                    f"operation {index} requires manual review and cannot be applied automatically"
                )
            if kind not in ("SHIFT_REGION", "GLOBAL_STRETCH", "LOCAL_WARP"):
                raise ValueError(f"operation {index} has unsupported kind: {kind!r}")
            raw_region_id = operation.get("region_id")
            if raw_region_id is None:
                raise ValueError(f"operation {index} is missing region_id")
            region = _find_region(staged_root, raw_region_id)
            _ensure_not_locked(region)
            if kind == "SHIFT_REGION":
                raw_shift = operation.get("shift_seconds", operation.get("shift_sec"))
                if raw_shift is None:
                    raise ValueError(f"operation {index} is missing shift_seconds")
                _shift_region_in_root(staged_root, raw_region_id, raw_shift)
                applied = dict(operation)
                applied["new_position_seconds"] = _find_region_position(staged_root, raw_region_id)
                processed_operations.append(applied)
                continue

            source_path: Path | None = None
            audio: AudioBuffer | None = None
            audio_bytes: bytes | None = None
            audio_file = operation.get("audio_file")
            if audio_file is not None:
                import soundfile as sf

                source_path = Path(str(audio_file)).expanduser()
                if not source_path.is_file():
                    raise FileNotFoundError(
                        f"operation {index} audio_file not found: {source_path}"
                    )
                audio_bytes = source_path.read_bytes()
                file_info = sf.info(str(source_path))
                channels = int(file_info.channels)
                duration = (
                    float(file_info.frames) / float(file_info.samplerate)
                    if file_info.samplerate
                    else 0.0
                )
                digest = hashlib.sha256(audio_bytes).hexdigest()[:12]
            elif audio_provider is not None:
                audio = _as_audio(audio_provider(operation))
                if audio.channels <= 0:
                    raise ValueError(f"operation {index} audio has no channels")
                channels = audio.channels
                duration = audio.duration
                digest = _audio_content_hash(audio)
            else:
                raise ValueError(
                    f"operation {index} ({kind}) requires audio_file or audio_provider"
                )

            stem = _region_stem(staged_root, region, operation.get("name_hint"))
            final_name = _unique_audio_filename(bpm_audio_dir, stem, digest, reserved=planned_names)
            planned_names.add(final_name)
            staged_audio_dir.mkdir(parents=True, exist_ok=True)
            staged_audio_path = staged_audio_dir / f"{index:03d}.wav"
            if audio_bytes is not None:
                _write_new_file(staged_audio_path, audio_bytes)
            else:
                assert audio is not None
                audio.save(staged_audio_path)
            source_ids = _add_sources(staged_root, final_name, channels)

            raw_length = operation.get("length_seconds", operation.get("new_length_seconds"))
            if raw_length is None:
                raw_length = duration
            if "position_seconds" in operation:
                raw_position = operation.get("position_seconds")
            elif "new_position_seconds" in operation:
                raw_position = operation.get("new_position_seconds")
            else:
                raw_position = None
            if "source_start_seconds" in operation:
                raw_start = operation.get("source_start_seconds")
            elif "new_source_start_seconds" in operation:
                raw_start = operation.get("new_source_start_seconds")
            else:
                raw_start = 0.0
            start_seconds = _validate_number(
                "new_source_start_seconds", 0.0 if raw_start is None else raw_start
            )
            info = _replace_region_source_in_root(
                staged_root,
                raw_region_id,
                source_ids,
                new_length_seconds=raw_length,
                new_position_seconds=raw_position,
                new_source_start_seconds=start_seconds,
            )
            final_path = bpm_audio_dir / final_name
            planned_audio.append(
                {
                    "operation_index": index,
                    "kind": kind,
                    "region_id": str(raw_region_id),
                    "staged_path": str(staged_audio_path),
                    "final_path": str(final_path),
                    "filename": final_name,
                    "source_ids": source_ids,
                    "channels": channels,
                    "length_seconds": info["length_seconds"],
                    "position_seconds": info["position_seconds"],
                    "source_start_seconds": info["source_start_seconds"],
                }
            )
            applied = dict(operation)
            applied["source_ids"] = source_ids
            applied["filename"] = final_name
            applied["length_seconds"] = info["length_seconds"]
            applied["position_seconds"] = info["position_seconds"]
            processed_operations.append(applied)

        staged_xml = tx_dir / "staged.ardour"
        from .alignment_writer import serialize_session_xml

        atomic_write_bytes(staged_xml, serialize_session_xml(staged_root))
        issues = validate_staged_session(staged_xml, allow_missing_audio=planned_names)
        if issues:
            preview = "; ".join(str(issue.get("message", issue)) for issue in issues[:5])
            raise ValueError(f"staged session validation failed: {preview}")
        backup = create_session_backup(session, label=f"before {tx_id}")
        manifest: dict[str, Any] = {
            "transaction_id": tx_id,
            "tx_id": tx_id,
            "path": str(tx_dir),
            "transaction_dir": str(tx_dir),
            "status": "staged",
            "session_file": str(session_file),
            "session_dir": str(session_dir),
            "session_name": session_name,
            "backup_id": backup["backup_id"],
            "fingerprint_before": backup["fingerprint"],
            "fingerprint_expected": expected,
            "fingerprint_after": None,
            "staged_xml": str(staged_xml),
            "operations": processed_operations,
            "planned_audio": planned_audio,
            "planned_created_files": [item["final_path"] for item in planned_audio],
            "created_files": [],
            "created_at": _now_iso(),
            "committed_at": None,
            "error": None,
        }
        _write_json_atomic(tx_dir / "manifest.json", manifest)
        return manifest
    except BaseException:
        shutil.rmtree(tx_dir, ignore_errors=True)
        raise


def _find_region_position(root: ET.Element, region_id: Any) -> float:
    from .alignment_writer import _current_position_seconds

    region = _find_region(root, region_id)
    return _current_position_seconds(root, region)


def _load_transaction(transaction: dict[str, Any] | str | Path) -> dict[str, Any]:
    if isinstance(transaction, dict):
        loaded = dict(transaction)
        if "transaction_dir" not in loaded and "path" in loaded:
            loaded["transaction_dir"] = loaded["path"]
        if "transaction_dir" not in loaded:
            session_dir = loaded.get("session_dir")
            tx_id = loaded.get("transaction_id") or loaded.get("tx_id")
            if session_dir and tx_id:
                loaded["transaction_dir"] = str(
                    Path(session_dir) / ".toikhoi" / "alignment" / "transactions" / str(tx_id)
                )
        if "transaction_dir" not in loaded:
            raise ValueError("transaction is missing transaction_dir")
        tx_id = loaded.get("transaction_id") or loaded.get("tx_id")
        if tx_id is not None:
            loaded["transaction_id"] = str(tx_id)
            loaded.setdefault("tx_id", str(tx_id))
        return loaded
    path = Path(transaction)
    if path.is_dir():
        manifest_path = path / "manifest.json"
    else:
        manifest_path = path
    if not manifest_path.is_file():
        raise FileNotFoundError(f"transaction manifest not found: {manifest_path}")
    loaded = _read_json(manifest_path)
    loaded.setdefault("transaction_dir", str(manifest_path.parent))
    loaded.setdefault("path", str(manifest_path.parent))
    tx_id = loaded.get("transaction_id") or loaded.get("tx_id") or manifest_path.parent.name
    loaded["transaction_id"] = str(tx_id)
    loaded.setdefault("tx_id", str(tx_id))
    return loaded


def commit_alignment_transaction(
    transaction: dict[str, Any] | str | Path,
) -> dict[str, Any]:
    """Apply a staged transaction atomically; rollback on failure."""
    tx = _load_transaction(transaction)
    tx_id = tx["transaction_id"]
    tx_dir = Path(tx["transaction_dir"])
    session_file = Path(tx["session_file"])
    session_dir = Path(tx["session_dir"])
    backup_id = str(tx["backup_id"])
    staged_xml = Path(tx["staged_xml"])
    status = tx.get("status")
    if status != "staged":
        raise ValueError(f"transaction {tx_id} is not staged (status={status!r})")
    if not session_file.is_file():
        raise FileNotFoundError(f"session file not found: {session_file}")
    if not staged_xml.is_file():
        raise FileNotFoundError(f"staged session XML not found: {staged_xml}")
    current_fp = fingerprint_session(session_file)
    if current_fp != tx.get("fingerprint_before"):
        raise ValueError(
            "stale transaction: session changed since staging "
            f"(expected {tx.get('fingerprint_before')!r}, got {current_fp!r})"
        )
    _backup_session_bytes(session_dir, backup_id)

    created_paths: list[Path] = []
    try:
        for item in tx.get("planned_audio", []) or []:
            src = Path(item["staged_path"])
            dst = Path(item["final_path"])
            if not src.is_file():
                raise FileNotFoundError(f"staged audio not found: {src}")
            if dst.exists():
                raise FileExistsError(f"refusing to overwrite existing audio: {dst}")
            _copy_new_file(src, dst)
            created_paths.append(dst)
        issues = validate_staged_session(staged_xml)
        if issues:
            preview = "; ".join(str(issue.get("message", issue)) for issue in issues[:5])
            raise ValueError(f"staged session validation failed: {preview}")
        staged_bytes = staged_xml.read_bytes()
        atomic_write_bytes(session_file, staged_bytes)
        fingerprint_after = _sha256_repr(staged_bytes)
        created_files = [str(path) for path in created_paths]
        tx["status"] = "committed"
        tx["committed_at"] = _now_iso()
        tx["created_files"] = created_files
        tx["fingerprint_after"] = fingerprint_after
        tx["error"] = None
        _write_json_atomic(tx_dir / "manifest.json", tx)
        report = {
            "transaction_id": tx_id,
            "session_file": str(session_file),
            "backup_id": backup_id,
            "status": "committed",
            "applied_operations": tx.get("operations", []),
            "created_files": created_files,
            "fingerprint_before": tx.get("fingerprint_before"),
            "fingerprint_after": fingerprint_after,
            "committed_at": tx["committed_at"],
        }
        reports_dir = session_dir / ".toikhoi" / "alignment" / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)
        _write_json_atomic(reports_dir / f"{tx_id}.json", report)
        if isinstance(transaction, dict):
            transaction.update(tx)
        return {
            "success": True,
            "transaction_id": tx_id,
            "session_file": str(session_file),
            "backup_id": backup_id,
            "applied_operations": tx.get("operations", []),
            "created_files": created_files,
            "fingerprint_before": tx.get("fingerprint_before"),
            "fingerprint_after": fingerprint_after,
            "status": "committed",
        }
    except Exception as exc:  # noqa: BLE001 - commit failures must trigger rollback
        for path in reversed(created_paths):
            try:
                path.unlink()
            except OSError:
                pass
        rollback_ok = False
        error_text = str(exc)
        try:
            _, backup_bytes = _backup_session_bytes(session_dir, backup_id)
            atomic_write_bytes(session_file, backup_bytes)
            rollback_ok = True
        except Exception as rollback_exc:  # noqa: BLE001 - report rollback failure
            error_text += f"; rollback failed: {rollback_exc}"
        tx["status"] = "failed"
        tx["error"] = str(exc)
        tx["rolled_back"] = rollback_ok
        tx["failed_at"] = _now_iso()
        try:
            _write_json_atomic(tx_dir / "manifest.json", tx)
        except OSError:
            pass
        if isinstance(transaction, dict):
            transaction.update(tx)
        fingerprint_at_failure = (
            fingerprint_session(session_file) if session_file.is_file() else None
        )
        return {
            "success": False,
            "transaction_id": tx_id,
            "session_file": str(session_file),
            "backup_id": backup_id,
            "applied_operations": [],
            "created_files": [],
            "error": str(exc),
            "rolled_back": rollback_ok,
            "fingerprint_before": tx.get("fingerprint_before"),
            "fingerprint_after": fingerprint_at_failure,
            "status": "failed",
        }


def _locate_transaction(
    transaction_or_session: SessionInput | dict[str, Any] | str | Path,
    transaction_id: str | None,
) -> tuple[dict[str, Any], Path, Path, Path]:
    if isinstance(transaction_or_session, dict):
        tx = _load_transaction(transaction_or_session)
        tx_dir = Path(tx["transaction_dir"])
        if transaction_id is not None and str(transaction_id) != str(tx["transaction_id"]):
            session_dir = Path(tx["session_dir"])
            tx_id = str(transaction_id)
            tx_dir = session_dir / ".toikhoi" / "alignment" / "transactions" / tx_id
            manifest_path = tx_dir / "manifest.json"
            if not manifest_path.is_file():
                raise FileNotFoundError(f"transaction not found: {tx_id}")
            tx = _read_json(manifest_path)
            tx.setdefault("transaction_dir", str(tx_dir))
            tx.setdefault("transaction_id", tx_id)
            tx.setdefault("tx_id", tx_id)
        elif (tx_dir / "manifest.json").is_file():
            manifest = _read_json(tx_dir / "manifest.json")
            merged = dict(tx)
            merged.update(manifest)
            tx = merged
        session_file = Path(tx["session_file"])
        session_dir = Path(tx.get("session_dir") or session_file.parent)
        return tx, tx_dir, session_file, session_dir

    path = Path(transaction_or_session) if isinstance(transaction_or_session, (str, Path)) else None
    if (
        path is not None
        and path.is_dir()
        and (path / "manifest.json").is_file()
        and transaction_id is None
    ):
        tx = _load_transaction(path)
        return tx, path, Path(tx["session_file"]), Path(tx["session_dir"])

    _, session_file, session_dir, _ = _session_parts(transaction_or_session)  # type: ignore[arg-type]
    tx_root = session_dir / ".toikhoi" / "alignment" / "transactions"
    if transaction_id is None:
        candidates: list[Path] = []
        if tx_root.is_dir():
            for child in tx_root.iterdir():
                if child.is_dir() and (child / "manifest.json").is_file():
                    candidates.append(child)
        if not candidates:
            raise FileNotFoundError("no alignment transactions found for session")
        candidates.sort(key=lambda p: _id_sort_key(p.name, "tx-"))
        tx_dir = candidates[-1]
        tx_id = tx_dir.name
    else:
        tx_id = str(transaction_id)
        if Path(tx_id).name != tx_id or tx_id in (".", ".."):
            raise ValueError(f"invalid transaction id: {transaction_id!r}")
        tx_dir = tx_root / tx_id
    manifest_path = tx_dir / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"transaction not found: {tx_id}")
    tx = _read_json(manifest_path)
    tx.setdefault("transaction_id", tx_id)
    tx.setdefault("tx_id", tx_id)
    tx.setdefault("transaction_dir", str(tx_dir))
    tx.setdefault("session_file", str(session_file))
    tx.setdefault("session_dir", str(session_dir))
    return tx, tx_dir, session_file, session_dir


def rollback_alignment_transaction(
    transaction_or_session: SessionInput | dict[str, Any] | str | Path,
    transaction_id: str | None = None,
) -> dict[str, Any]:
    """Restore session XML from the transaction's backup and mark it rolled_back."""
    tx, tx_dir, session_file, session_dir = _locate_transaction(
        transaction_or_session, transaction_id
    )
    tx_id = str(tx.get("transaction_id") or tx_dir.name)
    backup_id = tx.get("backup_id")
    if not isinstance(backup_id, str) or not backup_id:
        raise ValueError(f"transaction {tx_id} has no backup_id")
    restored = _restore_from_backup(session_dir, session_file, backup_id)
    created_files = [str(item) for item in (tx.get("created_files") or [])]
    kept_audio_files = [item for item in created_files if Path(item).is_file()]
    tx["status"] = "rolled_back"
    tx["rolled_back_at"] = _now_iso()
    tx["transaction_id"] = tx_id
    tx["tx_id"] = tx_id
    tx["transaction_dir"] = str(tx_dir)
    _write_json_atomic(tx_dir / "manifest.json", tx)
    staged_xml = tx.get("staged_xml")
    if isinstance(staged_xml, str):
        staged_path = Path(staged_xml)
        try:
            if staged_path.resolve().is_relative_to(tx_dir.resolve()):
                staged_path.unlink(missing_ok=True)
        except OSError:
            pass
    staged_audio_dir = tx_dir / "staged_audio"
    if staged_audio_dir.is_dir():
        shutil.rmtree(staged_audio_dir, ignore_errors=True)
    if isinstance(transaction_or_session, dict):
        transaction_or_session.update(tx)
    return {
        "success": True,
        "status": "rolled_back",
        "transaction_id": tx_id,
        "backup_id": backup_id,
        "session_file": str(session_file),
        "restored_files": restored["restored_files"],
        "restored_instant": restored["restored_instant"],
        "created_files": created_files,
        "kept_audio_files": kept_audio_files,
        "fingerprint_after": restored["fingerprint_after"],
    }


__all__ = [
    "alignment_root",
    "check_session_fingerprint",
    "commit_alignment_transaction",
    "create_session_backup",
    "latest_backup",
    "list_backups",
    "restore_alignment_backup",
    "restore_backup",
    "rollback_alignment_transaction",
    "stage_alignment_operations",
    "validate_session_fingerprint",
]
