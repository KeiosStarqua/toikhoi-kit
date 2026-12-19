"""Bundled Studio Noir template rendering for published music release sites."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .site import SiteManifest

_TEMPLATE_PATH = Path(__file__).with_name("studio_template.html")
_DATA_MARKER = '<script id="studio-data" type="application/json">null</script>'


def build_site_data(
    manifest: SiteManifest,
    audio_srcs: dict[tuple[int, int], str],
    *,
    artwork_src: str | None = None,
) -> dict[str, Any]:
    """Build the JSON payload consumed by the Studio Noir frontend."""
    from .site import _ascii_slug

    release_id = (manifest.release_id or "").strip() or _ascii_slug(manifest.title, "release")

    versions: list[dict[str, Any]] = []
    for i, section in enumerate(manifest.sections):
        anchor = _ascii_slug(section.id or f"v{i + 1}", f"section-{i + 1}")
        primary_index = next((j for j in range(len(section.audio)) if (i, j) in audio_srcs), None)
        primary_track = section.audio[primary_index] if primary_index is not None else None
        primary_src = audio_srcs.get((i, primary_index)) if primary_index is not None else None
        version: dict[str, Any] = {
            "id": anchor,
            "number": anchor,
            "title": section.title,
            "chips": list(section.chips),
            "changelog": list(section.changelog),
            "audio": primary_src,
            "emptyNote": section.empty_note or "Chưa có file âm thanh cho mục này.",
        }
        if section.subtitle:
            version["subtitle"] = section.subtitle
        if section.description:
            version["description"] = section.description
        if section.badge:
            version["badge"] = section.badge
        if section.featured:
            version["featured"] = True
        if section.duration or manifest.duration:
            version["duration"] = section.duration or manifest.duration
        if section.loudness_lufs is not None:
            version["loudnessLufs"] = section.loudness_lufs
        if section.released:
            version["released"] = section.released
        if primary_track is not None:
            version["label"] = primary_track.label
            if primary_track.note:
                version["note"] = primary_track.note
            if primary_track.peaks:
                version["peaks"] = list(primary_track.peaks)
        versions.append(version)

    lyrics: list[dict[str, Any]] = []
    for index, line in enumerate(manifest.lyrics, start=1):
        lyric: dict[str, Any] = {"text": line.text}
        if line.id is not None:
            lyric["id"] = line.id
        else:
            lyric["id"] = index
        if line.start_ms is not None:
            lyric["startMs"] = line.start_ms
        if line.end_ms is not None:
            lyric["endMs"] = line.end_ms
        if line.words:
            words: list[dict[str, Any]] = []
            for word in line.words:
                word_data: dict[str, Any] = {"text": word.text}
                if word.start_ms is not None:
                    word_data["startMs"] = word.start_ms
                if word.end_ms is not None:
                    word_data["endMs"] = word.end_ms
                words.append(word_data)
            lyric["words"] = words
        lyrics.append(lyric)

    notes: list[dict[str, Any]] = []
    for note in manifest.notes:
        note_data: dict[str, Any] = {"title": note.title, "body": note.body}
        if note.date:
            note_data["date"] = note.date
        notes.append(note_data)

    release: dict[str, Any] = {
        "id": release_id,
        "title": manifest.title,
        "artist": manifest.artist,
        "type": manifest.release_type,
        "year": manifest.year or "",
        "artwork": artwork_src,
        "accent": manifest.accent or "#739F8E",
        "description": manifest.subtitle or "",
        "story": manifest.story or "",
        "credits": [{"role": credit.role, "name": credit.name} for credit in manifest.credits],
        "lyrics": lyrics,
        "notes": notes,
        "links": [{"label": link.label, "url": link.url} for link in manifest.links],
        "regions": [
            {
                "id": region.id,
                "label": region.label,
                "startSec": region.start_sec,
                "endSec": region.end_sec,
            }
            for region in manifest.regions
        ],
        "versions": versions,
    }
    if manifest.release_date:
        release["releaseDate"] = manifest.release_date
    if manifest.bpm is not None:
        release["bpm"] = manifest.bpm
    if manifest.key:
        release["key"] = manifest.key
    if manifest.duration:
        release["duration"] = manifest.duration

    site: dict[str, Any] = {"title": manifest.title}
    if manifest.eyebrow:
        site["eyebrow"] = manifest.eyebrow
    if manifest.subtitle:
        site["subtitle"] = manifest.subtitle
    return {"site": site, "releases": [release]}


def render_site_html(
    manifest: SiteManifest,
    audio_srcs: dict[tuple[int, int], str],
    *,
    artwork_src: str | None = None,
) -> str:
    """Render the bundled Studio Noir single-file app with this release's data."""
    template = _TEMPLATE_PATH.read_text(encoding="utf-8")
    if _DATA_MARKER not in template:
        raise RuntimeError("bundled Studio Noir template is missing the data marker")
    data = build_site_data(manifest, audio_srcs, artwork_src=artwork_src)
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    payload = payload.replace("</", "<\\/")
    script = f'<script id="studio-data" type="application/json">{payload}</script>'
    return template.replace(_DATA_MARKER, script, 1)


__all__ = ["build_site_data", "render_site_html"]
