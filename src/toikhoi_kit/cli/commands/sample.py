"""`tk sample` commands: registry, analysis, chopping and AI generation."""

# ruff: noqa: B008, BLE001

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any

import typer

from .._pack_support import (
    _emit,
    _fail_structured,
    _raise_for_exception,
)
from ..context import run_command
from ..errors import CLIError, ExitCode, require_path
from ..options import (
    BpmOption,
    InputFile,
    JsonFlag,
    KeyOption,
    ModelOption,
    OptionalOutput,
    OutputFormat,
    ProviderOption,
    WaitFlag,
)
from ..output import CommandResult

sample_app = typer.Typer(
    no_args_is_help=True,
    help="Sample library registry, analysis, chopping and AI generation.",
)
DEFAULT_REGISTRY = Path("library/samples/registry.json")


def sample_add_impl(
    path: Path,
    *,
    registry: Path = DEFAULT_REGISTRY,
    instrument: str | None = None,
    style: str | None = None,
    tags: list[str] | None = None,
) -> CommandResult:
    from ...samples import Sample, SampleRegistry

    require_path(path)
    try:
        sample = Sample.ingest(path, instrument=instrument, style=style, tags=tags or [])
        analysis = sample.analyze()
        meta = sample.metadata
        if meta.instrument is None:
            meta.instrument = analysis.get("estimated_instrument")
        if meta.bpm is None:
            meta.bpm = analysis.get("bpm")
        if meta.key is None:
            meta.key = analysis.get("key")
        meta.path = str(path)
        if meta.sample_rate is None:
            meta.sample_rate = sample.buffer.sample_rate
        if meta.duration is None:
            meta.duration = round(sample.buffer.duration, 6)
        reg = SampleRegistry(registry)
        saved = reg.register(sample, overwrite=True)
        reg.save()
    except CLIError:
        raise
    except Exception as exc:
        raise CLIError(f"ingest failed: {exc}", ExitCode.ERROR) from exc
    return CommandResult(
        data=saved.model_dump(),
        human=[
            (
                f"Registered {saved.id}: instrument={saved.instrument} style={saved.style} "
                f"bpm={saved.bpm} key={saved.key}"
            ),
            f"Registry: {registry}",
        ],
        artifacts=[str(registry)],
    )


def sample_list_impl(registry: Path = DEFAULT_REGISTRY) -> CommandResult:
    from ...samples import SampleRegistry

    items = SampleRegistry(registry).all()
    human = (
        ["No samples registered."]
        if not items
        else [
            f"{m.id}  instrument={m.instrument} style={m.style} bpm={m.bpm} "
            f"key={m.key} tags={m.tags} path={m.path}"
            for m in items
        ]
    )
    return CommandResult(data=[m.model_dump() for m in items], human=human)


def sample_inspect_impl(identifier: str, registry: Path = DEFAULT_REGISTRY) -> CommandResult:
    from ...samples import SampleRegistry

    meta = SampleRegistry(registry).get(identifier)
    if meta is None:
        raise CLIError(
            f"sample {identifier!r} not found in registry {registry}", ExitCode.NOT_FOUND
        )
    data = meta.model_dump()
    human = [f"{key}: {value}" for key, value in data.items()]
    return CommandResult(data=data, human=human)


def sample_analyze_impl(path: Path) -> CommandResult:
    from ...samples import Sample

    require_path(path)
    try:
        analysis = Sample.ingest(path).analyze()
    except Exception as exc:
        raise CLIError(f"analysis failed: {exc}", ExitCode.ERROR) from exc
    return CommandResult(
        data=analysis,
        human=[f"{key}: {value}" for key, value in analysis.items()],
    )


def sample_search_impl(
    *,
    registry: Path = DEFAULT_REGISTRY,
    instrument: str | None = None,
    style: str | None = None,
    tags: list[str] | None = None,
    text: str | None = None,
    bpm: float | None = None,
    key: str | None = None,
) -> CommandResult:
    from ...samples import SampleRegistry

    reg = SampleRegistry(registry)
    results = reg.search(
        instrument=instrument,
        style=style,
        tags=tags or None,
        bpm=bpm,
        key=key,
        text=text,
    )
    human = (
        ["No samples matched."]
        if not results
        else [
            f"{m.id}  instrument={m.instrument} style={m.style} bpm={m.bpm} "
            f"tags={m.tags} path={m.path}"
            for m in results
        ]
    )
    return CommandResult(data=[m.model_dump() for m in results], human=human)


def sample_check_impl(
    files: list[Path] | None = None,
    *,
    all_samples: bool = False,
    registry: Path = DEFAULT_REGISTRY,
) -> CommandResult:
    from ...samples import Sample, SampleRegistry

    paths: list[Path] = list(files or [])
    if all_samples:
        try:
            for meta in SampleRegistry(registry).all():
                if meta.path:
                    paths.append(Path(meta.path))
        except Exception as exc:
            raise CLIError(str(exc), ExitCode.ERROR) from exc
    if not paths:
        raise CLIError("provide audio files or --all", ExitCode.USAGE)
    report: list[dict[str, Any]] = []
    bad = 0
    for path in paths:
        if not path.exists():
            issues = [f"load failed: file not found: {path}"]
        else:
            try:
                issues = Sample.ingest(path).validate()
            except Exception as exc:
                issues = [f"load failed: {exc}"]
        if issues:
            bad += 1
        report.append({"path": str(path), "issues": issues})
    legacy_human = [
        f"{item['path']}: {'OK' if not item['issues'] else 'ISSUES: ' + '; '.join(item['issues'])}"
        for item in report
    ]
    ok = bad == 0
    human = [
        f"{item['path']}: {'OK' if not item['issues'] else 'ISSUES: ' + '; '.join(item['issues'])}"
        for item in report
    ]
    warnings = [f"{item['path']}: {issue}" for item in report for issue in item["issues"]]
    return CommandResult(
        data={"ok": ok, "files": report},
        human=human,
        warnings=warnings,
        status="ok" if ok else "failed",
        exit_code=0 if ok else int(ExitCode.VALIDATION),
        legacy_data=report,
        legacy_human=legacy_human,
    )


def sample_chop_impl(
    path: Path,
    *,
    out_dir: Path = Path("samples/chops"),
    mode: str = "bars",
    bars: int = 1,
    bpm: float = 134.0,
    count: int | None = None,
    fade_ms: float = 2.0,
    registry: Path | None = None,
) -> CommandResult:
    from ...samples import Sample, SampleRegistry

    require_path(path)
    try:
        sample = Sample.ingest(path)
        kwargs: dict[str, Any] = {"mode": mode, "bars": bars, "target_bpm": bpm}
        if count is not None:
            kwargs["count"] = count
        clips = sample.chop(**kwargs)
    except Exception as exc:
        raise CLIError(f"chop failed: {exc}", ExitCode.ERROR) from exc
    out_dir.mkdir(parents=True, exist_ok=True)
    reg = SampleRegistry(registry) if registry else None
    written: list[str] = []
    stem = path.stem
    for i, clip in enumerate(clips, 1):
        clip = clip.apply_edge_fades(fade_ms)
        dst = out_dir / f"{stem}_{i:02d}.wav"
        clip.buffer.save(dst)
        clip.path = dst
        if clip.metadata.path is None or not clip.metadata.path:
            clip.metadata.path = str(dst)
        if reg is not None:
            clip.metadata.id = f"{stem}_{i:02d}"
            reg.register(clip, overwrite=True)
        written.append(str(dst))
    if reg is not None:
        reg.save()
    return CommandResult(
        data={"clips": written, "count": len(written)},
        human=[f"Wrote {len(written)} clip(s) to {out_dir}", *[f"  {p}" for p in written]],
        artifacts=written,
    )


def sample_generate_impl(
    *,
    prompt: str | None = None,
    prompt_file: Path | None = None,
    provider_name: str = "mozart",
    instrument: str | None = None,
    bpm: float | None = None,
    key: str | None = None,
    bars: int | None = None,
    style: str | None = None,
    duration_sec: int | None = None,
    model: str | None = None,
    out: Path | None = None,
    out_dir: Path = Path("generated"),
    audio_format: str | None = None,
    dry_run: bool = False,
    wait: bool = True,
) -> CommandResult:
    from ...core import MusicRequest
    from ...providers import LocalProvider, MozartProvider, ProviderError

    if prompt is None and prompt_file is not None:
        require_path(prompt_file)
        prompt = prompt_file.read_text(encoding="utf-8").strip()
    if not prompt:
        raise CLIError("provide --prompt or --prompt-file", ExitCode.USAGE)
    request_kwargs: dict[str, Any] = {
        "prompt": prompt,
        "instrument": instrument,
        "bpm": bpm,
        "key": key,
        "bars": bars,
        "style": style,
        "duration_seconds": duration_sec,
    }
    if model is not None:
        request_kwargs["model"] = model
    request = MusicRequest(**{k: v for k, v in request_kwargs.items() if v is not None})
    fmt = audio_format or (
        out.suffix.lstrip(".").lower() if out is not None and out.suffix else "wav"
    )
    provider: Any
    if provider_name == "local":
        provider = LocalProvider()
        if dry_run:
            return CommandResult(
                data={
                    "dry_run": True,
                    "provider": provider.name,
                    "request": request.model_dump(exclude_none=True),
                },
                human="Would generate a local sample (no network or credits).",
            )
        job = provider.generate(request)
        if not wait:
            return CommandResult(
                data={"job_id": job.id, "status": job.status, "outputs": []},
                human=f"job {job.id}: {job.status}",
            )
        try:
            if out is not None:
                paths = [provider.download(job, out, fmt=fmt)]
            else:
                paths = provider.wait_and_download(job, out_dir, fmt=fmt)
        except ProviderError:
            raise
        except Exception as exc:
            raise CLIError(f"generation failed: {exc}", ExitCode.ERROR) from exc
    elif provider_name == "mozart":
        provider = MozartProvider.from_env()
        if dry_run:
            result = provider.estimate(request)
            return CommandResult(
                data=result,
                human=json.dumps(result, indent=2, default=str),
                legacy_data=result,
            )
        job = provider.generate(request)
        if not wait:
            return CommandResult(
                data={"job_id": job.id, "status": job.status, "outputs": []},
                human=f"job {job.id}: {job.status}",
            )
        if out is not None:
            paths = [provider.download(job, out, fmt=fmt)]
        else:
            paths = provider.wait_and_download(job, out_dir, fmt=fmt)
    else:
        raise CLIError(f"unknown provider {provider_name!r} (use mozart or local)", ExitCode.USAGE)
    stored = provider.job_store.get(job.id) or job
    output_paths = [str(path) for path in paths]
    return CommandResult(
        data={"job_id": job.id, "status": stored.status, "outputs": output_paths},
        human=[f"job {job.id}: {stored.status}", *[f"  {p}" for p in output_paths]],
        artifacts=output_paths,
    )


# ---------------------------------------------------------------------------
# Typer commands
# ---------------------------------------------------------------------------
@sample_app.command("add")
def sample_add(
    path: InputFile,
    registry: Annotated[Path, typer.Option("--registry")] = DEFAULT_REGISTRY,
    instrument: Annotated[str | None, typer.Option("--instrument")] = None,
    style: Annotated[str | None, typer.Option("--style")] = None,
    tags: Annotated[list[str] | None, typer.Option("--tag", help="Repeatable tag.")] = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Import an audio file into the metadata registry (analyzes missing fields)."""
    run_command(
        "sample add",
        lambda: sample_add_impl(
            path, registry=registry, instrument=instrument, style=style, tags=tags
        ),
        fmt=fmt,
        as_json=as_json,
    )


@sample_app.command("list")
def sample_list(
    registry: Annotated[
        Path | None, typer.Option("--registry", help="Legacy JSON sample registry to list.")
    ] = None,
    instrument: str | None = typer.Option(None, "--instrument"),
    category: str | None = typer.Option(None, "--category"),
    kind: str | None = typer.Option(None, "--kind"),
    collection: list[str] | None = typer.Option(None, "--collection", "--collection-id"),
    pack_id: list[str] | None = typer.Option(None, "--pack-id"),
    tag: list[str] | None = typer.Option(None, "--tag"),
    bpm: float | None = typer.Option(None, "--bpm"),
    bpm_tolerance: float = typer.Option(0.0, "--bpm-tolerance"),
    key: str | None = typer.Option(None, "--key"),
    verified: bool | None = typer.Option(None, "--verified/--no-verified"),
    available: bool | None = typer.Option(None, "--available/--no-available"),
    limit: int = typer.Option(20, "--limit"),
    offset: int = typer.Option(0, "--offset"),
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """List registered samples or catalog assets (bounded search without text ranking)."""
    if registry is not None:
        run_command(
            "sample list",
            lambda: sample_list_impl(registry),
            fmt=fmt,
            as_json=as_json,
        )
        return
    if limit < 1:
        _fail_structured("usage_error", "--limit must be >= 1", as_json=as_json)
    if offset < 0:
        _fail_structured("usage_error", "--offset must be >= 0", as_json=as_json)
    if bpm is not None and bpm <= 0:
        _fail_structured("usage_error", "--bpm must be > 0", as_json=as_json)
    if bpm_tolerance < 0:
        _fail_structured("usage_error", "--bpm-tolerance must be non-negative", as_json=as_json)
    try:
        from ...packs import Catalog, PackRegistry, SearchQuery

        query = SearchQuery(
            pack_ids=pack_id or [],
            collection_ids=collection or [],
            kind=kind,
            instrument=instrument,
            category=category,
            bpm=bpm,
            bpm_tolerance=bpm_tolerance,
            key=key,
            tags=tag or [],
            verified=verified,
            available=available,
            limit=limit,
            offset=offset,
        )
        result = Catalog(registry=PackRegistry()).search(query)
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json)
    data = result.model_dump(mode="json")
    human = (
        ["No samples matched."]
        if not data["results"]
        else [
            f"{hit['uid']}  kind={hit.get('kind')} instrument={hit.get('instrument')} "
            f"[{'available' if hit.get('available') else 'missing'}] {hit.get('path')}"
            for hit in data["results"]
        ]
    )
    _emit(data, human, as_json)


@sample_app.command("inspect")
def sample_inspect(
    identifier: Annotated[str, typer.Argument(help="Sample id in the registry.")],
    registry: Annotated[Path, typer.Option("--registry")] = DEFAULT_REGISTRY,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Show metadata for one registered sample."""
    run_command(
        "sample inspect",
        lambda: sample_inspect_impl(identifier, registry),
        fmt=fmt,
        as_json=as_json,
    )


@sample_app.command("analyze")
def sample_analyze(
    target: str = typer.Argument(..., help="Audio file or catalog asset UID."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Analyze a sample file or catalog asset UID: bpm, key, transients, instrument."""
    from ...samples import Sample

    path: Path
    if ":" in target and not Path(target).exists():
        try:
            from ...packs import AssetResolver, Catalog, PackRegistry

            resolver = AssetResolver(Catalog(registry=PackRegistry()))
            path = resolver.path(target)
        except Exception as exc:
            _raise_for_exception(exc, as_json=as_json)
    else:
        path = Path(target)
        if not path.is_file():
            _fail_structured("not_found", f"path does not exist: {target}", as_json=as_json)
    try:
        analysis = Sample.ingest(path).analyze()
    except Exception as exc:
        _fail_structured("error", str(exc), as_json=as_json)
    _emit(analysis, [f"{key}: {value}" for key, value in analysis.items()], as_json)


@sample_app.command("search")
def sample_search(
    query_text: str | None = typer.Argument(None, help="Plain-text query (optional)."),
    registry: Path | None = typer.Option(
        None, "--registry", help="Legacy JSON sample registry to search."
    ),
    pack: Path | None = typer.Option(None, "--pack", help="Search one pack directory directly."),
    instrument: str | None = typer.Option(None, "--instrument"),
    style: str | None = typer.Option(None, "--style"),
    tag: list[str] | None = typer.Option(None, "--tag", help="Repeatable tag."),
    text: str | None = typer.Option(None, "--text"),
    bpm: float | None = typer.Option(None, "--bpm"),
    bpm_tolerance: float = typer.Option(0.0, "--bpm-tolerance"),
    key: str | None = typer.Option(None, "--key"),
    kind: str | None = typer.Option(None, "--kind"),
    chord: str | None = typer.Option(None, "--chord"),
    verified: bool | None = typer.Option(None, "--verified/--no-verified"),
    qc_passed: bool | None = typer.Option(None, "--qc-passed/--no-qc-passed"),
    loopable: bool | None = typer.Option(None, "--loopable/--no-loopable"),
    available: bool | None = typer.Option(None, "--available/--no-available"),
    category: str | None = typer.Option(None, "--category"),
    collection: list[str] | None = typer.Option(
        None, "--collection", "--collection-id", help="Collection id (repeatable)."
    ),
    pack_id: list[str] | None = typer.Option(None, "--pack-id", help="Pack id (repeatable)."),
    limit: int = typer.Option(20, "--limit"),
    offset: int = typer.Option(0, "--offset"),
    fuzzy: bool = typer.Option(
        False, "--fuzzy", help="Accepted for compatibility; bounded fuzzy matching."
    ),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Search the compiled pack catalog (or a legacy registry / single pack)."""
    del fuzzy  # accepted compatibility flag; core search is deterministic
    if registry is not None and pack is not None:
        _fail_structured(
            "usage_error", "pass either --registry or --pack, not both", as_json=as_json
        )
    if limit < 1:
        _fail_structured("usage_error", "--limit must be >= 1", as_json=as_json)
    if offset < 0:
        _fail_structured("usage_error", "--offset must be >= 0", as_json=as_json)
    if bpm is not None and bpm <= 0:
        _fail_structured("usage_error", "--bpm must be > 0", as_json=as_json)
    if bpm_tolerance < 0:
        _fail_structured("usage_error", "--bpm-tolerance must be non-negative", as_json=as_json)
    search_text = " ".join(part for part in (query_text, text) if part) or None
    if registry is not None:
        from ...samples import SampleRegistry

        try:
            reg = SampleRegistry(registry)
            results = reg.search(
                instrument=instrument,
                style=style,
                tags=tag or None,
                bpm=bpm,
                key=key,
                text=search_text,
                bpm_tolerance=bpm_tolerance if bpm_tolerance > 0 else 0.5,
            )
        except Exception as exc:
            _fail_structured("error", str(exc), as_json=as_json)
        page = results[offset : offset + limit]
        human = (
            ["No samples matched."]
            if not page
            else [
                f"{m.id}  instrument={m.instrument} style={m.style} bpm={m.bpm} "
                f"tags={m.tags} path={m.path}"
                for m in page
            ]
        )
        _emit([m.model_dump() for m in page], human, as_json)
        return

    try:
        import tempfile

        from ...packs import Catalog, PackRegistry, SearchQuery

        query = SearchQuery(
            text=search_text,
            pack_ids=pack_id or [],
            collection_ids=collection or [],
            kind=kind,
            instrument=instrument,
            category=category,
            bpm=bpm,
            bpm_tolerance=bpm_tolerance,
            key=key,
            chord=chord,
            tags=tag or [],
            verified=verified,
            qc_passed=qc_passed,
            loopable=loopable,
            available=available,
            limit=limit,
            offset=offset,
        )
        if pack is not None:
            with tempfile.TemporaryDirectory(prefix="tk-pack-search-") as tmp:
                tmp_root = Path(tmp)
                tmp_registry = PackRegistry(tmp_root / "config")
                tmp_registry.add(str(pack))
                catalog = Catalog(tmp_root / "cache", registry=tmp_registry)
                result = catalog.search(query)
        else:
            catalog = Catalog(registry=PackRegistry())
            if style:
                # Catalog has no style filter column; filter the bounded result set.
                widened = query.model_copy(update={"limit": max(limit + offset, 1000), "offset": 0})
                result = catalog.search(widened)
                needle = style.lower()
                filtered = [
                    hit
                    for hit in result.results
                    if needle in str(hit.metadata.get("style") or "").lower()
                ]
                total = len(filtered)
                result = result.model_copy(
                    update={
                        "total": total,
                        "limit": limit,
                        "offset": offset,
                        "results": filtered[offset : offset + limit],
                    }
                )
            else:
                result = catalog.search(query)
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json)

    data = result.model_dump(mode="json")
    if not data["results"]:
        human = ["No samples matched."]
    else:
        human = []
        for hit in data["results"]:
            status = "available" if hit.get("available") else "missing"
            human.append(
                f"{hit['uid']}  kind={hit.get('kind')} instrument={hit.get('instrument')} "
                f"bpm={hit.get('bpm')} key={hit.get('key')} tags={hit.get('tags')} "
                f"[{status}] {hit.get('path')}"
            )
    _emit(data, human, as_json)


@sample_app.command("check")
def sample_check(
    files: Annotated[list[Path] | None, typer.Argument(help="Audio files to check.")] = None,
    all_samples: Annotated[bool, typer.Option("--all", help="Check every registry entry.")] = False,
    registry: Annotated[Path, typer.Option("--registry")] = DEFAULT_REGISTRY,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Check samples for clipping, silence, too-short and metadata issues."""
    run_command(
        "sample check",
        lambda: sample_check_impl(files, all_samples=all_samples, registry=registry),
        fmt=fmt,
        as_json=as_json,
    )


@sample_app.command("chop")
def sample_chop(
    path: InputFile,
    out_dir: Annotated[
        Path, typer.Option("--output-dir", "--out-dir", help="Output directory.")
    ] = Path("samples/chops"),
    mode: Annotated[str, typer.Option("--mode", help="bars | equal | transients.")] = "bars",
    bars: Annotated[int, typer.Option("--bars", min=1)] = 1,
    bpm: Annotated[float, typer.Option("--bpm", help="Target grid tempo for bars mode.")] = 134.0,
    count: Annotated[int | None, typer.Option("--count", help="Clip count for equal mode.")] = None,
    fade_ms: Annotated[float, typer.Option("--fade-ms")] = 2.0,
    registry: Annotated[
        Path | None, typer.Option("--registry", help="Also register clips here.")
    ] = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Chop a sample into clips (bars, equal parts or transients)."""
    run_command(
        "sample chop",
        lambda: sample_chop_impl(
            path,
            out_dir=out_dir,
            mode=mode,
            bars=bars,
            bpm=bpm,
            count=count,
            fade_ms=fade_ms,
            registry=registry,
        ),
        fmt=fmt,
        as_json=as_json,
    )


@sample_app.command("generate")
def sample_generate(
    prompt: Annotated[str | None, typer.Option("--prompt")] = None,
    prompt_file: Annotated[
        Path | None, typer.Option("--prompt-file", help="Read the prompt from a file.")
    ] = None,
    provider_name: ProviderOption = "mozart",
    instrument: Annotated[str | None, typer.Option("--instrument")] = None,
    bpm: BpmOption = None,
    key: KeyOption = None,
    bars: Annotated[int | None, typer.Option("--bars", min=1)] = None,
    style: Annotated[str | None, typer.Option("--style")] = None,
    duration_sec: Annotated[
        int | None, typer.Option("--duration-sec", min=1, help="Duration in seconds.")
    ] = None,
    model: ModelOption = None,
    out: OptionalOutput = None,
    out_dir: Annotated[
        Path, typer.Option("--output-dir", "--out-dir", help="Output directory.")
    ] = Path("generated"),
    audio_format: Annotated[
        str | None,
        typer.Option("--audio-format", help="Audio format (inferred from --output else wav)."),
    ] = None,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Show cost/estimate without spending credits.")
    ] = False,
    wait: WaitFlag = True,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Generate a sample via Mozart AI or the deterministic local provider."""
    run_command(
        "sample generate",
        lambda: sample_generate_impl(
            prompt=prompt,
            prompt_file=prompt_file,
            provider_name=provider_name,
            instrument=instrument,
            bpm=bpm,
            key=key,
            bars=bars,
            style=style,
            duration_sec=duration_sec,
            model=model,
            out=out,
            out_dir=out_dir,
            audio_format=audio_format,
            dry_run=dry_run,
            wait=wait,
        ),
        fmt=fmt,
        as_json=as_json,
    )


# Deprecated aliases.
@sample_app.command("ingest", hidden=True)
def sample_ingest(
    path: InputFile,
    registry: Annotated[Path, typer.Option("--registry")] = DEFAULT_REGISTRY,
    instrument: Annotated[str | None, typer.Option("--instrument")] = None,
    style: Annotated[str | None, typer.Option("--style")] = None,
    tags: Annotated[list[str] | None, typer.Option("--tag")] = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Deprecated alias for `tk sample add`."""
    run_command(
        "sample ingest",
        lambda: sample_add_impl(
            path, registry=registry, instrument=instrument, style=style, tags=tags
        ),
        fmt=fmt,
        as_json=as_json,
        legacy=True,
    )


@sample_app.command("validate", hidden=True)
def sample_validate(
    files: Annotated[list[Path] | None, typer.Argument(help="Audio files to validate.")] = None,
    all_samples: Annotated[bool, typer.Option("--all")] = False,
    registry: Annotated[Path, typer.Option("--registry")] = DEFAULT_REGISTRY,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Deprecated alias for `tk sample check`."""
    run_command(
        "sample validate",
        lambda: sample_check_impl(files, all_samples=all_samples, registry=registry),
        fmt=fmt,
        as_json=as_json,
        legacy=True,
    )


# Catalog-backed sample commands (info/source/path/fetch/export/verify/play/qc/recommend).
from . import sample_assets as _sample_assets  # noqa: F401
