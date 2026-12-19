"""Bundled Studio Noir template rendering for published music release sites."""

from __future__ import annotations

import html
import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .site import ReleaseManifest, SiteManifest

_TEMPLATE_PATH = Path(__file__).with_name("studio_template.html")
_DATA_MARKER = '<script id="studio-data" type="application/json">null</script>'


def _release_payload(
    release: ReleaseManifest,
    release_id: str,
    audio_srcs: dict[tuple[int, int, int], str],
    release_index: int,
    artwork_src: str | None,
    default_accent: str = "#739F8E",
) -> dict[str, Any]:
    versions: list[dict[str, Any]] = []
    for i, section in enumerate(release.sections):
        from .site import _ascii_slug

        anchor = _ascii_slug(section.id or f"v{i + 1}", f"section-{i + 1}")
        tracks_payload: list[dict[str, Any]] = []
        for track_index, track in enumerate(section.audio):
            src = audio_srcs.get((release_index, i, track_index))
            if src is None:
                continue
            track_data: dict[str, Any] = {
                "kind": track.kind,
                "label": track.label,
                "audio": src,
            }
            if track.note:
                track_data["note"] = track.note
            if track.peaks:
                track_data["peaks"] = list(track.peaks)
            tracks_payload.append(track_data)
        # Default to the "final" render when a version carries several kinds; else first track.
        primary_data = next(
            (item for item in tracks_payload if item["kind"] == "final"),
            tracks_payload[0] if tracks_payload else None,
        )
        primary_src = primary_data["audio"] if primary_data is not None else None
        version: dict[str, Any] = {
            "id": anchor,
            "number": anchor,
            "title": section.title,
            "chips": list(section.chips),
            "changelog": list(section.changelog),
            "audio": primary_src,
            "tracks": tracks_payload,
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
        if section.duration or release.duration:
            version["duration"] = section.duration or release.duration
        if section.loudness_lufs is not None:
            version["loudnessLufs"] = section.loudness_lufs
        if section.released:
            version["released"] = section.released
        if primary_data is not None:
            version["label"] = primary_data["label"]
            if primary_data.get("note"):
                version["note"] = primary_data["note"]
            if primary_data.get("peaks"):
                version["peaks"] = list(primary_data["peaks"])
        versions.append(version)

    lyrics: list[dict[str, Any]] = []
    for index, line in enumerate(release.lyrics, start=1):
        lyric: dict[str, Any] = {"text": line.text, "id": line.id if line.id is not None else index}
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
    for note in release.notes:
        note_data: dict[str, Any] = {"title": note.title, "body": note.body}
        if note.date:
            note_data["date"] = note.date
        notes.append(note_data)

    payload: dict[str, Any] = {
        "id": release_id,
        "title": release.title,
        "artist": release.artist,
        "type": release.release_type,
        "year": release.year or "",
        "artwork": artwork_src,
        "accent": release.accent or default_accent,
        "description": release.subtitle or "",
        "story": release.story or "",
        "credits": [{"role": credit.role, "name": credit.name} for credit in release.credits],
        "lyrics": lyrics,
        "notes": notes,
        "links": [{"label": link.label, "url": link.url} for link in release.links],
        "regions": [
            {
                "id": region.id,
                "label": region.label,
                "startSec": region.start_sec,
                "endSec": region.end_sec,
            }
            for region in release.regions
        ],
        "versions": versions,
    }
    if release.release_date:
        payload["releaseDate"] = release.release_date
    if release.bpm is not None:
        payload["bpm"] = release.bpm
    if release.key:
        payload["key"] = release.key
    if release.duration:
        payload["duration"] = release.duration
    return payload


def build_site_data(
    manifest: SiteManifest,
    audio_srcs: dict[tuple[int, int, int], str],
    *,
    artwork_srcs: dict[int, str] | None = None,
) -> dict[str, Any]:
    """Build the JSON payload consumed by the Studio Noir frontend."""
    from .site import release_identifier, site_releases

    releases = site_releases(manifest)
    artworks = artwork_srcs or {}
    brand = (manifest.brand or "").strip() or (releases[0].artist if releases else "") or "ToiKhoi"
    brand_mark = (manifest.brand_mark or "").strip() or brand[:1].upper() or "S"
    default_accent = manifest.accent or "#739F8E"
    release_payloads: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, release in enumerate(releases):
        release_id = release_identifier(release)
        if release_id in seen:
            raise ValueError(f"duplicate release id: {release_id}")
        seen.add(release_id)
        release_payloads.append(
            _release_payload(
                release,
                release_id,
                audio_srcs,
                index,
                artworks.get(index),
                default_accent=default_accent,
            )
        )

    site: dict[str, Any] = {
        "title": manifest.title,
        "brand": brand,
        "brandMark": brand_mark,
        "accent": default_accent,
        "lang": manifest.lang,
    }
    if manifest.eyebrow:
        site["eyebrow"] = manifest.eyebrow
    if manifest.subtitle:
        site["subtitle"] = manifest.subtitle
    if manifest.about:
        site["about"] = manifest.about
    if manifest.about_note:
        site["aboutNote"] = manifest.about_note
    if manifest.highlights:
        site["highlights"] = list(manifest.highlights)
    if manifest.footer:
        site["footer"] = manifest.footer
    return {"site": site, "releases": release_payloads}


def render_site_html(
    manifest: SiteManifest,
    audio_srcs: dict[tuple[int, int, int], str],
    *,
    artwork_srcs: dict[int, str] | None = None,
    custom_css: str | None = None,
) -> str:
    """Render the bundled Studio Noir single-file app with this site's data."""
    template = _TEMPLATE_PATH.read_text(encoding="utf-8")
    if _DATA_MARKER not in template:
        raise RuntimeError("bundled Studio Noir template is missing the data marker")
    data = build_site_data(manifest, audio_srcs, artwork_srcs=artwork_srcs)
    site = data["site"]
    lang = html.escape(str(site.get("lang") or "vi"), quote=True)
    template = re.sub(r'<html lang="[^"]*"', f'<html lang="{lang}"', template, count=1)
    releases = data["releases"]
    title = f"{releases[0]['title']} — {site['brand']}" if releases else str(site["brand"])
    template = re.sub(
        r"<title>.*?</title>",
        lambda _: f"<title>{html.escape(title)}</title>",
        template,
        count=1,
        flags=re.DOTALL,
    )
    if custom_css:
        safe_css = custom_css.replace("</", "<\\/")
        template = template.replace(
            "</head>",
            f'<style id="site-custom-css">\n{safe_css}\n</style>\n</head>',
            1,
        )
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    payload = payload.replace("</", "<\\/")
    script = f'<script id="studio-data" type="application/json">{payload}</script>'
    return template.replace(_DATA_MARKER, script, 1)


__all__ = ["build_site_data", "render_site_html"]
