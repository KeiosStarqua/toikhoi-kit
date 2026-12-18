"""Safe, atomic Ardour XML edits for alignment workflows.

All edits go through ElementTree and are written atomically (temp file in the same
directory, then ``os.replace``). Source audio is never modified; newly aligned
audio is written under a unique name inside the session ``audiofiles`` directory.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
import tempfile
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from toikhoi_kit.core import SUPERCLOCK_PER_SECOND

from ._xml import parse_ardour_time
from .session import ArdourSession

if TYPE_CHECKING:
    from toikhoi_kit.core import AudioBuffer

SessionInput = ArdourSession | str | Path | ET.Element

_SAFE_STEM = re.compile(r"^[A-Za-z0-9._-]+$")
_NEGATIVE_TOKEN = re.compile(r"^[ab]-\d+$")
_POSITION_TOKEN = re.compile(r"^a\d+$")


def _sha256_repr(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def serialize_session_xml(root: ET.Element) -> bytes:
    """Serialize an Ardour session tree to deterministic UTF-8 XML bytes."""
    tree = ET.ElementTree(root)
    ET.indent(tree, space="  ")
    xml = ET.tostring(root, encoding="unicode").replace(" />", "/>")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n' + xml + "\n").encode("utf-8")


def atomic_write_bytes(path: str | Path, data: bytes) -> None:
    """Write ``data`` to ``path`` via a same-directory temp file and ``os.replace``."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent)
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.chmod(tmp_path, target.stat().st_mode & 0o777)
        except OSError:
            pass
        os.replace(tmp_path, target)
    except BaseException:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise


def _resolve_session(
    session: SessionInput,
) -> tuple[ET.Element, Path | None, Path | None, str]:
    if isinstance(session, ET.Element):
        return session, None, None, session.get("name") or "session"
    if isinstance(session, ArdourSession):
        return session.root, session.file, session.session_dir, session.name
    if isinstance(session, (str, Path)):
        parsed = ArdourSession(session)
        return parsed.root, parsed.file, parsed.session_dir, parsed.name
    raise TypeError(f"unsupported session input: {type(session).__name__}")


def _session_file(session: SessionInput) -> Path | None:
    _, file, _, _ = _resolve_session(session)
    return file


def fingerprint_session(session_or_path: SessionInput) -> str:
    """Return ``sha256:<hex>`` over the session XML bytes on disk."""
    if isinstance(session_or_path, ET.Element):
        data = ET.tostring(session_or_path, encoding="utf-8")
    elif isinstance(session_or_path, ArdourSession):
        data = session_or_path.file.read_bytes()
    else:
        path = Path(session_or_path).expanduser()
        if path.is_dir():
            path = ArdourSession(path).file
        else:
            path = path.resolve()
        data = path.read_bytes()
    return _sha256_repr(data)


def _root_context(root: ET.Element) -> tuple[float, int]:
    bpm = 120.0
    tempo = root.find("TempoMap/Tempos/Tempo")
    if tempo is None:
        tempo = root.find(".//Tempo")
    if tempo is not None:
        for key in ("npm", "enpm", "bpm", "value"):
            raw = tempo.get(key)
            if raw is None:
                continue
            try:
                value = float(raw)
            except ValueError:
                continue
            if value > 0:
                bpm = value
                break
    sps = SUPERCLOCK_PER_SECOND
    tempo_map = root.find("TempoMap")
    if tempo_map is not None:
        raw_sps = tempo_map.get("superclocks-per-second")
        if raw_sps:
            try:
                value_int = int(raw_sps)
                if value_int > 0:
                    sps = value_int
            except ValueError:
                pass
    return bpm, sps


def _find_region(root: ET.Element, region_id: int | str) -> ET.Element:
    wanted = str(region_id).strip()
    for region in root.findall(".//Region"):
        if (region.get("id") or "").strip() == wanted:
            return region
    raise ValueError(f"region not found: {region_id}")


def _ensure_not_locked(region: ET.Element) -> None:
    locked = region.get("locked")
    if locked is not None and locked.strip().lower() not in ("", "0", "false", "no"):
        raise ValueError(f"region {region.get('id')!r} is locked")


def _validate_number(name: str, value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a number")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite")
    return result


def _validate_nonnegative(name: str, value: Any) -> float:
    result = _validate_number(name, value)
    if result < 0:
        raise ValueError(f"{name} must be >= 0")
    return result


def _negative_token(raw: str) -> bool:
    return bool(_NEGATIVE_TOKEN.match(raw.strip()))


def _current_position_seconds(root: ET.Element, region: ET.Element) -> float:
    length_attr = region.get("length")
    if length_attr is None:
        raise ValueError(f"region {region.get('id')!r} has no length attribute")
    bpm, sps = _root_context(root)
    _, sep, raw_pos = length_attr.partition("@")
    raw_pos = raw_pos.strip()
    if sep and raw_pos:
        if not _POSITION_TOKEN.match(raw_pos):
            raise ValueError(f"unsupported position time domain: {raw_pos!r}")
        return parse_ardour_time(raw_pos, bpm=bpm, superclocks_per_second=sps) / sps
    main = length_attr.partition("@")[0]
    parse_ardour_time(main, bpm=bpm, superclocks_per_second=sps)
    return 0.0


def _set_position_in_root(root: ET.Element, region_id: int | str, position_seconds: float) -> float:
    position = _validate_nonnegative("position_seconds", position_seconds)
    region = _find_region(root, region_id)
    _ensure_not_locked(region)
    length_attr = region.get("length")
    if length_attr is None:
        raise ValueError(f"region {region.get('id')!r} has no length attribute")
    bpm, sps = _root_context(root)
    main, sep, raw_pos = length_attr.partition("@")
    parse_ardour_time(main, bpm=bpm, superclocks_per_second=sps)
    raw_pos = raw_pos.strip()
    if sep and raw_pos and not _POSITION_TOKEN.match(raw_pos):
        raise ValueError(f"unsupported position time domain: {raw_pos!r}")
    region.set("length", f"{main}@a{round(position * sps)}")
    return position


def _save_if_file(file: Path | None, root: ET.Element) -> None:
    if file is not None:
        atomic_write_bytes(file, serialize_session_xml(root))


def set_region_position(
    session_root_or_session: SessionInput, region_id: int | str, position_seconds: float
) -> float:
    """Move a region to ``position_seconds`` keeping its length and source offset."""
    root, file, _, _ = _resolve_session(session_root_or_session)
    position = _set_position_in_root(root, region_id, position_seconds)
    _save_if_file(file, root)
    return position


def _shift_region_in_root(root: ET.Element, region_id: int | str, shift_seconds: float) -> float:
    region = _find_region(root, region_id)
    _ensure_not_locked(region)
    shift = _validate_number("shift_seconds", shift_seconds)
    old_position = _current_position_seconds(root, region)
    return _set_position_in_root(root, region_id, old_position + shift)


def shift_region(
    session_root_or_session: SessionInput, region_id: int | str, shift_seconds: float
) -> float:
    """Shift a region's timeline position by ``shift_seconds`` (new position >= 0)."""
    root, file, _, _ = _resolve_session(session_root_or_session)
    position = _shift_region_in_root(root, region_id, shift_seconds)
    _save_if_file(file, root)
    return position


def _audio_dir_for(root: ET.Element, session_dir: Path, session_name: str) -> Path:
    interchange = session_dir / "interchange"
    canonical = interchange / session_name / "audiofiles"
    if canonical.exists():
        return canonical
    option = root.find("Config/Option[@name='audio-search-path']")
    if option is not None:
        raw = option.get("value")
        if raw:
            candidate = Path(raw).expanduser()
            if candidate.is_dir():
                return candidate
    if interchange.is_dir():
        candidates = sorted(interchange.glob("*/audiofiles"))
        if len(candidates) == 1:
            return candidates[0]
    return canonical


def _source_elements(root: ET.Element) -> list[ET.Element]:
    return root.findall(".//Sources/Source")


def _source_ids_in_root(root: ET.Element) -> set[str]:
    ids: set[str] = set()
    for source in _source_elements(root):
        raw = source.get("id")
        if raw is not None:
            ids.add(raw.strip())
    return ids


def _add_sources(root: ET.Element, filename: str, channels: int) -> list[str]:
    if channels <= 0:
        raise ValueError("audio must have at least one channel")
    sources_el = root.find("Sources")
    if sources_el is None:
        sources_el = ET.SubElement(root, "Sources")
    max_id = 0
    for source in _source_elements(root):
        raw = source.get("id")
        if raw is None:
            continue
        try:
            max_id = max(max_id, int(raw))
        except ValueError:
            continue
    ids: list[str] = []
    for channel in range(channels):
        source_id = str(max_id + 1 + channel)
        element = ET.SubElement(sources_el, "Source")
        element.set("name", filename)
        element.set("type", "audio")
        element.set("id", source_id)
        element.set("channel", str(channel))
        element.set("gain", "1")
        ids.append(source_id)
    return ids


def _sanitize_stem(value: str) -> str:
    stem = Path(str(value)).stem or str(value)
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-")
    return cleaned or "region"


def _region_stem(root: ET.Element, region: ET.Element, name_hint: str | None = None) -> str:
    if name_hint:
        return _sanitize_stem(name_hint)
    source_id = (region.get("source-0") or "").strip()
    if source_id:
        for source in _source_elements(root):
            if (source.get("id") or "").strip() == source_id:
                source_name = source.get("name")
                if source_name:
                    return _sanitize_stem(source_name)
    region_name = region.get("name")
    if region_name:
        return _sanitize_stem(region_name)
    return f"region-{region.get('id') or '0'}"


def _audio_content_hash(audio: AudioBuffer) -> str:
    digest = hashlib.sha256()
    digest.update(f"{audio.sample_rate}:{audio.channels}:{audio.frames}:".encode())
    digest.update(audio.data.tobytes())
    return digest.hexdigest()[:12]


def _candidate_audio_filename(stem: str, digest: str, attempt: int) -> str:
    suffix = "" if attempt <= 1 else f"-{attempt}"
    return f"{stem}-aligned-{digest}{suffix}.wav"


def _unique_audio_filename(
    audio_dir: Path, stem: str, digest: str, reserved: Iterable[str] = ()
) -> str:
    blocked = set(reserved)
    attempt = 1
    while True:
        candidate = _candidate_audio_filename(stem, digest, attempt)
        if candidate not in blocked and not (audio_dir / candidate).exists():
            return candidate
        attempt += 1


def create_region_audio(
    session: SessionInput,
    region_id: int | str,
    corrected_audio: AudioBuffer,
    name_hint: str | None = None,
) -> dict[str, Any]:
    """Write aligned audio to a new WAV and add its Source entries to the session."""
    root, file, session_dir, session_name = _resolve_session(session)
    if session_dir is None:
        raise ValueError("create_region_audio requires a session path or ArdourSession")
    region = _find_region(root, region_id)
    _ensure_not_locked(region)
    if corrected_audio.channels <= 0:
        raise ValueError("audio must have at least one channel")
    audio_dir = _audio_dir_for(root, session_dir, session_name)
    audio_dir.mkdir(parents=True, exist_ok=True)
    stem = _region_stem(root, region, name_hint)
    digest = _audio_content_hash(corrected_audio)

    reserved_name = ""
    candidate_path: Path | None = None
    while True:
        candidate = _unique_audio_filename(audio_dir, stem, digest)
        candidate_path = audio_dir / candidate
        try:
            fd = os.open(candidate_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            os.close(fd)
        except FileExistsError:
            continue
        reserved_name = candidate
        break
    assert candidate_path is not None
    try:
        corrected_audio.save(candidate_path)
        source_ids = _add_sources(root, reserved_name, corrected_audio.channels)
        _save_if_file(file, root)
    except BaseException:
        try:
            candidate_path.unlink()
        except OSError:
            pass
        raise
    return {
        "path": candidate_path,
        "name": reserved_name,
        "source_ids": source_ids,
        "channels": corrected_audio.channels,
        "sample_rate": corrected_audio.sample_rate,
        "frames": corrected_audio.frames,
        "duration": corrected_audio.duration,
        "hash": digest,
    }


def _replace_region_source_in_root(
    root: ET.Element,
    region_id: int | str,
    source_ids: Sequence[str],
    *,
    new_length_seconds: float,
    new_position_seconds: float | None,
    new_source_start_seconds: float,
) -> dict[str, Any]:
    region = _find_region(root, region_id)
    _ensure_not_locked(region)
    ids = [str(item) for item in source_ids]
    if not ids:
        raise ValueError("at least one source id is required")
    existing_ids = _source_ids_in_root(root)
    missing = sorted({item for item in ids if item not in existing_ids})
    if missing:
        raise ValueError(f"source id(s) not found in session Sources: {', '.join(missing)}")
    length = _validate_nonnegative("new_length_seconds", new_length_seconds)
    if new_position_seconds is None:
        position = _current_position_seconds(root, region)
    else:
        position = _validate_nonnegative("new_position_seconds", new_position_seconds)
    start = _validate_nonnegative("new_source_start_seconds", new_source_start_seconds)
    _, sps = _root_context(root)

    for key in [key for key in region.attrib if key.startswith("source-")]:
        del region.attrib[key]
    for index, source_id in enumerate(ids):
        region.set(f"source-{index}", source_id)

    def _index(key: str) -> int:
        suffix = key.rsplit("-", 1)[-1]
        return int(suffix) if suffix.isdigit() else 0

    master_keys = sorted(
        (key for key in region.attrib if key.startswith("master-source-")), key=_index
    )
    if master_keys:
        last = ids[-1]
        for index, key in enumerate(master_keys):
            region.set(key, ids[index] if index < len(ids) else last)
    if "channels" in region.attrib:
        region.set("channels", str(len(ids)))
    region.set("start", f"a{round(start * sps)}")
    region.set("length", f"a{round(length * sps)}@a{round(position * sps)}")
    return {
        "region_id": str(region.get("id") or region_id),
        "source_ids": ids,
        "channels": len(ids),
        "length_seconds": length,
        "position_seconds": position,
        "source_start_seconds": start,
    }


def replace_region_source(
    session: SessionInput,
    region_id: int | str,
    audio_path: str | Path,
    source_ids: Sequence[str],
    new_length_seconds: float,
    new_position_seconds: float | None = None,
    new_source_start_seconds: float = 0.0,
) -> dict[str, Any]:
    """Point a region at new source ids and update its timing/channels metadata."""
    root, file, _, _ = _resolve_session(session)
    audio = Path(audio_path).expanduser()
    if not audio.is_file():
        raise FileNotFoundError(f"audio file not found: {audio}")
    import soundfile as sf

    channels = int(sf.info(str(audio)).channels)
    if len(source_ids) != channels:
        raise ValueError(
            f"source_ids count ({len(source_ids)}) does not match audio channels ({channels})"
        )
    info = _replace_region_source_in_root(
        root,
        region_id,
        source_ids,
        new_length_seconds=new_length_seconds,
        new_position_seconds=new_position_seconds,
        new_source_start_seconds=new_source_start_seconds,
    )
    _save_if_file(file, root)
    info["audio_path"] = str(audio)
    return info


def _validate_root(
    root: ET.Element,
    *,
    session_dir: Path | None,
    session_name: str,
    allow_missing_audio: frozenset[str] = frozenset(),
) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    bpm, sps = _root_context(root)
    audio_dir: Path | None = None
    if session_dir is not None:
        audio_dir = _audio_dir_for(root, session_dir, session_name)
    else:
        option = root.find("Config/Option[@name='audio-search-path']")
        if option is not None:
            raw_path = option.get("value")
            if raw_path:
                audio_dir = Path(raw_path).expanduser()

    source_ids: set[str] = set()
    for source in _source_elements(root):
        source_id = source.get("id")
        if source_id is not None:
            source_ids.add(source_id.strip())
        name = source.get("name")
        if not name:
            continue
        if (source.get("type") or "audio") != "audio":
            continue
        flags = {flag.strip() for flag in (source.get("flags") or "").split(",") if flag.strip()}
        if "Empty" in flags:
            continue
        if audio_dir is not None and name not in allow_missing_audio:
            audio_path = audio_dir / name
            if not audio_path.is_file():
                issues.append(
                    {
                        "code": "missing_audio_file",
                        "source_id": source_id or "",
                        "name": name,
                        "path": str(audio_path),
                        "message": f"audio file missing for Source {name!r}: {audio_path}",
                    }
                )

    for region in root.findall(".//Region"):
        region_id = region.get("id") or ""
        for attr, value in region.attrib.items():
            if attr.startswith(("source-", "master-source-")) and value.strip() not in source_ids:
                issues.append(
                    {
                        "code": "missing_source",
                        "region_id": region_id,
                        "attribute": attr,
                        "source_id": value,
                        "message": (f"region {region_id!r} references missing Source {value!r}"),
                    }
                )

        start_raw = region.get("start")
        if start_raw is None:
            issues.append(
                {
                    "code": "invalid_start",
                    "region_id": region_id,
                    "message": f"region {region_id!r} has no start time",
                }
            )
        elif _negative_token(start_raw):
            issues.append(
                {
                    "code": "negative_start",
                    "region_id": region_id,
                    "value": start_raw,
                    "message": f"region {region_id!r} has negative start time {start_raw!r}",
                }
            )
        else:
            try:
                parse_ardour_time(start_raw, bpm=bpm, superclocks_per_second=sps)
            except ValueError as exc:
                issues.append(
                    {
                        "code": "invalid_start",
                        "region_id": region_id,
                        "value": start_raw,
                        "message": str(exc),
                    }
                )

        length_raw = region.get("length")
        if length_raw is None:
            issues.append(
                {
                    "code": "invalid_length",
                    "region_id": region_id,
                    "message": f"region {region_id!r} has no length attribute",
                }
            )
            continue
        main, sep, raw_pos = length_raw.partition("@")
        main_negative = _negative_token(main)
        pos_negative = bool(sep and raw_pos and _negative_token(raw_pos))
        if main_negative:
            issues.append(
                {
                    "code": "negative_length",
                    "region_id": region_id,
                    "value": main,
                    "message": f"region {region_id!r} has negative length {main!r}",
                }
            )
        if pos_negative:
            issues.append(
                {
                    "code": "negative_position",
                    "region_id": region_id,
                    "value": raw_pos,
                    "message": f"region {region_id!r} has negative position {raw_pos!r}",
                }
            )
        if not main_negative:
            try:
                parse_ardour_time(main, bpm=bpm, superclocks_per_second=sps)
            except ValueError as exc:
                issues.append(
                    {
                        "code": "invalid_length",
                        "region_id": region_id,
                        "value": main,
                        "message": str(exc),
                    }
                )
        if sep and raw_pos and not pos_negative:
            try:
                parse_ardour_time(raw_pos, bpm=bpm, superclocks_per_second=sps)
            except ValueError as exc:
                issues.append(
                    {
                        "code": "invalid_position",
                        "region_id": region_id,
                        "value": raw_pos,
                        "message": str(exc),
                    }
                )
    return issues


def validate_session_references(session_or_path: SessionInput) -> list[dict[str, Any]]:
    """Return reference/timing issues found in a session (empty list when valid)."""
    root, _, session_dir, session_name = _resolve_session(session_or_path)
    return _validate_root(root, session_dir=session_dir, session_name=session_name)


def validate_staged_session(
    xml_path: str | Path, *, allow_missing_audio: Iterable[str] = ()
) -> list[dict[str, Any]]:
    """Parse a staged session XML file and validate its references and times."""
    path = Path(xml_path).expanduser().resolve()
    root = ET.parse(path).getroot()
    session_dir = path.parent
    for candidate in (path.parent, *path.parent.parents):
        if (candidate / ".toikhoi" / "alignment").is_dir():
            session_dir = candidate
            break
    session_name = root.get("name") or session_dir.name
    allowed = frozenset(str(name) for name in allow_missing_audio)
    return _validate_root(
        root,
        session_dir=session_dir,
        session_name=session_name,
        allow_missing_audio=allowed,
    )


PLAN_OPERATION_KINDS = (
    "SHIFT_REGION",
    "GLOBAL_STRETCH",
    "LOCAL_WARP",
    "NOOP",
    "MANUAL_REVIEW",
)


def read_plan_operations(plan: dict[str, Any]) -> list[dict[str, Any]]:
    """Validate a plan dict and return normalized operation dicts (kind uppercased)."""
    if not isinstance(plan, dict):
        raise TypeError("plan must be a mapping")
    raw_operations = plan.get("operations")
    if raw_operations is None:
        raise ValueError("plan must contain an 'operations' list")
    if not isinstance(raw_operations, list):
        raise TypeError("plan 'operations' must be a list")
    operations: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_operations):
        if not isinstance(raw, dict):
            raise TypeError(f"operation {index} must be a mapping")
        raw_kind = raw.get("kind", raw.get("type"))
        if not isinstance(raw_kind, str) or not raw_kind.strip():
            raise ValueError(f"operation {index} is missing a kind")
        kind = raw_kind.strip().upper()
        if kind not in PLAN_OPERATION_KINDS:
            raise ValueError(f"operation {index} has unsupported kind: {raw_kind!r}")
        item = dict(raw)
        item["kind"] = kind
        operations.append(item)
    return operations


__all__ = [
    "PLAN_OPERATION_KINDS",
    "atomic_write_bytes",
    "create_region_audio",
    "fingerprint_session",
    "read_plan_operations",
    "replace_region_source",
    "serialize_session_xml",
    "set_region_position",
    "shift_region",
    "validate_session_references",
    "validate_staged_session",
]
