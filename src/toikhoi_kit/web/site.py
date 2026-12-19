"""Release manifests and static Studio Noir music sites."""

from __future__ import annotations

import json
import os
import shutil
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .template import render_site_html


class AudioTrack(BaseModel):
    """One playable audio item inside a release version."""

    model_config = ConfigDict(extra="forbid")

    label: str = "Audio"
    file: str | None = None
    url: str | None = None
    note: str | None = None
    kind: str = "beat"
    peaks: list[float] | None = None

    @model_validator(mode="after")
    def _one_source(self) -> AudioTrack:
        if bool(self.file) == bool(self.url):
            raise ValueError("audio item needs exactly one of 'file' or 'url'")
        return self


class SiteSection(BaseModel):
    """One version of a release (e.g. an alternate mix, beat or master)."""

    model_config = ConfigDict(extra="forbid")

    id: str | None = None
    title: str
    subtitle: str | None = None
    description: str | None = None
    badge: str | None = None
    featured: bool = False
    chips: list[str] = Field(default_factory=list)
    audio: list[AudioTrack] = Field(default_factory=list)
    empty_note: str | None = None
    changelog: list[str] = Field(default_factory=list)
    loudness_lufs: float | None = None
    released: str | None = None
    duration: str | None = None


class Credit(BaseModel):
    """One credit row for a release."""

    model_config = ConfigDict(extra="forbid")

    role: str
    name: str


class LyricWord(BaseModel):
    """One timed word inside a lyric line."""

    model_config = ConfigDict(extra="forbid")

    text: str
    start_ms: int | None = Field(default=None, ge=0)
    end_ms: int | None = Field(default=None, ge=0)


class LyricLine(BaseModel):
    """One timed lyric line."""

    model_config = ConfigDict(extra="forbid")

    id: int | None = None
    text: str
    start_ms: int | None = Field(default=None, ge=0)
    end_ms: int | None = Field(default=None, ge=0)
    words: list[LyricWord] = Field(default_factory=list)


class ProductionNote(BaseModel):
    """One production note / changelog entry."""

    model_config = ConfigDict(extra="forbid")

    title: str
    date: str | None = None
    body: str


class SocialLink(BaseModel):
    """One artist or release link."""

    model_config = ConfigDict(extra="forbid")

    label: str
    url: str


class CompareRegion(BaseModel):
    """A named timeline region used for A/B loop comparison."""

    model_config = ConfigDict(extra="forbid")

    id: str
    label: str
    start_sec: float = Field(ge=0)
    end_sec: float = Field(ge=0)


class SiteManifest(BaseModel):
    """YAML/JSON manifest describing a Studio Noir music release site."""

    model_config = ConfigDict(extra="forbid")

    title: str
    eyebrow: str | None = None
    subtitle: str | None = None
    meta: list[str] = Field(default_factory=list)
    footer: str | None = None
    lang: str = "vi"
    sections: list[SiteSection] = Field(min_length=1)
    artist: str = "ToiKhoi"
    release_id: str | None = None
    artwork: str | None = None
    accent: str | None = None
    release_type: str = "Single"
    year: str | None = None
    release_date: str | None = None
    bpm: int | None = None
    key: str | None = None
    duration: str | None = None
    story: str | None = None
    credits: list[Credit] = Field(default_factory=list)
    lyrics: list[LyricLine] = Field(default_factory=list)
    notes: list[ProductionNote] = Field(default_factory=list)
    links: list[SocialLink] = Field(default_factory=list)
    regions: list[CompareRegion] = Field(default_factory=list)


@dataclass
class SiteBuildResult:
    """Result of building a static site into a directory."""

    site_dir: Path
    index: Path
    audio_files: list[str]
    sections: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "site_dir": str(self.site_dir),
            "index": str(self.index),
            "audio_files": list(self.audio_files),
            "sections": self.sections,
        }


def load_site_manifest(path: str | Path) -> SiteManifest:
    """Load and validate a YAML/JSON site manifest."""
    manifest_path = Path(path)
    if not manifest_path.is_file():
        raise FileNotFoundError(f"site manifest not found: {manifest_path}")
    try:
        data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ValueError(f"cannot parse site manifest {manifest_path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"site manifest must be a mapping: {manifest_path}")  # noqa: TRY004
    try:
        return SiteManifest.model_validate(data)
    except ValidationError as exc:
        raise ValueError(f"invalid site manifest: {exc}") from exc


def save_site_manifest(manifest: SiteManifest, path: str | Path) -> Path:
    """Write a site manifest atomically as YAML or JSON (by file suffix)."""
    manifest_path = Path(path)
    data = manifest.model_dump(exclude_none=True, exclude_defaults=True)
    if manifest_path.suffix.lower() == ".json":
        text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    else:
        text = yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = manifest_path.with_name(manifest_path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, manifest_path)
    return manifest_path


def add_section_audio(
    manifest: SiteManifest,
    *,
    section_id: str,
    tracks: list[AudioTrack],
    title: str | None = None,
    subtitle: str | None = None,
    description: str | None = None,
    badge: str | None = None,
) -> SiteManifest:
    """Append tracks to a section, creating the section if its id is new."""
    if not tracks:
        raise ValueError("at least one audio track is required")
    for index, section in enumerate(manifest.sections):
        anchor = _ascii_slug(section.id or f"section-{index + 1}", f"section-{index + 1}")
        if section.id == section_id or anchor == section_id:
            update: dict[str, Any] = {"audio": [*section.audio, *tracks]}
            for key, value in (
                ("subtitle", subtitle),
                ("description", description),
                ("badge", badge),
                ("title", title),
            ):
                if value is not None:
                    update[key] = value
            new_section = section.model_copy(update=update)
            sections = [
                new_section if i == index else item for i, item in enumerate(manifest.sections)
            ]
            return manifest.model_copy(update={"sections": sections})
    if not title:
        raise ValueError(f"section '{section_id}' is new; pass a title")
    created = SiteSection(
        id=section_id,
        title=title,
        subtitle=subtitle,
        description=description,
        badge=badge,
        audio=list(tracks),
    )
    return manifest.model_copy(update={"sections": [*manifest.sections, created]})


def _ascii_slug(value: str, fallback: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii").lower()
    cleaned = "".join(ch if ch.isalnum() else "-" for ch in ascii_text)
    cleaned = "-".join(part for part in cleaned.split("-") if part)
    return cleaned or fallback


def _copy_artwork(manifest: SiteManifest, source: Path, output: Path) -> str | None:
    if not manifest.artwork:
        return None
    raw = manifest.artwork.strip()
    if raw.startswith(("http://", "https://", "data:")):
        return raw
    artwork_file = Path(raw)
    if not artwork_file.is_absolute():
        artwork_file = source / artwork_file
    if not artwork_file.is_file():
        raise FileNotFoundError(f"artwork file not found: {artwork_file}")
    suffix = artwork_file.suffix.lower() or ".img"
    assets_dir = output / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    dest = assets_dir / f"artwork{suffix}"
    shutil.copy2(artwork_file, dest)
    return dest.relative_to(output).as_posix()


def build_site(
    manifest: SiteManifest,
    *,
    source_dir: str | Path = ".",
    out_dir: str | Path,
    force: bool = False,
) -> SiteBuildResult:
    """Build a self-contained static Studio Noir release site using the bundled template."""
    source = Path(source_dir)
    output = Path(out_dir)
    index_path = output / "index.html"
    if index_path.exists() and not force:
        raise ValueError(f"site already exists: {index_path} (pass force/--force to overwrite)")
    output.mkdir(parents=True, exist_ok=True)
    audio_dir = output / "audio"

    audio_srcs: dict[tuple[int, int], str] = {}
    copied: list[str] = []
    used_names: set[str] = set()
    for i, section in enumerate(manifest.sections):
        anchor = _ascii_slug(section.id or f"section-{i + 1}", f"section-{i + 1}")
        for j, track in enumerate(section.audio):
            if track.url:
                audio_srcs[(i, j)] = track.url
                continue
            assert track.file is not None
            source_file = Path(track.file)
            if not source_file.is_absolute():
                source_file = source / source_file
            if not source_file.is_file():
                raise FileNotFoundError(f"audio file not found: {source_file}")
            suffix = source_file.suffix.lower() or ".bin"
            base = f"{anchor}-{j + 1}-{_ascii_slug(track.label, 'audio')}"
            name = f"{base}{suffix}"
            n = 2
            while name in used_names:
                name = f"{base}-{n}{suffix}"
                n += 1
            used_names.add(name)
            audio_dir.mkdir(parents=True, exist_ok=True)
            dest = audio_dir / name
            shutil.copy2(source_file, dest)
            relative = dest.relative_to(output).as_posix()
            audio_srcs[(i, j)] = relative
            copied.append(relative)

    artwork_src = _copy_artwork(manifest, source, output)
    html = render_site_html(manifest, audio_srcs, artwork_src=artwork_src)
    index_path.write_text(html, encoding="utf-8")
    return SiteBuildResult(
        site_dir=output.resolve(),
        index=index_path.resolve(),
        audio_files=copied,
        sections=len(manifest.sections),
    )


__all__ = [
    "AudioTrack",
    "CompareRegion",
    "Credit",
    "LyricLine",
    "LyricWord",
    "ProductionNote",
    "SiteBuildResult",
    "SiteManifest",
    "SiteSection",
    "SocialLink",
    "add_section_audio",
    "build_site",
    "load_site_manifest",
    "save_site_manifest",
]
