"""`tk web` commands: build beautiful audio showcase sites and publish to here.now."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import typer

from ..context import run_command
from ..errors import CLIError, ExitCode, require_path
from ..options import DryRunOption, ForceOption, JsonFlag, OptionalOutput, OutputFormat
from ..output import CommandResult

web_app = typer.Typer(
    no_args_is_help=True,
    help="Beautiful static audio showcase sites and here.now hosting.",
)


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


@web_app.command("build")
def web_build(
    manifest: Annotated[Path, typer.Argument(help="YAML/JSON site manifest.")],
    out: OptionalOutput = None,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Build a static audio showcase site using the bundled beautiful template."""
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
