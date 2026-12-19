"""Site manifests and static showcase builder powered by the bundled web template."""

from __future__ import annotations

import shutil
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .template import render_site_html


class AudioTrack(BaseModel):
    """One playable audio item inside a site section."""

    model_config = ConfigDict(extra="forbid")

    label: str = "Audio"
    file: str | None = None
    url: str | None = None
    note: str | None = None
    kind: str = "beat"

    @model_validator(mode="after")
    def _one_source(self) -> AudioTrack:
        if bool(self.file) == bool(self.url):
            raise ValueError("audio item needs exactly one of 'file' or 'url'")
        return self


class SiteSection(BaseModel):
    """One card/section in a showcase site, e.g. a song version."""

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


class SiteManifest(BaseModel):
    """YAML/JSON manifest describing a music showcase site."""

    model_config = ConfigDict(extra="forbid")

    title: str
    eyebrow: str | None = None
    subtitle: str | None = None
    meta: list[str] = Field(default_factory=list)
    footer: str | None = None
    lang: str = "vi"
    sections: list[SiteSection] = Field(min_length=1)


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


def _ascii_slug(value: str, fallback: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii").lower()
    cleaned = "".join(ch if ch.isalnum() else "-" for ch in ascii_text)
    cleaned = "-".join(part for part in cleaned.split("-") if part)
    return cleaned or fallback


def build_site(
    manifest: SiteManifest,
    *,
    source_dir: str | Path = ".",
    out_dir: str | Path,
    force: bool = False,
) -> SiteBuildResult:
    """Build a self-contained static music showcase site using the bundled template."""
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

    html = render_site_html(manifest, audio_srcs)
    index_path.write_text(html, encoding="utf-8")
    return SiteBuildResult(
        site_dir=output.resolve(),
        index=index_path.resolve(),
        audio_files=copied,
        sections=len(manifest.sections),
    )


__all__ = [
    "AudioTrack",
    "SiteBuildResult",
    "SiteManifest",
    "SiteSection",
    "build_site",
    "load_site_manifest",
]
