"""Create a new Ardour session directory from an existing session.

Mirrors the proven project workflow: a new session XML with a fresh name, UUID and
audio-search path; interchange audio and peaks shared through relative symlinks;
MIDI files copied. The source session is never modified and an existing destination
is refused.
"""

from __future__ import annotations

import html
import os
import re
import shutil
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

from .session import ArdourSession

_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_SESSION_TAG = re.compile(r"<Session\b[^>]*>", re.DOTALL)
_NAME_ATTR = re.compile(r'\bname="[^"]*"')
_UUID_ATTR = re.compile(r'\buuid="[^"]*"')
_AUDIO_SEARCH_TAG = re.compile(r'<Option\b[^>]*\bname="audio-search-path"[^>]*>')


def _rewrite_session_tag(xml: str, new_name: str) -> str:
    match = _SESSION_TAG.search(xml)
    if match is None:
        raise ValueError("source session XML has no <Session> tag")
    tag = match.group(0)
    if not _NAME_ATTR.search(tag):
        raise ValueError("source session <Session> tag has no name attribute")
    new_tag = _NAME_ATTR.sub(f'name="{html.escape(new_name, quote=True)}"', tag, count=1)
    if _UUID_ATTR.search(new_tag):
        new_tag = _UUID_ATTR.sub(f'uuid="{uuid.uuid4()}"', new_tag, count=1)
    return xml[: match.start()] + new_tag + xml[match.end() :]


def _rewrite_audio_search_path(xml: str, audio_path: Path) -> str:
    matches = list(_AUDIO_SEARCH_TAG.finditer(xml))
    if len(matches) != 1:
        raise ValueError(
            "source session XML must contain exactly one audio-search-path option "
            f"(found {len(matches)})"
        )
    match = matches[0]
    tag = match.group(0)
    value = str(audio_path)
    if not re.search(r'\bvalue="[^"]*"', tag):
        raise ValueError("audio-search-path option has no value attribute")
    new_tag = re.sub(
        r'\bvalue="[^"]*"',
        f'value="{html.escape(value, quote=True)}"',
        tag,
        count=1,
    )
    return xml[: match.start()] + new_tag + xml[match.end() :]


def _rewrite_snapshot(xml: str, new_name: str) -> str:
    escaped = html.escape(new_name, quote=True)
    return re.sub(
        r'(<LastUsedSnapshot\s+name=")[^"]*(")',
        lambda m: f"{m.group(1)}{escaped}{m.group(2)}",
        xml,
        count=1,
    )


def _verify_copy(
    dst_xml: Path,
    new_name: str,
    audio_dir: Path,
    midi_dir: Path,
) -> None:
    root = ET.parse(dst_xml).getroot()
    if root.tag != "Session" or root.get("name") != new_name:
        raise RuntimeError(f"copied session XML has unexpected name: {root.get('name')!r}")
    audio_names = {p.name for p in audio_dir.iterdir()}
    midi_names = {p.name for p in midi_dir.iterdir()} if midi_dir.is_dir() else set()
    missing: set[str] = set()
    for source in root.findall(".//Sources/Source"):
        name = source.get("name")
        if not name:
            continue
        flags = {flag.strip() for flag in source.get("flags", "").split(",")}
        if "Empty" in flags:
            continue
        kind = source.get("type", "audio")
        if kind == "midi":
            if name not in midi_names:
                missing.add(name)
        elif name not in audio_names:
            missing.add(name)
    if missing:
        preview = ", ".join(sorted(missing)[:5])
        raise RuntimeError(f"unresolved sources in {dst_xml}: {preview}")


def copy_session(src: str | Path, dst: str | Path, *, name: str | None = None) -> Path:
    """Copy an Ardour session directory to a new session directory.

    ``src`` may be a session directory or its ``.ardour`` file. ``dst`` must not
    exist; ``name`` sets the new session name (defaults to the destination
    directory name). Audio files and peaks are shared with the source through
    relative symlinks; MIDI files are copied. Returns the path to the new
    ``.ardour`` file.
    """
    source = ArdourSession(src)
    src_dir = source.session_dir
    src_name = source.name
    src_dir_name = src_dir.name

    audio_dir = src_dir / "interchange" / src_name / "audiofiles"
    if not audio_dir.is_dir() and src_dir_name != src_name:
        alt = src_dir / "interchange" / src_dir_name / "audiofiles"
        if alt.is_dir():
            audio_dir = alt
    if not audio_dir.is_dir():
        raise FileNotFoundError(f"source session has no audio directory: {audio_dir}")
    interchange_dir = audio_dir.parent
    midi_dir = interchange_dir / "midifiles"
    peaks_dir = src_dir / "peaks"

    dst_path = Path(dst).expanduser().resolve()
    if dst_path.exists():
        raise FileExistsError(f"destination already exists: {dst_path}")
    if dst_path.name.endswith(".ardour") or not dst_path.name:
        raise ValueError("destination must be a session directory, not an .ardour file")
    new_name = name if name is not None else dst_path.name
    if not _SAFE_NAME.match(new_name):
        raise ValueError(f"session name {new_name!r} must match [A-Za-z0-9][A-Za-z0-9._-]*")

    source_xml = source.file.read_text(encoding="utf-8")
    dst_interchange = dst_path / "interchange" / new_name
    dst_audio_link = dst_interchange / "audiofiles"
    xml = _rewrite_session_tag(source_xml, new_name)
    xml = _rewrite_audio_search_path(xml, dst_audio_link)

    created = False
    try:
        dst_path.mkdir(parents=True)
        created = True
        for sub in ("analysis", "dead", "externals", "plugins"):
            (dst_path / sub).mkdir()
        for meta in ("instant.xml", "rus.xml"):
            src_meta = src_dir / meta
            if src_meta.is_file():
                text = src_meta.read_text(encoding="utf-8")
                if meta == "instant.xml":
                    text = _rewrite_snapshot(text, new_name)
                (dst_path / meta).write_text(text, encoding="utf-8")

        dst_interchange.mkdir(parents=True)
        os.symlink(os.path.relpath(audio_dir.resolve(), dst_interchange), dst_audio_link)
        if midi_dir.is_dir():
            shutil.copytree(midi_dir, dst_interchange / "midifiles")
        else:
            (dst_interchange / "midifiles").mkdir()
        if peaks_dir.is_dir():
            os.symlink(os.path.relpath(peaks_dir.resolve(), dst_path), dst_path / "peaks")

        dst_xml = dst_path / f"{new_name}.ardour"
        dst_xml.write_text(xml, encoding="utf-8")
        _verify_copy(dst_xml, new_name, dst_audio_link, dst_interchange / "midifiles")
        return dst_xml
    except Exception:
        if created:
            shutil.rmtree(dst_path, ignore_errors=True)
        raise


__all__ = ["copy_session"]
