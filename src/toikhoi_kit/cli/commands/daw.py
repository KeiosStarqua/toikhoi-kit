"""`tk daw` commands: DAW adapters (Ardour session inspection and rendering)."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any

import typer

from ..context import run_command
from ..errors import CLIError, ExitCode, require_path
from ..options import DryRunOption, JsonFlag, OutputFormat
from ..output import CommandResult

if TYPE_CHECKING:
    from ...daw.ardour import ArdourSession

daw_app = typer.Typer(no_args_is_help=True, help="DAW adapters.")
ardour_app = typer.Typer(
    no_args_is_help=True, help="Ardour session inspection, copy, GUI open and headless render."
)
session_app = typer.Typer(no_args_is_help=True, help="Ardour session commands.")
track_app = typer.Typer(no_args_is_help=True, help="Ardour track commands (read-only).")
region_app = typer.Typer(no_args_is_help=True, help="Ardour region commands (read-only).")
plugin_app = typer.Typer(no_args_is_help=True, help="Ardour plugin commands.")
plugin_path_app = typer.Typer(no_args_is_help=True, help="Ardour plugin scan path commands.")
automation_app = typer.Typer(no_args_is_help=True, help="Ardour automation commands.")
project_app = typer.Typer(no_args_is_help=True, help="Registered Ardour projects.")

daw_app.add_typer(ardour_app, name="ardour")
ardour_app.add_typer(session_app, name="session")
ardour_app.add_typer(track_app, name="track")
ardour_app.add_typer(region_app, name="region")
ardour_app.add_typer(plugin_app, name="plugin")
plugin_app.add_typer(plugin_path_app, name="path")
ardour_app.add_typer(automation_app, name="automation")
ardour_app.add_typer(project_app, name="project")

SESSION_HELP = "Ardour session directory, .ardour file, or registered project name."


def _ardour() -> Any:
    from ...daw import ardour

    return ardour


def _resolve_session_path(path: Path) -> Path:
    if path.exists():
        return path
    resolved = _ardour().ArdourProjectRegistry().resolve(str(path))
    return resolved if resolved is not None else path


def _open_session(path: Path) -> ArdourSession:
    resolved = _resolve_session_path(path)
    require_path(resolved, kind="any", label="Ardour session")
    return _ardour().ArdourSession(resolved)


def _session_inspect_lines(info: dict[str, Any]) -> list[str]:
    human = [
        (
            f"session: {info.get('name')}  bpm: {info.get('bpm')}  "
            f"sample_rate: {info.get('sample_rate')}"
        )
    ]
    for tr in info.get("tracks", []):
        human.append(
            f"  track {tr.get('name')}  kind={tr.get('kind')} muted={tr.get('muted')} "
            f"regions={tr.get('regions', tr.get('region_count'))}"
        )
    human.extend(f"  marker {mk}" for mk in info.get("markers", []))
    return human


def daw_session_inspect_impl(path: Path) -> CommandResult:
    info = _open_session(path).inspect()
    return CommandResult(data=info, human=_session_inspect_lines(info))


def daw_session_copy_impl(src: Path, dst: Path, *, name: str | None = None) -> CommandResult:
    sdk = _ardour()
    src = _resolve_session_path(src)
    require_path(src, kind="any", label="Ardour session")
    try:
        new_file = sdk.copy_session(src, dst, name=name)
        new_session = sdk.ArdourSession(new_file)
    except Exception as exc:
        raise CLIError(f"session copy failed: {exc}", ExitCode.ERROR) from exc
    summary = new_session.inspect()["summary"]
    data = {
        "source": str(src.resolve()),
        "destination": str(new_file.parent),
        "session_file": str(new_file),
        "name": new_session.name,
        "bpm": new_session.bpm,
        "sample_rate": new_session.sample_rate,
        "summary": summary,
    }
    human = (
        f"Created {new_file} ({new_session.name}, {new_session.bpm:g} BPM, "
        f"{summary['track_count']} tracks, {summary['region_count']} regions); "
        f"audio and peaks shared with {src.resolve()}"
    )
    return CommandResult(data=data, human=human, artifacts=[str(new_file)])


def daw_session_check_impl(path: Path) -> CommandResult:
    session = _open_session(path)
    info = session.inspect()
    issues: list[dict[str, Any]] = []
    if session.bpm <= 0:
        issues.append({"code": "INVALID_BPM", "severity": "error", "message": "bpm <= 0"})
    if session.sample_rate <= 0:
        issues.append(
            {"code": "INVALID_SAMPLE_RATE", "severity": "error", "message": "sample_rate <= 0"}
        )
    names = [track.name for track in session.tracks()]
    if not names:
        issues.append(
            {"code": "EMPTY_SESSION", "severity": "warning", "message": "session has no tracks"}
        )
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        issues.append(
            {
                "code": "DUPLICATE_TRACK",
                "severity": "error",
                "message": f"duplicate track names: {', '.join(duplicates)}",
            }
        )
    for region in session.regions():
        if region.length_seconds <= 0 or region.position_seconds < 0:
            issues.append(
                {
                    "code": "INVALID_REGION",
                    "severity": "error",
                    "message": f"region {region.name!r} has invalid position/length",
                }
            )
    for marker in session.markers():
        if marker.end_seconds < marker.start_seconds:
            issues.append(
                {
                    "code": "INVALID_MARKER",
                    "severity": "error",
                    "message": f"marker {marker.name!r} ends before it starts",
                }
            )
    ok = not issues
    human = _session_inspect_lines(info)
    human.append("OK" if ok else f"ISSUES: {', '.join(i['code'] for i in issues)}")
    human.extend(f"  - {issue['message']}" for issue in issues)
    legacy_human = _session_inspect_lines(info)
    return CommandResult(
        data={"ok": ok, "issues": issues, "session": info},
        human=human,
        warnings=[issue["message"] for issue in issues],
        status="ok" if ok else "failed",
        exit_code=0 if ok else int(ExitCode.VALIDATION),
        legacy_data=info,
        legacy_human=legacy_human,
    )


def _render_impl(
    path: Path,
    out: Path,
    *,
    bits: int = 24,
    mute: list[str] | None = None,
    timestamp: bool = True,
    stamp: str | None = None,
    dry_run: bool = False,
) -> CommandResult:
    sdk = _ardour()
    if bits not in sdk.ALLOWED_BITS:
        raise CLIError(f"bits must be one of {sdk.ALLOWED_BITS}", ExitCode.USAGE)
    path = _resolve_session_path(path)
    require_path(path, kind="any", label="Ardour session")
    target = sdk.timestamped_path(out, stamp) if timestamp else out
    try:
        session = sdk.ArdourSession(path)
        result = sdk.render_session(
            session, target, bits=bits, dry_run=dry_run, mute_routes=mute or ()
        )
    except sdk.RenderError as exc:
        raise CLIError(
            str(exc),
            ExitCode.ERROR,
            details={"command": exc.command, "returncode": exc.returncode},
        ) from exc
    except FileNotFoundError as exc:
        raise CLIError(str(exc), ExitCode.DEPENDENCY) from exc
    if dry_run:
        plan = (
            " ".join(str(part) for part in result)
            if isinstance(result, (list, tuple))
            else str(result)
        )
        return CommandResult(
            data={"dry_run": True, "out": str(target), "command": plan},
            human=f"Would run: {plan}",
        )
    return CommandResult(
        data={"out": str(result)},
        human=f"Wrote {result}",
        artifacts=[str(result)],
    )


def daw_ardour_open_impl(path: Path, *, dry_run: bool = False) -> CommandResult:
    sdk = _ardour()
    resolved = _resolve_session_path(path)
    require_path(resolved, kind="any", label="Ardour session")
    session = sdk.ArdourSession(resolved)
    try:
        result = sdk.open_session(session, dry_run=dry_run)
    except FileNotFoundError as exc:
        raise CLIError(str(exc), ExitCode.DEPENDENCY) from exc
    except sdk.OpenError as exc:
        raise CLIError(
            str(exc),
            ExitCode.ERROR,
            details={"command": exc.command},
        ) from exc
    if dry_run:
        plan = (
            " ".join(str(part) for part in result)
            if isinstance(result, (list, tuple))
            else str(result)
        )
        return CommandResult(
            data={"dry_run": True, "session_file": str(session.file), "command": plan},
            human=f"Would run: {plan}",
        )
    try:
        project = sdk.ArdourProjectRegistry().record_opened(session)
    except (OSError, ValueError) as exc:
        raise CLIError(f"could not update Ardour project registry: {exc}", ExitCode.ERROR) from exc
    return CommandResult(
        data={"session_file": str(session.file), "project": project.name},
        human=f"Opened {session.file}",
    )


def daw_ardour_register_impl(
    path: Path, *, name: str | None = None, force: bool = False
) -> CommandResult:
    sdk = _ardour()
    resolved = _resolve_session_path(path)
    require_path(resolved, kind="any", label="Ardour session")
    session = sdk.ArdourSession(resolved)
    registry = sdk.ArdourProjectRegistry()
    try:
        project = registry.register(session, name=name, overwrite=force)
    except ValueError as exc:
        raise CLIError(str(exc), ExitCode.USAGE) from exc
    except OSError as exc:
        raise CLIError(f"could not write Ardour project registry: {exc}", ExitCode.ERROR) from exc
    data = {
        "name": project.name,
        "session_file": str(project.session_file),
        "session_dir": str(project.session_file.parent),
        "registry": str(registry.path),
    }
    return CommandResult(
        data=data,
        human=f"Registered {project.name}: {project.session_file}",
        artifacts=[str(project.session_file)],
    )


def daw_ardour_project_list_impl() -> CommandResult:
    registry = _ardour().ArdourProjectRegistry()
    data = [
        {
            "name": project.name,
            "session_file": str(project.session_file),
            "session_dir": str(project.session_file.parent),
            "exists": project.session_file.exists(),
        }
        for project in registry.all()
    ]
    human = [f"{item['name']}: {item['session_file']}" for item in data] or [
        "No Ardour projects registered."
    ]
    return CommandResult(data=data, human=human)


def daw_track_list_impl(path: Path, track: str | None = None) -> CommandResult:
    session = _open_session(path)
    tracks = _ardour().list_tracks(session)
    if track is not None:
        tracks = [t for t in tracks if t.name == track]
    data = [asdict(t) for t in tracks]
    human = [
        f"{t['name']}: kind={t['kind']} active={t['active']} muted={t['muted']} "
        f"solo={t['solo']} gain_db={t['gain_db']} regions={t['region_count']}"
        for t in data
    ]
    return CommandResult(data=data, human=human)


def daw_track_inspect_impl(path: Path, name: str) -> CommandResult:
    session = _open_session(path)
    try:
        track = _ardour().get_track(session, name)
    except KeyError as exc:
        raise CLIError(f"track not found: {name}", ExitCode.NOT_FOUND) from exc
    data = asdict(track)
    human = [
        (
            f"{track.name}: kind={track.kind} active={track.active} muted={track.muted} "
            f"solo={track.solo} gain={track.gain} gain_db={track.gain_db} "
            f"playlist={track.playlist_name} regions={track.region_count}"
        )
    ]
    return CommandResult(data=data, human=human)


def daw_region_list_impl(path: Path, track: str | None = None) -> CommandResult:
    session = _open_session(path)
    regions = _ardour().list_regions(session, track=track)
    data = [asdict(r) for r in regions]
    human = [
        f"{r['track']}: {r['name']} start={r['start_seconds']:.3f}s "
        f"position={r['position_seconds']:.3f}s length={r['length_seconds']:.3f}s "
        f"muted={r['muted']}"
        for r in data
    ]
    return CommandResult(data=data, human=human)


def daw_region_inspect_impl(
    path: Path,
    identifier: str | None = None,
    *,
    track: str | None = None,
    at_sec: float | None = None,
) -> CommandResult:
    sdk = _ardour()
    session = _open_session(path)
    region = None
    if at_sec is not None:
        region = sdk.region_at_time(session, at_sec, track=track)
        if region is None:
            raise CLIError(
                f"no region at {at_sec}s" + (f" on track {track!r}" if track else ""),
                ExitCode.NOT_FOUND,
            )
    else:
        if identifier is None:
            raise CLIError("provide a region identifier or --at-sec", ExitCode.USAGE)
        for candidate in sdk.list_regions(session, track=track):
            if candidate.name == identifier or str(candidate.id) == identifier:
                region = candidate
                break
        if region is None:
            raise CLIError(f"region not found: {identifier}", ExitCode.NOT_FOUND)
    data = asdict(region)
    human = [
        (
            f"{region.name} (id={region.id}) track={region.track} kind={region.kind} "
            f"position={region.position_seconds:.3f}s length={region.length_seconds:.3f}s "
            f"muted={region.muted} sources={','.join(region.source_ids)}"
        )
    ]
    return CommandResult(data=data, human=human)


def daw_plugin_path_add_impl(folder: Path, plugin_format: str = "vst3") -> CommandResult:
    require_path(folder, kind="dir", label="plugin folder")
    result = _ardour().add_plugin_path(folder, plugin_format=plugin_format)
    data = asdict(result)
    data["paths"] = list(result.paths)
    verb = "Added" if result.added else "Already listed:"
    human = f"{verb} {result.path} in {result.option} ({result.config})"
    return CommandResult(data=data, human=human)


def daw_plugin_list_impl(path: Path, track: str | None = None) -> CommandResult:
    session = _open_session(path)
    plugins = _ardour().list_plugins(session, track=track)
    data = [asdict(p) for p in plugins]
    human = [
        f"{p['track']}: {p['name']} type={p['type']} id={p['processor_id']} active={p['active']}"
        for p in data
    ]
    return CommandResult(data=data, human=human)


def daw_automation_list_impl(path: Path, track: str, parameter: str = "gain") -> CommandResult:
    sdk = _ardour()
    session = _open_session(path)
    try:
        sdk.get_track(session, track)
    except KeyError as exc:
        raise CLIError(f"track not found: {track}", ExitCode.NOT_FOUND) from exc
    points = sdk.track_automation(session, track, parameter=parameter)
    data = [point.model_dump() for point in points]
    human = [f"{track}.{parameter} @ {point['time']:.3f}s = {point['value']}" for point in data]
    return CommandResult(data=data, human=human)


# ---------------------------------------------------------------------------
# Typer commands
# ---------------------------------------------------------------------------
@ardour_app.command("open")
def daw_ardour_open(
    path: Annotated[Path, typer.Argument(help=SESSION_HELP)],
    dry_run: DryRunOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Open an Ardour session in the GUI (resolves .ardour from dir or file)."""
    run_command(
        "daw ardour open",
        lambda: daw_ardour_open_impl(path, dry_run=dry_run),
        fmt=fmt,
        as_json=as_json,
    )


@ardour_app.command("register")
def daw_ardour_register(
    path: Annotated[Path, typer.Argument(help=SESSION_HELP)],
    name: Annotated[
        str | None,
        typer.Option("--name", help="Registry name (defaults to the session name)."),
    ] = None,
    force: Annotated[
        bool, typer.Option("--force", help="Replace a different project with the same name.")
    ] = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Register an Ardour project so it can be opened by name from any directory."""
    run_command(
        "daw ardour register",
        lambda: daw_ardour_register_impl(path, name=name, force=force),
        fmt=fmt,
        as_json=as_json,
    )


@project_app.command("list")
def daw_ardour_project_list(
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """List Ardour projects registered through tk."""
    run_command(
        "daw ardour project list",
        daw_ardour_project_list_impl,
        fmt=fmt,
        as_json=as_json,
    )


@session_app.command("open")
def daw_session_open(
    path: Annotated[Path, typer.Argument(help=SESSION_HELP)],
    dry_run: DryRunOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Open an Ardour session in the GUI (resolves .ardour from dir or file)."""
    run_command(
        "daw ardour session open",
        lambda: daw_ardour_open_impl(path, dry_run=dry_run),
        fmt=fmt,
        as_json=as_json,
    )


@session_app.command("inspect")
def daw_session_inspect(
    path: Annotated[Path, typer.Argument(help=SESSION_HELP)],
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Inspect an Ardour session XML file (read-only)."""
    run_command(
        "daw ardour session inspect",
        lambda: daw_session_inspect_impl(path),
        fmt=fmt,
        as_json=as_json,
    )


@session_app.command("copy")
def daw_session_copy(
    src: Annotated[Path, typer.Argument(help=SESSION_HELP)],
    dst: Annotated[Path, typer.Argument(help="New session directory (must not exist).")],
    name: Annotated[
        str | None,
        typer.Option(
            "--name",
            help="Session/project name (defaults to the destination directory name).",
        ),
    ] = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Copy an Ardour session to a new version, sharing audio/peaks via symlinks."""
    run_command(
        "daw ardour session copy",
        lambda: daw_session_copy_impl(src, dst, name=name),
        fmt=fmt,
        as_json=as_json,
    )


@session_app.command("check")
def daw_session_check(
    path: Annotated[Path, typer.Argument(help=SESSION_HELP)],
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Check an Ardour session for structural issues."""
    run_command(
        "daw ardour session check",
        lambda: daw_session_check_impl(path),
        fmt=fmt,
        as_json=as_json,
    )


@session_app.command("render")
def daw_session_render(
    path: Annotated[Path, typer.Argument(help=SESSION_HELP)],
    out: Annotated[Path, typer.Option("--output", "-o", "--out", help="Output path.")],
    bits: Annotated[int, typer.Option("--bits")] = 24,
    mute: Annotated[
        list[str] | None,
        typer.Option("--mute", help="Route/bus name to mute for this render (repeatable)."),
    ] = None,
    timestamp: Annotated[
        bool, typer.Option("--timestamp/--no-timestamp", help="Append a timestamp postfix.")
    ] = True,
    stamp: Annotated[
        str | None, typer.Option("--stamp", help="Override the timestamp postfix.")
    ] = None,
    dry_run: DryRunOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Render an Ardour session headlessly with ardour9-export."""
    run_command(
        "daw ardour session render",
        lambda: _render_impl(
            path,
            out,
            bits=bits,
            mute=mute,
            timestamp=timestamp,
            stamp=stamp,
            dry_run=dry_run,
        ),
        fmt=fmt,
        as_json=as_json,
    )


@track_app.command("list")
def daw_track_list(
    path: Annotated[Path, typer.Argument(help=SESSION_HELP)],
    track: Annotated[str | None, typer.Option("--track", help="Filter to one track name.")] = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """List Ardour session tracks."""
    run_command(
        "daw ardour track list",
        lambda: daw_track_list_impl(path, track=track),
        fmt=fmt,
        as_json=as_json,
    )


@track_app.command("inspect")
def daw_track_inspect(
    path: Annotated[Path, typer.Argument(help=SESSION_HELP)],
    name: Annotated[str, typer.Argument(help="Track name.")],
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Inspect one Ardour track."""
    run_command(
        "daw ardour track inspect",
        lambda: daw_track_inspect_impl(path, name),
        fmt=fmt,
        as_json=as_json,
    )


@region_app.command("list")
def daw_region_list(
    path: Annotated[Path, typer.Argument(help=SESSION_HELP)],
    track: Annotated[str | None, typer.Option("--track", help="Filter to one track name.")] = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """List Ardour regions."""
    run_command(
        "daw ardour region list",
        lambda: daw_region_list_impl(path, track=track),
        fmt=fmt,
        as_json=as_json,
    )


@region_app.command("inspect")
def daw_region_inspect(
    path: Annotated[Path, typer.Argument(help=SESSION_HELP)],
    identifier: Annotated[str | None, typer.Argument(help="Region name or numeric id.")] = None,
    track: Annotated[str | None, typer.Option("--track", help="Filter to one track name.")] = None,
    at_sec: Annotated[
        float | None, typer.Option("--at-sec", help="Find the region at this time (seconds).")
    ] = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Inspect one Ardour region by name/id or timeline position."""
    run_command(
        "daw ardour region inspect",
        lambda: daw_region_inspect_impl(path, identifier, track=track, at_sec=at_sec),
        fmt=fmt,
        as_json=as_json,
    )


@plugin_path_app.command("add")
def daw_plugin_path_add(
    folder: Annotated[Path, typer.Argument(help="Folder to add to Ardour's plugin scan path.")],
    plugin_format: Annotated[
        str,
        typer.Option("--type", help="Plugin scan path to edit: vst3 (default), vst, or lxvst."),
    ] = "vst3",
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Add a folder to an Ardour plugin scan path in the user config."""
    run_command(
        "daw ardour plugin path add",
        lambda: daw_plugin_path_add_impl(folder, plugin_format=plugin_format),
        fmt=fmt,
        as_json=as_json,
    )


@plugin_app.command("list")
def daw_plugin_list(
    path: Annotated[Path, typer.Argument(help=SESSION_HELP)],
    track: Annotated[str | None, typer.Option("--track", help="Filter to one track name.")] = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """List inserted processors/plugins on Ardour tracks."""
    run_command(
        "daw ardour plugin list",
        lambda: daw_plugin_list_impl(path, track=track),
        fmt=fmt,
        as_json=as_json,
    )


@automation_app.command("list")
def daw_automation_list(
    path: Annotated[Path, typer.Argument(help=SESSION_HELP)],
    track: Annotated[str, typer.Option("--track", help="Track name.")],
    parameter: Annotated[
        str, typer.Option("--parameter", help="Automation parameter id (default gain).")
    ] = "gain",
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """List parsed automation points for one Ardour track parameter."""
    run_command(
        "daw ardour automation list",
        lambda: daw_automation_list_impl(path, track, parameter=parameter),
        fmt=fmt,
        as_json=as_json,
    )


# Deprecated direct aliases.
@ardour_app.command("inspect", hidden=True)
def ardour_inspect_legacy(
    path: Annotated[Path, typer.Argument(help=SESSION_HELP)],
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Deprecated alias for `tk daw ardour session inspect`."""
    run_command(
        "daw ardour inspect",
        lambda: daw_session_inspect_impl(path),
        fmt=fmt,
        as_json=as_json,
        legacy=True,
    )


@ardour_app.command("copy", hidden=True)
def ardour_copy_legacy(
    src: Annotated[Path, typer.Argument(help=SESSION_HELP)],
    dst: Annotated[Path, typer.Argument(help="New session directory (must not exist).")],
    name: Annotated[
        str | None,
        typer.Option(
            "--name",
            help="Session/project name (defaults to the destination directory name).",
        ),
    ] = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Deprecated alias for `tk daw ardour session copy`."""
    run_command(
        "daw ardour copy",
        lambda: daw_session_copy_impl(src, dst, name=name),
        fmt=fmt,
        as_json=as_json,
        legacy=True,
    )


@ardour_app.command("render", hidden=True)
def ardour_render_legacy(
    path: Annotated[Path, typer.Argument(help=SESSION_HELP)],
    out: Annotated[Path, typer.Option("--output", "-o", "--out", help="Output path.")],
    bits: Annotated[int, typer.Option("--bits")] = 24,
    mute: Annotated[list[str] | None, typer.Option("--mute")] = None,
    timestamp: Annotated[bool, typer.Option("--timestamp/--no-timestamp")] = True,
    stamp: Annotated[str | None, typer.Option("--stamp")] = None,
    dry_run: DryRunOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Deprecated alias for `tk daw ardour session render`."""
    run_command(
        "daw ardour render",
        lambda: _render_impl(
            path,
            out,
            bits=bits,
            mute=mute,
            timestamp=timestamp,
            stamp=stamp,
            dry_run=dry_run,
        ),
        fmt=fmt,
        as_json=as_json,
        legacy=True,
    )
