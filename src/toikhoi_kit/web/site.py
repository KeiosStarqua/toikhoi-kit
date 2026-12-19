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


def _ascii_slug(value: str, fallback: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii").lower()
    cleaned = "".join(ch if ch.isalnum() else "-" for ch in ascii_text)
    cleaned = "-".join(part for part in cleaned.split("-") if part)
    return cleaned or fallback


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


class ReleaseManifest(BaseModel):
    """One release (song) with its metadata, credits, lyrics and version sections."""

    model_config = ConfigDict(extra="forbid")

    title: str
    artist: str = "ToiKhoi"
    release_id: str | None = None
    artwork: str | None = None
    accent: str | None = None
    subtitle: str | None = None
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
    sections: list[SiteSection] = Field(default_factory=list)


class SiteManifest(ReleaseManifest):
    """YAML/JSON manifest: a single release or a multi-release site.

    A legacy manifest keeps release fields + top-level ``sections``. A multi-release
    manifest has top-level site fields plus a ``releases`` list.
    """

    eyebrow: str | None = None
    meta: list[str] = Field(default_factory=list)
    footer: str | None = None
    lang: str = "vi"
    brand: str | None = None
    brand_mark: str | None = None
    about: str | None = None
    about_note: str | None = None
    highlights: list[str] = Field(default_factory=list)
    custom_css: str | None = None
    releases: list[ReleaseManifest] = Field(default_factory=list)

    @model_validator(mode="after")
    def _has_releases(self) -> SiteManifest:
        if self.sections and self.releases:
            raise ValueError("manifest cannot define both top-level 'sections' and 'releases'")
        if not self.sections and not self.releases:
            raise ValueError("manifest needs 'sections' or 'releases'")
        seen: set[str] = set()
        for release in self.releases:
            ident = release_identifier(release)
            if ident in seen:
                raise ValueError(f"duplicate release id: {ident}")
            seen.add(ident)
        return self


def release_identifier(release: ReleaseManifest) -> str:
    """Return the URL-safe release id derived from release_id or title."""
    return _ascii_slug(release.release_id or release.title, "release")


def site_releases(manifest: SiteManifest) -> list[ReleaseManifest]:
    """Return all releases; legacy single-release manifests become a one-item list."""
    if manifest.releases:
        return list(manifest.releases)
    payload = manifest.model_dump(include=set(ReleaseManifest.model_fields.keys()))
    return [ReleaseManifest.model_validate(payload)]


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


def _version_anchor(section: SiteSection, index: int) -> str:
    return _ascii_slug(section.id or f"v{index + 1}", f"section-{index + 1}")


def _update_sections(
    sections: list[SiteSection],
    *,
    section_id: str,
    tracks: list[AudioTrack],
    title: str | None = None,
    subtitle: str | None = None,
    description: str | None = None,
    badge: str | None = None,
) -> list[SiteSection]:
    for index, section in enumerate(sections):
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
            return [new_section if i == index else item for i, item in enumerate(sections)]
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
    return [*sections, created]


def add_section_audio(
    manifest: SiteManifest,
    *,
    release_id: str | None = None,
    section_id: str,
    tracks: list[AudioTrack],
    title: str | None = None,
    subtitle: str | None = None,
    description: str | None = None,
    badge: str | None = None,
) -> SiteManifest:
    """Append tracks to a version section, creating the section if its id is new."""
    if not tracks:
        raise ValueError("at least one audio track is required")
    if manifest.releases:
        if release_id is None:
            if len(manifest.releases) != 1:
                raise ValueError("manifest has multiple releases; pass release_id")
            target_index = 0
        else:
            wanted = _ascii_slug(release_id, release_id)
            target_index = next(
                (
                    i
                    for i, release in enumerate(manifest.releases)
                    if release_identifier(release) == wanted or release.release_id == release_id
                ),
                -1,
            )
            if target_index < 0:
                raise ValueError(f"release not found: {release_id}")
        target = manifest.releases[target_index]
        updated = target.model_copy(
            update={
                "sections": _update_sections(
                    target.sections,
                    section_id=section_id,
                    tracks=tracks,
                    title=title,
                    subtitle=subtitle,
                    description=description,
                    badge=badge,
                )
            }
        )
        releases = list(manifest.releases)
        releases[target_index] = updated
        return manifest.model_copy(update={"releases": releases})

    sections = _update_sections(
        manifest.sections,
        section_id=section_id,
        tracks=tracks,
        title=title,
        subtitle=subtitle,
        description=description,
        badge=badge,
    )
    return manifest.model_copy(update={"sections": sections})


def add_release(
    manifest: SiteManifest,
    *,
    release_id: str,
    title: str,
    artist: str | None = None,
    **fields: Any,
) -> SiteManifest:
    """Register a new song/release; converts a legacy single-release manifest to multi-release."""
    allowed = {
        "artwork",
        "accent",
        "subtitle",
        "release_type",
        "year",
        "release_date",
        "bpm",
        "key",
        "duration",
        "story",
        "credits",
        "lyrics",
        "notes",
        "links",
        "regions",
    }
    unknown = sorted(set(fields) - allowed)
    if unknown:
        raise ValueError(f"unknown release field(s): {', '.join(unknown)}")
    payload = {key: value for key, value in fields.items() if value is not None}
    new_release = ReleaseManifest(
        release_id=release_id,
        title=title,
        artist=artist or "ToiKhoi",
        **payload,
    )
    if manifest.releases:
        new_ident = release_identifier(new_release)
        if any(release_identifier(release) == new_ident for release in manifest.releases):
            raise ValueError(f"release already exists: {new_ident}")
        return manifest.model_copy(update={"releases": [*manifest.releases, new_release]})
    existing = site_releases(manifest)[0]
    if release_identifier(existing) == release_identifier(new_release):
        raise ValueError(f"release already exists: {release_identifier(new_release)}")
    return SiteManifest(
        title=manifest.title,
        artist=manifest.artist,
        accent=manifest.accent,
        eyebrow=manifest.eyebrow,
        subtitle=manifest.subtitle,
        meta=manifest.meta,
        footer=manifest.footer,
        lang=manifest.lang,
        brand=manifest.brand,
        brand_mark=manifest.brand_mark,
        about=manifest.about,
        about_note=manifest.about_note,
        highlights=manifest.highlights,
        custom_css=manifest.custom_css,
        releases=[existing, new_release],
        sections=[],
    )


_SITE_FIELDS = frozenset(
    {
        "brand",
        "brand_mark",
        "eyebrow",
        "subtitle",
        "about",
        "about_note",
        "highlights",
        "accent",
        "footer",
        "lang",
        "custom_css",
    }
)


def update_site(manifest: SiteManifest, changes: dict[str, Any]) -> SiteManifest:
    """Update site-level branding/template settings (None clears optional fields)."""
    unknown = sorted(set(changes) - _SITE_FIELDS)
    if unknown:
        raise ValueError(f"unknown site field(s): {', '.join(unknown)}")
    if not changes:
        raise ValueError("no site fields to update")
    merged = {**manifest.model_dump(), **changes}
    return SiteManifest.model_validate(merged)


def add_version(
    manifest: SiteManifest,
    *,
    release_id: str,
    version: SiteSection,
    featured: bool = False,
) -> SiteManifest:
    """Register a new version section under an existing release."""
    wanted = _ascii_slug(release_id, release_id)
    version_anchor = _ascii_slug(version.id or version.title, _ascii_slug(version.title, "version"))

    def add_to(sections: list[SiteSection]) -> list[SiteSection]:
        for index, section in enumerate(sections):
            if _version_anchor(section, index) == version_anchor:
                raise ValueError(f"version already exists: {version_anchor}")
        new_version = version
        if featured:
            sections = [section.model_copy(update={"featured": False}) for section in sections]
            new_version = version.model_copy(update={"featured": True})
        return [*sections, new_version]

    if manifest.releases:
        targets = [
            (index, release)
            for index, release in enumerate(manifest.releases)
            if release_identifier(release) == wanted or release.release_id == release_id
        ]
        if not targets:
            raise ValueError(f"release not found: {release_id}")
        index, target = targets[0]
        releases = list(manifest.releases)
        releases[index] = target.model_copy(update={"sections": add_to(target.sections)})
        return manifest.model_copy(update={"releases": releases})

    existing = site_releases(manifest)[0]
    if release_identifier(existing) != wanted:
        raise ValueError(
            f"release not found: {release_id} (current release is {release_identifier(existing)})"
        )
    return manifest.model_copy(update={"sections": add_to(manifest.sections)})


def _copy_artwork(
    raw: str | None,
    *,
    release_id: str,
    source: Path,
    output: Path,
    multi: bool,
) -> str | None:
    if not raw:
        return None
    value = raw.strip()
    if value.startswith(("http://", "https://", "data:")):
        return value
    artwork_file = Path(value)
    if not artwork_file.is_absolute():
        artwork_file = source / artwork_file
    if not artwork_file.is_file():
        raise FileNotFoundError(f"artwork file not found: {artwork_file}")
    suffix = artwork_file.suffix.lower() or ".img"
    assets_dir = output / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{release_id}-artwork{suffix}" if multi else f"artwork{suffix}"
    dest = assets_dir / filename
    shutil.copy2(artwork_file, dest)
    return dest.relative_to(output).as_posix()


def _read_custom_css(manifest: SiteManifest, source: Path) -> str | None:
    if not manifest.custom_css:
        return None
    css_path = Path(manifest.custom_css)
    if not css_path.is_absolute():
        css_path = source / css_path
    if not css_path.is_file():
        raise FileNotFoundError(f"custom css file not found: {css_path}")
    return css_path.read_text(encoding="utf-8")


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
    custom_css = _read_custom_css(manifest, source)
    audio_dir = output / "audio"

    releases = site_releases(manifest)
    multi = len(releases) > 1
    audio_srcs: dict[tuple[int, int, int], str] = {}
    artwork_srcs: dict[int, str] = {}
    copied: list[str] = []
    used_names: set[str] = set()
    for release_index, release in enumerate(releases):
        release_id = release_identifier(release)
        artwork_src = _copy_artwork(
            release.artwork,
            release_id=release_id,
            source=source,
            output=output,
            multi=multi,
        )
        if artwork_src:
            artwork_srcs[release_index] = artwork_src
        for section_index, section in enumerate(release.sections):
            anchor = _ascii_slug(
                section.id or f"section-{section_index + 1}", f"section-{section_index + 1}"
            )
            prefix = f"{release_id}-" if multi else ""
            for track_index, track in enumerate(section.audio):
                if track.url:
                    audio_srcs[(release_index, section_index, track_index)] = track.url
                    continue
                assert track.file is not None
                source_file = Path(track.file)
                if not source_file.is_absolute():
                    source_file = source / source_file
                if not source_file.is_file():
                    raise FileNotFoundError(f"audio file not found: {source_file}")
                suffix = source_file.suffix.lower() or ".bin"
                base = f"{prefix}{anchor}-{track_index + 1}-{_ascii_slug(track.label, 'audio')}"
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
                audio_srcs[(release_index, section_index, track_index)] = relative
                copied.append(relative)

    html = render_site_html(
        manifest,
        audio_srcs,
        artwork_srcs=artwork_srcs,
        custom_css=custom_css,
    )
    index_path.write_text(html, encoding="utf-8")
    return SiteBuildResult(
        site_dir=output.resolve(),
        index=index_path.resolve(),
        audio_files=copied,
        sections=sum(len(release.sections) for release in releases),
    )


__all__ = [
    "AudioTrack",
    "CompareRegion",
    "Credit",
    "LyricLine",
    "LyricWord",
    "ProductionNote",
    "ReleaseManifest",
    "SiteBuildResult",
    "SiteManifest",
    "SiteSection",
    "SocialLink",
    "add_release",
    "add_section_audio",
    "add_version",
    "build_site",
    "load_site_manifest",
    "release_identifier",
    "save_site_manifest",
    "site_releases",
    "update_site",
]
