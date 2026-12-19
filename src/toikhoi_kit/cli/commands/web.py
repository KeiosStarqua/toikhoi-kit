"""`tk web` commands: build Studio Noir music release sites and publish to here.now."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Annotated, Any

import typer

from ..context import run_command
from ..errors import CLIError, ExitCode, require_path
from ..options import DryRunOption, ForceOption, JsonFlag, OptionalOutput, OutputFormat
from ..output import CommandResult

web_app = typer.Typer(
    no_args_is_help=True,
    help="Studio Noir static music release sites (player, A/B compare, lyrics) and here.now hosting.",
)
release_app = typer.Typer(
    no_args_is_help=True,
    help="Register new songs/releases in a site manifest.",
)
version_app = typer.Typer(
    no_args_is_help=True,
    help="Register new versions under a release.",
)
site_app = typer.Typer(
    no_args_is_help=True,
    help="Customise per-artist site branding, about copy and theme.",
)
web_app.add_typer(release_app, name="release")
web_app.add_typer(version_app, name="version")
web_app.add_typer(site_app, name="site")


def _load_manifest(path: Path) -> Any:
    from ...web.site import load_site_manifest

    try:
        return load_site_manifest(path)
    except ValueError as exc:
        raise CLIError(str(exc), ExitCode.VALIDATION) from exc


def _build_manifest_site(manifest_path: Path, out: Path | None, *, force: bool) -> Any:
    from ...web.site import build_site

    manifest = _load_manifest(manifest_path)
    target = out or (manifest_path.parent / "site")
    return build_site(manifest, source_dir=manifest_path.parent, out_dir=target, force=force)


def _publish_failure(exc: Exception) -> CLIError:
    from ...web.herenow import HereNowError

    if isinstance(exc, HereNowError):
        return CLIError(
            exc.message,
            ExitCode.PROVIDER,
            details={
                "code": exc.code,
                "status": exc.status,
                "retryable": exc.retryable,
                **({"info": exc.details} if exc.details else {}),
            },
        )
    return CLIError(str(exc), ExitCode.PROVIDER)


def web_build_impl(
    manifest_path: Path,
    *,
    out: Path | None = None,
    force: bool = False,
) -> CommandResult:
    """Build a static site from a YAML/JSON manifest into ``out``."""
    require_path(manifest_path, kind="file", label="site manifest")
    result = _build_manifest_site(manifest_path, out, force=force)
    data = {"manifest": str(manifest_path), **result.to_dict()}
    human = [
        f"Built site: {result.index}",
        f"{result.sections} section(s), {len(result.audio_files)} local audio file(s)",
    ]
    return CommandResult(data=data, human=human, artifacts=[str(result.index)])


def _publish_site_dir(
    site_dir: Path,
    *,
    slug: str | None,
    title: str | None,
    description: str | None,
    api_key: str | None,
    base_url: str,
    claim_token: str | None,
    overwrite: bool,
    folder: str | None,
    dry_run: bool,
) -> CommandResult:
    from ...web.herenow import (
        HereNowError,
        collect_site_files,
        publish_site,
        resolve_api_key,
    )

    if dry_run:
        files = collect_site_files(site_dir)
        key, source = resolve_api_key(api_key)
        data: dict[str, Any] = {
            "dry_run": True,
            "site_dir": str(site_dir.resolve()),
            "files": len(files),
            "total_bytes": sum(item.size for item in files),
            "slug": slug,
            "action": "update" if slug else "create",
            "auth_mode": "authenticated" if key else "anonymous",
            "api_key_source": source,
            "base_url": base_url.rstrip("/"),
        }
        human = [
            f"Dry run: publish {len(files)} file(s) to {data['base_url']}",
            f"action: {data['action']}"
            + (f" ({slug})" if slug else "")
            + f", auth: {data['auth_mode']} ({source})",
        ]
        return CommandResult(data=data, human=human)

    try:
        published = publish_site(
            site_dir,
            slug=slug,
            title=title,
            description=description,
            api_key=api_key,
            base_url=base_url,
            claim_token=claim_token,
            overwrite=overwrite,
            folder=folder,
        )
    except HereNowError as exc:
        raise _publish_failure(exc) from exc

    payload = published.to_dict()
    human = [
        published.site_url,
        (
            f"{published.files} file(s), action: {published.action}, "
            f"{published.auth_mode} ({published.persistence})"
        ),
    ]
    if published.primary_url and published.primary_url != published.site_url:
        human.append(f"primary: {published.primary_url}")
    if published.account_url:
        human.append(f"workspace: {published.account_url}")
    if published.auth_mode == "anonymous":
        human.append("expires in 24 hours")
        if published.claim_url:
            human.append(f"claim URL: {published.claim_url}")
    for warning in published.warnings:
        human.append(f"warning: {warning}")
    return CommandResult(data=payload, human=human, warnings=published.warnings)


def web_publish_impl(
    target: Path,
    *,
    out: Path | None = None,
    slug: str | None = None,
    title: str | None = None,
    description: str | None = None,
    api_key: str | None = None,
    base_url: str = "https://here.now",
    claim_token: str | None = None,
    overwrite: bool = False,
    folder: str | None = None,
    dry_run: bool = False,
) -> CommandResult:
    """Publish a built site directory, or build+publish a YAML/JSON manifest."""
    require_path(target, kind="any")
    if target.is_file():
        built = _build_manifest_site(target, out, force=True)
        site_dir = built.site_dir
        extra_dir = str(site_dir)
    elif target.is_dir():
        site_dir = target.resolve()
        extra_dir = ""
    else:
        raise CLIError(f"not a file or directory: {target}", ExitCode.NOT_FOUND)
    result = _publish_site_dir(
        site_dir,
        slug=slug,
        title=title,
        description=description,
        api_key=api_key,
        base_url=base_url,
        claim_token=claim_token,
        overwrite=overwrite,
        folder=folder,
        dry_run=dry_run,
    )
    if extra_dir:
        result.data["site_dir"] = extra_dir
    return result


def _parse_audio_spec(spec: str, manifest_dir: Path) -> Any:
    from ...web.site import AudioTrack

    if "=" not in spec:
        raise CLIError(
            f"audio spec must be 'LABEL=PATH' or 'KIND:LABEL=PATH': {spec}",
            ExitCode.VALIDATION,
        )
    left, raw_path = spec.split("=", 1)
    kind = "beat"
    label = left
    if ":" in left:
        kind, label = left.split(":", 1)
    label = label.strip()
    kind = kind.strip() or "beat"
    if not label or not raw_path.strip():
        raise CLIError(f"invalid audio spec: {spec}", ExitCode.VALIDATION)
    path = Path(raw_path).expanduser().resolve()
    if not path.is_file():
        raise CLIError(f"audio file not found: {path}", ExitCode.NOT_FOUND)
    relative = os.path.relpath(path, manifest_dir.resolve())
    return AudioTrack(
        label=label,
        kind=kind,
        file=Path(relative).as_posix(),
    )


def _infer_published_slug(site_dir: Path) -> str | None:
    state_path = site_dir / ".herenow" / "state.json"
    if not state_path.is_file():
        return None
    try:
        payload = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    publishes = payload.get("publishes") if isinstance(payload, dict) else None
    if isinstance(publishes, dict) and len(publishes) == 1:
        return next(iter(publishes))
    return None


def web_add_audio_impl(
    manifest_path: Path,
    *,
    section_id: str,
    release_id: str | None = None,
    audio: list[str],
    title: str | None = None,
    subtitle: str | None = None,
    description: str | None = None,
    badge: str | None = None,
    out: Path | None = None,
    slug: str | None = None,
    api_key: str | None = None,
    base_url: str = "https://here.now",
    claim_token: str | None = None,
    overwrite: bool = False,
    folder: str | None = None,
    dry_run: bool = False,
) -> CommandResult:
    """Register new audio in a manifest section, rebuild and republish incrementally."""
    from ...web.site import add_section_audio, build_site, save_site_manifest

    require_path(manifest_path, kind="file", label="site manifest")
    manifest = _load_manifest(manifest_path)
    manifest_dir = manifest_path.parent
    tracks = [_parse_audio_spec(spec, manifest_dir) for spec in audio]
    try:
        updated = add_section_audio(
            manifest,
            release_id=release_id,
            section_id=section_id,
            tracks=tracks,
            title=title,
            subtitle=subtitle,
            description=description,
            badge=badge,
        )
    except ValueError as exc:
        raise CLIError(str(exc), ExitCode.VALIDATION) from exc

    site_dir = out or (manifest_dir / "site")
    resolved_slug = slug or _infer_published_slug(site_dir)
    data: dict[str, Any] = {
        "manifest": str(manifest_path.resolve()),
        "site_dir": str(site_dir.resolve()),
        "section_id": section_id,
        "release_id": release_id,
        "slug": resolved_slug,
        "tracks": [track.model_dump(exclude_none=True) for track in tracks],
    }
    if dry_run:
        data["dry_run"] = True
        return CommandResult(
            data=data,
            human=[
                f"Dry run: add {len(tracks)} track(s) to section '{section_id}'",
                f"site: {site_dir}",
                f"slug: {resolved_slug or '(new site)'}",
            ],
        )

    save_site_manifest(updated, manifest_path)
    built = build_site(updated, source_dir=manifest_dir, out_dir=site_dir, force=True)
    data["sections"] = built.sections
    data["audio_files"] = list(built.audio_files)
    result = _publish_site_dir(
        site_dir,
        slug=resolved_slug,
        title=title,
        description=description,
        api_key=api_key,
        base_url=base_url,
        claim_token=claim_token,
        overwrite=overwrite,
        folder=folder,
        dry_run=False,
    )
    result.data = {**data, **result.data}
    result.human = [
        f"Added {len(tracks)} track(s) to section '{section_id}'",
        *result.human,
    ]
    return result


@web_app.command("build")
def web_build(
    manifest: Annotated[Path, typer.Argument(help="YAML/JSON site manifest.")],
    out: OptionalOutput = None,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Build a Studio Noir static music release site with the bundled template."""
    run_command(
        "web build",
        lambda: web_build_impl(manifest, out=out, force=force),
        fmt=fmt,
        as_json=as_json,
    )


@web_app.command("publish")
def web_publish(
    target: Annotated[
        Path, typer.Argument(help="Built site directory, or a YAML/JSON site manifest.")
    ],
    out: OptionalOutput = None,
    slug: Annotated[
        str | None, typer.Option("--slug", help="Update an existing here.now Site slug.")
    ] = None,
    title: Annotated[str | None, typer.Option("--title", help="Viewer title.")] = None,
    description: Annotated[
        str | None, typer.Option("--description", help="Viewer description.")
    ] = None,
    api_key: Annotated[
        str | None, typer.Option("--api-key", help="here.now API key override.")
    ] = None,
    base_url: Annotated[
        str, typer.Option("--base-url", help="here.now API base URL.")
    ] = "https://here.now",
    claim_token: Annotated[
        str | None,
        typer.Option("--claim-token", help="Claim token for an anonymous Site update."),
    ] = None,
    overwrite: Annotated[
        bool, typer.Option("--overwrite", help="Replace the live Site without stale-base check.")
    ] = False,
    folder: Annotated[
        str | None, typer.Option("--folder", help="Dashboard folder name or id.")
    ] = None,
    dry_run: DryRunOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Build (if given a manifest) and publish a site to here.now."""
    run_command(
        "web publish",
        lambda: web_publish_impl(
            target,
            out=out,
            slug=slug,
            title=title,
            description=description,
            api_key=api_key,
            base_url=base_url,
            claim_token=claim_token,
            overwrite=overwrite,
            folder=folder,
            dry_run=dry_run,
        ),
        fmt=fmt,
        as_json=as_json,
    )


@web_app.command("add-audio")
def web_add_audio(
    manifest: Annotated[Path, typer.Argument(help="YAML/JSON site manifest.")],
    section_id: Annotated[
        str, typer.Option("--section-id", help="Section/version id to add audio to or create.")
    ],
    audio: Annotated[
        list[str],
        typer.Option(
            "--audio",
            help="Track spec 'LABEL=PATH' or 'KIND:LABEL=PATH' (relative to current directory).",
        ),
    ],
    release_id: Annotated[
        str | None,
        typer.Option("--release-id", help="Target release id for multi-release manifests."),
    ] = None,
    title: Annotated[
        str | None, typer.Option("--title", help="Title for a new section (or rename).")
    ] = None,
    subtitle: Annotated[str | None, typer.Option("--subtitle", help="Section subtitle.")] = None,
    description: Annotated[
        str | None, typer.Option("--description", help="Section description.")
    ] = None,
    badge: Annotated[str | None, typer.Option("--badge", help="Section badge.")] = None,
    out: OptionalOutput = None,
    slug: Annotated[
        str | None,
        typer.Option("--slug", help="Existing here.now slug (inferred from state if one publish)."),
    ] = None,
    api_key: Annotated[
        str | None, typer.Option("--api-key", help="here.now API key override.")
    ] = None,
    base_url: Annotated[
        str, typer.Option("--base-url", help="here.now API base URL.")
    ] = "https://here.now",
    claim_token: Annotated[
        str | None, typer.Option("--claim-token", help="Claim token for an anonymous Site.")
    ] = None,
    overwrite: Annotated[
        bool, typer.Option("--overwrite", help="Replace the live Site without stale-base check.")
    ] = False,
    folder: Annotated[
        str | None, typer.Option("--folder", help="Dashboard folder name or id.")
    ] = None,
    dry_run: DryRunOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Register audio track(s) in a manifest section, rebuild and update the here.now site."""
    run_command(
        "web add-audio",
        lambda: web_add_audio_impl(
            manifest,
            section_id=section_id,
            release_id=release_id,
            audio=audio,
            title=title,
            subtitle=subtitle,
            description=description,
            badge=badge,
            out=out,
            slug=slug,
            api_key=api_key,
            base_url=base_url,
            claim_token=claim_token,
            overwrite=overwrite,
            folder=folder,
            dry_run=dry_run,
        ),
        fmt=fmt,
        as_json=as_json,
    )


def _manifest_asset_path(raw: str, manifest_dir: Path) -> str:
    path = Path(raw).expanduser().resolve()
    if not path.is_file():
        raise CLIError(f"file not found: {path}", ExitCode.NOT_FOUND)
    return Path(os.path.relpath(path, manifest_dir.resolve())).as_posix()


def _parse_pair_spec(spec: str, separator: str, field: str) -> tuple[str, str]:
    if separator not in spec:
        raise CLIError(
            f"invalid {field} spec (expected 'A{separator}B'): {spec}", ExitCode.VALIDATION
        )
    left, right = spec.split(separator, 1)
    if not left.strip() or not right.strip():
        raise CLIError(f"invalid {field} spec: {spec}", ExitCode.VALIDATION)
    return left.strip(), right.strip()


def _rebuild_edited_site(manifest: Any, manifest_path: Path, out: Path | None) -> Any | None:
    from ...web.site import build_site

    site_dir = out or (manifest_path.parent / "site")
    if out is None and not (site_dir / "index.html").is_file():
        return None
    return build_site(manifest, source_dir=manifest_path.parent, out_dir=site_dir, force=True)


def _append_build_result(data: dict[str, Any], built: Any | None) -> None:
    data["rebuilt"] = built is not None
    if built is not None:
        data["site_dir"] = str(built.site_dir)
        data["index"] = str(built.index)
        data["sections"] = built.sections
        data["audio_files"] = list(built.audio_files)


def web_release_add_impl(
    manifest_path: Path,
    *,
    release_id: str,
    title: str,
    artist: str | None = None,
    release_type: str | None = None,
    year: str | None = None,
    release_date: str | None = None,
    bpm: int | None = None,
    key: str | None = None,
    duration: str | None = None,
    subtitle: str | None = None,
    story: str | None = None,
    artwork: str | None = None,
    accent: str | None = None,
    credits: list[str] | None = None,
    links: list[str] | None = None,
    out: Path | None = None,
    dry_run: bool = False,
) -> CommandResult:
    """Register a new release/song in a manifest, optionally rebuilding an existing site."""
    from ...web.site import add_release, save_site_manifest

    require_path(manifest_path, kind="file", label="site manifest")
    if not release_id.strip():
        raise CLIError("release id cannot be empty", ExitCode.VALIDATION)
    manifest = _load_manifest(manifest_path)
    fields: dict[str, Any] = {
        "release_type": release_type,
        "year": year,
        "release_date": release_date,
        "bpm": bpm,
        "key": key,
        "duration": duration,
        "subtitle": subtitle,
        "story": story,
        "artwork": _manifest_asset_path(artwork, manifest_path.parent) if artwork else None,
        "accent": accent,
    }
    if credits:
        fields["credits"] = [
            {"role": role, "name": name}
            for role, name in (_parse_pair_spec(spec, "=", "credit") for spec in credits)
        ]
    if links:
        fields["links"] = [
            {"label": label, "url": url}
            for label, url in (_parse_pair_spec(spec, "=", "link") for spec in links)
        ]
    try:
        updated = add_release(
            manifest,
            release_id=release_id,
            title=title,
            artist=artist,
            **{key_name: value for key_name, value in fields.items() if value is not None},
        )
    except ValueError as exc:
        raise CLIError(str(exc), ExitCode.VALIDATION) from exc

    data: dict[str, Any] = {
        "manifest": str(manifest_path.resolve()),
        "release_id": release_id,
        "title": title,
        "releases": len(updated.releases),
    }
    if dry_run:
        data["dry_run"] = True
        return CommandResult(
            data=data,
            human=[
                f"Dry run: add release '{release_id}': {title}",
                f"manifest: {manifest_path}",
                "manifest not modified",
            ],
        )
    save_site_manifest(updated, manifest_path)
    built = _rebuild_edited_site(updated, manifest_path, out)
    _append_build_result(data, built)
    human = [
        f"Added release '{release_id}': {title}",
        f"Built site: {built.index}" if built else "Manifest saved (run `tk web build` to render)",
    ]
    return CommandResult(data=data, human=human, artifacts=[str(built.index)] if built else [])


def web_version_add_impl(
    manifest_path: Path,
    *,
    release_id: str,
    version_id: str,
    title: str,
    audio: list[str] | None = None,
    subtitle: str | None = None,
    description: str | None = None,
    badge: str | None = None,
    featured: bool = False,
    chips: list[str] | None = None,
    changelog: list[str] | None = None,
    loudness_lufs: float | None = None,
    released: str | None = None,
    duration: str | None = None,
    out: Path | None = None,
    dry_run: bool = False,
) -> CommandResult:
    """Register a new version under a release, optionally rebuilding an existing site."""
    from ...web.site import SiteSection, add_version, save_site_manifest

    require_path(manifest_path, kind="file", label="site manifest")
    if not version_id.strip():
        raise CLIError("version id cannot be empty", ExitCode.VALIDATION)
    manifest = _load_manifest(manifest_path)
    tracks = [_parse_audio_spec(spec, manifest_path.parent) for spec in (audio or [])]
    version = SiteSection(
        id=version_id,
        title=title,
        subtitle=subtitle,
        description=description,
        badge=badge,
        featured=featured,
        chips=list(chips or []),
        audio=tracks,
        changelog=list(changelog or []),
        loudness_lufs=loudness_lufs,
        released=released,
        duration=duration,
    )
    try:
        updated = add_version(manifest, release_id=release_id, version=version, featured=featured)
    except ValueError as exc:
        raise CLIError(str(exc), ExitCode.VALIDATION) from exc

    data: dict[str, Any] = {
        "manifest": str(manifest_path.resolve()),
        "release_id": release_id,
        "version_id": version_id,
        "title": title,
        "tracks": [track.model_dump(exclude_none=True) for track in tracks],
    }
    if dry_run:
        data["dry_run"] = True
        return CommandResult(
            data=data,
            human=[
                f"Dry run: add version '{version_id}' to '{release_id}': {title}",
                f"tracks: {len(tracks)}, featured: {'yes' if featured else 'no'}",
                "manifest not modified",
            ],
        )
    save_site_manifest(updated, manifest_path)
    built = _rebuild_edited_site(updated, manifest_path, out)
    _append_build_result(data, built)
    human = [
        f"Added version '{version_id}' to release '{release_id}': {title}",
        f"Built site: {built.index}" if built else "Manifest saved (run `tk web build` to render)",
    ]
    return CommandResult(data=data, human=human, artifacts=[str(built.index)] if built else [])


def web_site_set_impl(
    manifest_path: Path,
    *,
    brand: str | None = None,
    brand_mark: str | None = None,
    eyebrow: str | None = None,
    subtitle: str | None = None,
    about: str | None = None,
    about_note: str | None = None,
    highlights: list[str] | None = None,
    accent: str | None = None,
    footer: str | None = None,
    lang: str | None = None,
    css: str | None = None,
    out: Path | None = None,
    dry_run: bool = False,
) -> CommandResult:
    """Update site-level branding/template settings; optionally rebuild an existing site."""
    from ...web.site import save_site_manifest, update_site

    require_path(manifest_path, kind="file", label="site manifest")
    manifest = _load_manifest(manifest_path)
    changes: dict[str, Any] = {}
    for key, value in (
        ("brand", brand),
        ("brand_mark", brand_mark),
        ("eyebrow", eyebrow),
        ("subtitle", subtitle),
        ("about", about),
        ("about_note", about_note),
        ("accent", accent),
        ("footer", footer),
    ):
        if value is not None:
            changes[key] = value.strip() or None
    if highlights is not None:
        changes["highlights"] = [item.strip() for item in highlights if item.strip()]
    if lang is not None:
        if not lang.strip():
            raise CLIError("--lang cannot be empty", ExitCode.VALIDATION)
        changes["lang"] = lang.strip()
    if css is not None:
        changes["custom_css"] = (
            _manifest_asset_path(css, manifest_path.parent) if css.strip() else None
        )
    try:
        updated = update_site(manifest, changes)
    except ValueError as exc:
        raise CLIError(str(exc), ExitCode.VALIDATION) from exc

    data: dict[str, Any] = {
        "manifest": str(manifest_path.resolve()),
        "changes": changes,
    }
    summary = ", ".join(f"{key}={value!r}" for key, value in changes.items())
    if dry_run:
        data["dry_run"] = True
        return CommandResult(
            data=data,
            human=[
                f"Dry run: update site settings ({summary})",
                f"manifest: {manifest_path}",
                "manifest not modified",
            ],
        )
    save_site_manifest(updated, manifest_path)
    built = _rebuild_edited_site(updated, manifest_path, out)
    _append_build_result(data, built)
    human = [
        f"Updated site settings ({summary})",
        f"Built site: {built.index}" if built else "Manifest saved (run `tk web build` to render)",
    ]
    return CommandResult(data=data, human=human, artifacts=[str(built.index)] if built else [])


@release_app.command("add")
def web_release_add(
    manifest: Annotated[Path, typer.Argument(help="YAML/JSON site manifest.")],
    release_id: Annotated[str, typer.Argument(help="Release slug/id, e.g. kham-pha.")],
    title: Annotated[str, typer.Option("--title", help="Release title.")],
    artist: Annotated[str | None, typer.Option("--artist", help="Release artist.")] = None,
    release_type: Annotated[
        str | None, typer.Option("--type", help="Release type (Single, EP, Album).")
    ] = None,
    year: Annotated[str | None, typer.Option("--year", help="Release year.")] = None,
    release_date: Annotated[
        str | None, typer.Option("--release-date", help="Release date label.")
    ] = None,
    bpm: Annotated[int | None, typer.Option("--bpm", help="Tempo in BPM.")] = None,
    key: Annotated[str | None, typer.Option("--key", help="Musical key.")] = None,
    duration: Annotated[str | None, typer.Option("--duration", help="Runtime label.")] = None,
    subtitle: Annotated[
        str | None, typer.Option("--subtitle", help="Short tagline / description.")
    ] = None,
    story: Annotated[str | None, typer.Option("--story", help="Long release story.")] = None,
    artwork: Annotated[
        str | None, typer.Option("--artwork", help="Local artwork file or URL.")
    ] = None,
    accent: Annotated[str | None, typer.Option("--accent", help="Fallback accent color.")] = None,
    credits: Annotated[
        list[str] | None,
        typer.Option("--credit", help="Credit spec 'Role=Name' (repeatable)."),
    ] = None,
    links: Annotated[
        list[str] | None,
        typer.Option("--link", help="Link spec 'Label=URL' (repeatable)."),
    ] = None,
    out: OptionalOutput = None,
    dry_run: DryRunOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Register a new song/release in a manifest (rebuilds existing site/ automatically)."""
    run_command(
        "web release add",
        lambda: web_release_add_impl(
            manifest,
            release_id=release_id,
            title=title,
            artist=artist,
            release_type=release_type,
            year=year,
            release_date=release_date,
            bpm=bpm,
            key=key,
            duration=duration,
            subtitle=subtitle,
            story=story,
            artwork=artwork,
            accent=accent,
            credits=credits,
            links=links,
            out=out,
            dry_run=dry_run,
        ),
        fmt=fmt,
        as_json=as_json,
    )


@site_app.command("set")
def web_site_set(
    manifest: Annotated[Path, typer.Argument(help="YAML/JSON site manifest.")],
    brand: Annotated[
        str | None, typer.Option("--brand", help="Brand/artist name in the header ('' clears).")
    ] = None,
    brand_mark: Annotated[
        str | None,
        typer.Option("--brand-mark", help="Logo badge text, e.g. initials ('' clears)."),
    ] = None,
    eyebrow: Annotated[
        str | None, typer.Option("--eyebrow", help="Brand tagline under the name ('' clears).")
    ] = None,
    subtitle: Annotated[
        str | None,
        typer.Option("--subtitle", help="About-page tagline ('' clears)."),
    ] = None,
    about: Annotated[
        str | None,
        typer.Option("--about", help="About-page artist bio paragraph ('' clears)."),
    ] = None,
    about_note: Annotated[
        str | None,
        typer.Option("--about-note", help="About-page secondary paragraph ('' clears)."),
    ] = None,
    highlights: Annotated[
        list[str] | None,
        typer.Option(
            "--highlight",
            help="About-page feature chip (repeatable; empty list clears).",
        ),
    ] = None,
    accent: Annotated[
        str | None,
        typer.Option("--accent", help="Default accent colour hex ('' clears)."),
    ] = None,
    footer: Annotated[
        str | None,
        typer.Option("--footer", help="Sidebar footer text ('' clears)."),
    ] = None,
    lang: Annotated[
        str | None, typer.Option("--lang", help="HTML language code, e.g. vi or en.")
    ] = None,
    css: Annotated[
        str | None,
        typer.Option("--css", help="Custom CSS file for full theme overrides ('' clears)."),
    ] = None,
    out: OptionalOutput = None,
    dry_run: DryRunOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Set per-artist branding, about copy, accent/lang or custom CSS on a manifest."""
    run_command(
        "web site set",
        lambda: web_site_set_impl(
            manifest,
            brand=brand,
            brand_mark=brand_mark,
            eyebrow=eyebrow,
            subtitle=subtitle,
            about=about,
            about_note=about_note,
            highlights=highlights,
            accent=accent,
            footer=footer,
            lang=lang,
            css=css,
            out=out,
            dry_run=dry_run,
        ),
        fmt=fmt,
        as_json=as_json,
    )


@version_app.command("add")
def web_version_add(
    manifest: Annotated[Path, typer.Argument(help="YAML/JSON site manifest.")],
    release_id: Annotated[str, typer.Argument(help="Release slug/id, e.g. kham-pha.")],
    version_id: Annotated[str, typer.Argument(help="Version id, e.g. v7.")],
    title: Annotated[str, typer.Option("--title", help="Version title.")],
    audio: Annotated[
        list[str] | None,
        typer.Option(
            "--audio",
            help="Track spec 'LABEL=PATH' or 'KIND:LABEL=PATH' (relative to CWD; repeatable).",
        ),
    ] = None,
    subtitle: Annotated[str | None, typer.Option("--subtitle", help="Version subtitle.")] = None,
    description: Annotated[
        str | None, typer.Option("--description", help="Version description.")
    ] = None,
    badge: Annotated[str | None, typer.Option("--badge", help="Version badge.")] = None,
    featured: Annotated[
        bool, typer.Option("--featured", help="Mark as the current/featured version.")
    ] = False,
    chips: Annotated[
        list[str] | None, typer.Option("--chip", help="Metadata chip (repeatable).")
    ] = None,
    changelog: Annotated[
        list[str] | None,
        typer.Option("--changelog", help="Changelog bullet for A/B compare (repeatable)."),
    ] = None,
    loudness_lufs: Annotated[
        float | None, typer.Option("--loudness-lufs", help="Integrated loudness in LUFS.")
    ] = None,
    released: Annotated[str | None, typer.Option("--released", help="Release date label.")] = None,
    duration: Annotated[
        str | None, typer.Option("--duration", help="Version duration label.")
    ] = None,
    out: OptionalOutput = None,
    dry_run: DryRunOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Register a new version/alternate mix under a release (optionally with audio)."""
    run_command(
        "web version add",
        lambda: web_version_add_impl(
            manifest,
            release_id=release_id,
            version_id=version_id,
            title=title,
            audio=audio,
            subtitle=subtitle,
            description=description,
            badge=badge,
            featured=featured,
            chips=chips,
            changelog=changelog,
            loudness_lufs=loudness_lufs,
            released=released,
            duration=duration,
            out=out,
            dry_run=dry_run,
        ),
        fmt=fmt,
        as_json=as_json,
    )


def web_list_impl(
    *,
    api_key: str | None = None,
    base_url: str = "https://here.now",
    account: str | None = None,
    scope_all: bool = False,
    folder: str | None = None,
    limit: int = 100,
) -> CommandResult:
    """List here.now Sites in the authenticated account (personal or workspace)."""
    from ...web.herenow import HereNowError, list_sites

    try:
        listed = list_sites(
            api_key=api_key,
            base_url=base_url,
            account=account,
            scope_all=scope_all,
            folder=folder,
            limit=limit,
            all_pages=True,
        )
    except HereNowError as exc:
        raise _publish_failure(exc) from exc
    except ValueError as exc:
        raise CLIError(str(exc), ExitCode.VALIDATION) from exc

    payload = listed.to_dict()
    human: list[str] = []
    if not listed.sites:
        human.append(f"0 site(s) on {listed.base_url} ({listed.auth_mode})")
    else:
        human.append(f"{len(listed.sites)} site(s) on {listed.base_url} ({listed.auth_mode})")
        for site in listed.sites:
            folder_label = f" [{site.folder_name}]" if site.folder_name else ""
            name_label = f" — {site.display_name}" if site.display_name else ""
            shown_url = site.primary_url or site.site_url
            human.append(f"{shown_url}{name_label}{folder_label}")
            if site.primary_url and site.primary_url != site.site_url:
                human.append(f"  here.now: {site.site_url}")
            human.append(f"  slug: {site.slug} · status: {site.status}")
            for url in site.custom_urls:
                if url != shown_url:
                    human.append(f"  custom: {url}")
    return CommandResult(data=payload, human=human)


@web_app.command("list")
def web_list(
    api_key: Annotated[
        str | None, typer.Option("--api-key", help="here.now API key override.")
    ] = None,
    base_url: Annotated[
        str, typer.Option("--base-url", help="here.now API base URL.")
    ] = "https://here.now",
    account: Annotated[
        str | None,
        typer.Option("--account", help="Workspace account selector (subdomain or id)."),
    ] = None,
    scope_all: Annotated[
        bool,
        typer.Option("--scope-all", help="Include shared and joined workspace Sites."),
    ] = False,
    folder: Annotated[
        str | None,
        typer.Option("--folder", help="Filter by dashboard folder name or id (or 'none')."),
    ] = None,
    limit: Annotated[int, typer.Option("--limit", help="Page size per API request (1-100).")] = 100,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """List here.now Sites managed by the authenticated account."""
    run_command(
        "web list",
        lambda: web_list_impl(
            api_key=api_key,
            base_url=base_url,
            account=account,
            scope_all=scope_all,
            folder=folder,
            limit=limit,
        ),
        fmt=fmt,
        as_json=as_json,
    )
