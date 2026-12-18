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
osc_app = typer.Typer(
    no_args_is_help=True, help="OSC control of a running Ardour session (port 3819 by default)."
)
grid_app = typer.Typer(no_args_is_help=True, help="Ardour tempo/meter grid commands.")
track_alignment_app = typer.Typer(
    no_args_is_help=True,
    help="DAW-aware vocal beat alignment: analyze, plan, apply, check, restore, run.",
)

daw_app.add_typer(ardour_app, name="ardour")
ardour_app.add_typer(session_app, name="session")
ardour_app.add_typer(track_app, name="track")
ardour_app.add_typer(grid_app, name="grid")
track_app.add_typer(track_alignment_app, name="alignment")
ardour_app.add_typer(region_app, name="region")
ardour_app.add_typer(plugin_app, name="plugin")
plugin_app.add_typer(plugin_path_app, name="path")
ardour_app.add_typer(automation_app, name="automation")
ardour_app.add_typer(project_app, name="project")
ardour_app.add_typer(osc_app, name="osc")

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


def _parse_plugin_params(values: list[str] | None) -> dict[str, str]:
    params: dict[str, str] = {}
    for raw in values or []:
        if "=" not in raw:
            raise CLIError(f"invalid --param {raw!r}; expected SYMBOL=VALUE", ExitCode.USAGE)
        key, value = raw.split("=", 1)
        key = key.strip()
        if not key:
            raise CLIError(f"invalid --param {raw!r}; missing parameter name", ExitCode.USAGE)
        params[key] = value.strip()
    return params


def daw_plugin_add_impl(
    path: Path,
    track: str,
    plugin: str,
    *,
    name: str | None = None,
    params: dict[str, str] | None = None,
    active: bool = True,
    replace: bool = False,
) -> CommandResult:
    sdk = _ardour()
    session = _open_session(path)
    info = sdk.add_plugin(
        session,
        track,
        plugin,
        name=name,
        params=params,
        active=active,
        replace=replace,
    )
    data = asdict(info)
    human = (
        f"Added {info.name} (id={info.processor_id}, lv2) to {track} "
        f"active={info.active} in {session.file}"
    )
    return CommandResult(data=data, human=human, artifacts=[str(session.file)])


def daw_plugin_remove_impl(path: Path, track: str, plugin: str) -> CommandResult:
    sdk = _ardour()
    session = _open_session(path)
    info = sdk.remove_plugin(session, track, plugin)
    data = asdict(info)
    human = f"Removed {info.name} (id={info.processor_id}) from {track}"
    return CommandResult(data=data, human=human, artifacts=[str(session.file)])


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


def _alignment_translate(fn: Any) -> Any:
    try:
        return fn()
    except CLIError:
        raise
    except FileNotFoundError as exc:
        raise CLIError(str(exc), ExitCode.NOT_FOUND) from exc
    except KeyError as exc:
        message = str(exc.args[0]) if exc.args else str(exc)
        raise CLIError(message, ExitCode.NOT_FOUND) from exc
    except ValueError as exc:
        raise CLIError(str(exc), ExitCode.USAGE) from exc


def daw_grid_inspect_impl(
    path: Path,
    *,
    subdivision: int = 16,
    start_sec: float | None = None,
    end_sec: float | None = None,
) -> CommandResult:
    sdk = _ardour()
    session = _open_session(path)
    data = _alignment_translate(
        lambda: sdk.inspect_grid(
            session,
            subdivision=subdivision,
            start_sec=start_sec,
            end_sec=end_sec,
        )
    )
    human = [
        (
            f"bpm: {data['bpm']}  time_signature: {data['time_signature']}  "
            f"subdivision: 1/{data['subdivision']}  step: {data['grid_step_seconds']}"
        ),
        (
            f"tempo_segments: {len(data['tempo_segments'])}  "
            f"grid_points: {data['grid_points']}  origin: {data['origin_seconds']}s"
        ),
    ]
    return CommandResult(data=data, human=human)


def daw_track_alignment_analyze_impl(
    path: Path,
    track: str,
    *,
    subdivision: int = 16,
    preset: str | None = None,
) -> CommandResult:
    from ...vocal.alignment import config_from_options

    sdk = _ardour()
    session = _open_session(path)
    cfg = config_from_options(preset=preset, subdivision=subdivision)
    data = _alignment_translate(lambda: sdk.analyze_track_alignment(session, track, config=cfg))
    metrics = data["timing"]["metrics"]
    human = [
        (
            f"track: {track}  strategy: {data['strategy']}  diagnosis: {data['diagnosis']}  "
            f"confidence: {data['confidence']:.2f}"
        ),
        (
            f"anchors: {data['anchor_count']}  matches: {len(data['matches'])}  "
            f"median: {metrics['median_absolute_ms']:.2f} ms  "
            f"p95: {metrics['p95_absolute_ms']:.2f} ms"
        ),
    ]
    human.extend(f"warning: {warning}" for warning in data.get("warnings") or [])
    return CommandResult(data=data, human=human, warnings=list(data.get("warnings") or []))


def daw_track_alignment_plan_impl(
    path: Path,
    track: str,
    *,
    preset: str | None = None,
    strength: float | None = None,
    subdivision: int = 16,
    mode: str = "adaptive",
    output: Path | None = None,
    preserve_pitch: bool = True,
) -> CommandResult:
    from ...daw.ardour.transaction import alignment_root
    from ...vocal.alignment import (
        config_from_options,
        create_alignment_plan,
        save_plan,
    )

    sdk = _ardour()
    session = _open_session(path)
    cfg = config_from_options(
        preset=preset,
        strength=strength,
        subdivision=subdivision,
        preserve_pitch=preserve_pitch,
    )
    analysis = _alignment_translate(lambda: sdk.analyze_track_alignment(session, track, config=cfg))
    plan = _alignment_translate(lambda: create_alignment_plan(analysis, config=cfg, mode=mode))
    if output is None:
        target = alignment_root(session) / "plans" / f"{plan['plan_id']}.json"
    else:
        target = output
    target = _alignment_translate(lambda: save_plan(plan, target))
    data = dict(plan)
    data["plan_file"] = str(target)
    human = [
        (
            f"plan: {plan['plan_id']}  strategy: {plan['strategy']}  "
            f"confidence: {plan['confidence']:.2f}"
        ),
        f"operations: {len(plan['operations'])}  file: {target}",
    ]
    if plan["safety"]["requires_manual_review"]:
        human.append("manual review required: this plan will not be applied automatically")
    for warning in plan.get("warnings") or []:
        human.append(f"warning: {warning}")
    return CommandResult(
        data=data,
        human=human,
        warnings=list(plan.get("warnings") or []),
        artifacts=[str(target)],
    )


def daw_track_alignment_apply_impl(
    path: Path,
    track: str,
    plan_path: Path,
    *,
    dry_run: bool = False,
    backup: bool = True,
) -> CommandResult:
    from ...vocal.alignment import load_plan

    if not backup:
        raise CLIError("backup is mandatory for alignment apply", ExitCode.USAGE)
    sdk = _ardour()
    session = _open_session(path)
    require_path(plan_path, label="alignment plan")
    plan = _alignment_translate(lambda: load_plan(plan_path))
    result = _alignment_translate(
        lambda: sdk.apply_track_alignment(session, track, plan, dry_run=dry_run)
    )
    if dry_run:
        human = [
            (
                f"dry-run: plan {plan.get('plan_id')} is valid for {track} "
                f"({len(result['operations'])} operation(s)); no changes written"
            )
        ]
        return CommandResult(data=result, human=human)
    human = [
        (
            f"applied: {result['transaction_id']}  strategy: {result.get('strategy')}  "
            f"backup: {result['backup_id']}  files: {len(result['created_files'])}"
        )
    ]
    return CommandResult(
        data=result,
        human=human,
        artifacts=list(result.get("created_files") or []),
    )


def daw_track_alignment_check_impl(
    path: Path,
    track: str,
    *,
    subdivision: int = 16,
    max_median_ms: float = 25.0,
    max_p95_ms: float = 60.0,
    max_pitch_cents: float = 10.0,
    min_stretch_ratio: float = 0.90,
    max_stretch_ratio: float = 1.10,
    max_boundary_clicks: int = 0,
) -> CommandResult:
    sdk = _ardour()
    session = _open_session(path)
    data = _alignment_translate(
        lambda: sdk.check_track_alignment(
            session,
            track,
            subdivision=subdivision,
            max_median_ms=max_median_ms,
            max_p95_ms=max_p95_ms,
            max_pitch_cents=max_pitch_cents,
            min_stretch_ratio=min_stretch_ratio,
            max_stretch_ratio=max_stretch_ratio,
            max_boundary_clicks=max_boundary_clicks,
        )
    )
    metrics = data["metrics"]
    human = [
        (
            f"{'PASS' if data['passed'] else 'FAIL'}  track: {track}  "
            f"median={metrics['median_absolute_ms']:.2f} ms  "
            f"p95={metrics['p95_absolute_ms']:.2f} ms  "
            f"clipping={metrics['clipping_samples']}  "
            f"clicks={len(metrics['boundary_clicks'])}"
        )
    ]
    human.extend(f"  - {issue['message']}" for issue in data["issues"])
    human.extend(f"warning: {warning}" for warning in data.get("warnings") or [])
    return CommandResult(
        data=data,
        human=human,
        warnings=[issue["message"] for issue in data["issues"]],
        status="ok" if data["passed"] else "failed",
        exit_code=0 if data["passed"] else int(ExitCode.VALIDATION),
    )


def daw_track_alignment_restore_impl(
    path: Path,
    track: str | None = None,
    *,
    backup_id: str | None = None,
) -> CommandResult:
    from ...daw.ardour.transaction import restore_alignment_backup

    del track
    session = _open_session(path)
    data = _alignment_translate(lambda: restore_alignment_backup(session, backup_id=backup_id))
    human = [
        (
            f"restored backup {data['backup_id']} -> {data['session_file']} "
            f"(kept {len(data.get('kept_audio_files') or [])} aligned audio file(s))"
        )
    ]
    return CommandResult(data=data, human=human)


def daw_track_alignment_fit_grid_impl(
    path: Path,
    track: str,
    *,
    bpm: float | None = None,
    meter: int = 4,
    preset: str | None = None,
    subdivision: int = 16,
) -> CommandResult:
    from ...vocal.alignment import config_from_options

    sdk = _ardour()
    session = _open_session(path)
    cfg = config_from_options(preset=preset, subdivision=subdivision)
    data = _alignment_translate(
        lambda: sdk.fit_track_grid(session, track, bpm=bpm, meter=meter, config=cfg)
    )
    human = [
        (
            f"track: {track}  bpm: {data.get('bpm')}  confidence: {data.get('confidence', 0.0):.2f}  "
            f"ambiguous: {data.get('ambiguous')}  action: {data.get('recommended_action')}"
        ),
    ]
    for candidate in (data.get("downbeat_candidates") or [])[:3]:
        human.append(f"  downbeat {candidate['time_sec']:.3f}s  score={candidate['score']:.2f}")
    return CommandResult(data=data, human=human, warnings=list(data.get("warnings") or []))


def daw_track_alignment_run_impl(
    path: Path,
    track: str,
    *,
    preset: str | None = None,
    strength: float | None = None,
    subdivision: int = 16,
    mode: str = "adaptive",
    preserve_pitch: bool = True,
    apply: bool = False,
    max_median_ms: float = 25.0,
    max_p95_ms: float = 60.0,
    max_pitch_cents: float = 10.0,
    min_stretch_ratio: float = 0.90,
    max_stretch_ratio: float = 1.10,
) -> CommandResult:
    sdk = _ardour()
    session = _open_session(path)
    data = _alignment_translate(
        lambda: sdk.run_track_alignment(
            session,
            track,
            preset=preset,
            strength=strength,
            subdivision=subdivision,
            mode=mode,
            preserve_pitch=preserve_pitch,
            apply=apply,
            check_thresholds={
                "max_median_ms": max_median_ms,
                "max_p95_ms": max_p95_ms,
                "max_pitch_cents": max_pitch_cents,
                "min_stretch_ratio": min_stretch_ratio,
                "max_stretch_ratio": max_stretch_ratio,
            },
        )
    )
    plan = data["plan"]
    human = [
        (
            f"run: track={track}  strategy={plan['strategy']}  "
            f"confidence={plan['confidence']:.2f}  applied={data['applied']}"
        )
    ]
    warnings = list(plan.get("warnings") or [])
    if data.get("requires_manual_review"):
        human.append("manual review required; no changes applied")
    if data.get("rolled_back"):
        human.append("QC failed after apply; session restored from backup")
        qc_issues = (data.get("qc") or {}).get("issues") or []
        warnings.extend(str(issue.get("message")) for issue in qc_issues)
    failed = bool(data.get("rolled_back")) or (apply and bool(data.get("requires_manual_review")))
    human.extend(f"warning: {warning}" for warning in warnings)
    return CommandResult(
        data=data,
        human=human,
        warnings=warnings,
        artifacts=list((data.get("apply") or {}).get("created_files") or []),
        status="failed" if failed else "ok",
        exit_code=int(ExitCode.VALIDATION) if failed else 0,
    )


def _osc_impl(
    host: str,
    port: int,
    address: str,
    args: list[Any],
    method: str,
    *method_args: Any,
) -> CommandResult:
    client = _ardour().ArdourOSCClient(host, port)
    try:
        getattr(client, method)(*method_args)
    finally:
        client.close()
    human = f"OSC {address}" + (f" {' '.join(str(a) for a in args)}" if args else "")
    human += f" -> {host}:{port}"
    return CommandResult(
        data={"host": host, "port": port, "address": address, "args": args}, human=human
    )


def daw_osc_play_impl(host: str = "127.0.0.1", port: int = 3819) -> CommandResult:
    return _osc_impl(host, port, "/transport_play", [], "play")


def daw_osc_stop_impl(host: str = "127.0.0.1", port: int = 3819) -> CommandResult:
    return _osc_impl(host, port, "/transport_stop", [], "stop")


def daw_osc_save_impl(host: str = "127.0.0.1", port: int = 3819) -> CommandResult:
    return _osc_impl(host, port, "/save_state", [], "save")


def daw_osc_goto_start_impl(host: str = "127.0.0.1", port: int = 3819) -> CommandResult:
    return _osc_impl(host, port, "/goto_start", [], "goto_start")


def daw_osc_gain_impl(
    strip_id: int, gain_db: float, host: str = "127.0.0.1", port: int = 3819
) -> CommandResult:
    return _osc_impl(
        host, port, "/strip/gain", [strip_id, float(gain_db)], "set_gain", strip_id, gain_db
    )


def daw_osc_mute_impl(
    strip_id: int, enabled: bool, host: str = "127.0.0.1", port: int = 3819
) -> CommandResult:
    return _osc_impl(
        host, port, "/strip/mute", [strip_id, int(enabled)], "set_mute", strip_id, enabled
    )


def daw_osc_solo_impl(
    strip_id: int, enabled: bool, host: str = "127.0.0.1", port: int = 3819
) -> CommandResult:
    return _osc_impl(
        host, port, "/strip/solo", [strip_id, int(enabled)], "set_solo", strip_id, enabled
    )


def daw_osc_pan_impl(
    strip_id: int, position: float, host: str = "127.0.0.1", port: int = 3819
) -> CommandResult:
    return _osc_impl(
        host,
        port,
        "/strip/pan_stereo_position",
        [strip_id, float(position)],
        "set_pan",
        strip_id,
        position,
    )


def daw_osc_action_impl(action: str, host: str = "127.0.0.1", port: int = 3819) -> CommandResult:
    return _osc_impl(host, port, "/access_action", [action], "action", action)


def _osc_config_data(result: Any) -> dict[str, Any]:
    data = asdict(result)
    data["config"] = str(result.config)
    return data


def _osc_config_impl(
    enabled: bool, config: Path | None, dry_run: bool, force: bool
) -> CommandResult:
    result = _ardour().set_osc_config(enabled, config_path=config, dry_run=dry_run, force=force)
    state = "enabled" if result.enabled else "disabled"
    if not result.changed:
        human = f"OSC already {state} in {result.config}"
    elif dry_run:
        human = f"Would set OSC {state} in {result.config}"
    else:
        human = f"OSC {state} in {result.config}; restart Ardour to apply"
    warnings: list[str] = []
    if result.running and result.changed and not dry_run:
        warnings.append("Ardour is running; config may be overwritten on exit")
    return CommandResult(data=_osc_config_data(result), human=human, warnings=warnings)


def daw_osc_enable_impl(
    config: Path | None = None, dry_run: bool = False, force: bool = False
) -> CommandResult:
    return _osc_config_impl(True, config, dry_run, force)


def daw_osc_disable_impl(
    config: Path | None = None, dry_run: bool = False, force: bool = False
) -> CommandResult:
    return _osc_config_impl(False, config, dry_run, force)


def daw_osc_status_impl(config: Path | None = None) -> CommandResult:
    result = _ardour().osc_config_status(config)
    state = "enabled" if result.enabled else "disabled"
    human = f"OSC {state} in {result.config}"
    if result.running:
        human += " (ardour9 is running)"
    return CommandResult(data=_osc_config_data(result), human=human)


def _parse_osc_arg(token: str) -> Any:
    try:
        return int(token)
    except ValueError:
        try:
            return float(token)
        except ValueError:
            return token


def daw_osc_send_impl(
    address: str, args: list[str], host: str = "127.0.0.1", port: int = 3819
) -> CommandResult:
    parsed = [_parse_osc_arg(a) for a in args]
    return _osc_impl(host, port, address, parsed, "send", address, *parsed)


def daw_osc_trigger_impl(
    name: str, value: float | None = None, host: str = "127.0.0.1", port: int = 3819
) -> CommandResult:
    client = _ardour().ArdourOSCClient(host, port)
    try:
        client.trigger(name, value)
    finally:
        client.close()
    return CommandResult(
        data={"host": host, "port": port, "action": name, "value": value},
        human=f"OSC trigger {name}"
        + (f"={value}" if value is not None else "")
        + f" -> {host}:{port}",
    )


def daw_osc_query_impl(
    address: str,
    args: list[str],
    timeout: float = 1.0,
    reply_port: int = 8000,
    host: str = "127.0.0.1",
    port: int = 3819,
) -> CommandResult:
    parsed = [_parse_osc_arg(a) for a in args]
    client = _ardour().ArdourOSCClient(host, port, reply_port=reply_port)
    try:
        replies = client.request(address, *parsed, timeout=timeout)
    finally:
        client.close()
    data = [{"address": r.address, "args": list(r.args)} for r in replies]
    human = [f"{r['address']} {r['args']}" for r in data] or ["(no replies)"]
    return CommandResult(data=data, human=human)


def daw_osc_actions_impl() -> CommandResult:
    names = _ardour().list_simple_actions()
    return CommandResult(data=names, human=names)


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


@plugin_app.command("add")
def daw_plugin_add(
    path: Annotated[Path, typer.Argument(help=SESSION_HELP)],
    track: Annotated[str, typer.Option("--track", help="Target track name.")],
    plugin: Annotated[
        str,
        typer.Option(
            "--plugin",
            help=(
                "Plugin key: lsp-parametric-eq, lsp-compressor, lsp-deesser, "
                "airwindows-consolidated or lsp-limiter."
            ),
        ),
    ],
    name: Annotated[
        str | None,
        typer.Option("--name", help="Display name override (allows multiple instances)."),
    ] = None,
    param: Annotated[
        list[str] | None,
        typer.Option(
            "--param",
            help="Parameter SYMBOL=VALUE; numeric dB values may use a dB suffix.",
        ),
    ] = None,
    active: Annotated[
        bool,
        typer.Option("--active/--inactive", help="Whether the inserted processor is active."),
    ] = True,
    replace: Annotated[
        bool,
        typer.Option("--replace", help="Replace an existing same-name plugin on the track."),
    ] = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Insert a supported LV2 plugin into a track's processor chain XML."""
    run_command(
        "daw ardour plugin add",
        lambda: daw_plugin_add_impl(
            path,
            track,
            plugin,
            name=name,
            params=_parse_plugin_params(param),
            active=active,
            replace=replace,
        ),
        fmt=fmt,
        as_json=as_json,
    )


@plugin_app.command("remove")
def daw_plugin_remove(
    path: Annotated[Path, typer.Argument(help=SESSION_HELP)],
    plugin: Annotated[str, typer.Argument(help="Plugin display name or processor id.")],
    track: Annotated[str, typer.Option("--track", help="Track name.")],
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Remove a processor/plugin from a track's XML."""
    run_command(
        "daw ardour plugin remove",
        lambda: daw_plugin_remove_impl(path, track, plugin),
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


# ---------------------------------------------------------------------------
# Grid and DAW-aware vocal alignment commands
# ---------------------------------------------------------------------------
@grid_app.command("inspect")
def daw_grid_inspect(
    path: Annotated[Path, typer.Argument(help=SESSION_HELP)],
    subdivision: Annotated[
        int, typer.Option("--subdivision", help="Grid note value: 4, 8, 16 or 32.")
    ] = 16,
    start_sec: Annotated[
        float | None, typer.Option("--start-sec", help="Grid preview start time.")
    ] = None,
    end_sec: Annotated[
        float | None, typer.Option("--end-sec", help="Grid preview end time.")
    ] = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Read the actual Ardour tempo/meter map and preview its beat grid."""
    run_command(
        "daw ardour grid inspect",
        lambda: daw_grid_inspect_impl(
            path, subdivision=subdivision, start_sec=start_sec, end_sec=end_sec
        ),
        fmt=fmt,
        as_json=as_json,
    )


@track_alignment_app.command("analyze")
def daw_track_alignment_analyze(
    path: Annotated[Path, typer.Argument(help=SESSION_HELP)],
    track: Annotated[str, typer.Argument(help="Vocal track name.")],
    subdivision: Annotated[
        int, typer.Option("--subdivision", help="Grid note value: 4, 8, 16 or 32.")
    ] = 16,
    preset: Annotated[
        str | None, typer.Option("--preset", help="Groove preset for anchor thresholds.")
    ] = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Analyze a track's vocal anchors against the real session tempo grid."""
    run_command(
        "daw ardour track alignment analyze",
        lambda: daw_track_alignment_analyze_impl(
            path, track, subdivision=subdivision, preset=preset
        ),
        fmt=fmt,
        as_json=as_json,
    )


@track_alignment_app.command("plan")
def daw_track_alignment_plan(
    path: Annotated[Path, typer.Argument(help=SESSION_HELP)],
    track: Annotated[str, typer.Argument(help="Vocal track name.")],
    preset: Annotated[
        str | None,
        typer.Option(
            "--preset", help="Groove preset: natural, bedroom-pop, indie-pop, rnb, pop, tight."
        ),
    ] = None,
    strength: Annotated[
        float | None, typer.Option("--strength", min=0.0, max=1.0, help="Correction strength 0..1.")
    ] = None,
    subdivision: Annotated[
        int, typer.Option("--subdivision", help="Grid note value: 4, 8, 16 or 32.")
    ] = 16,
    mode: Annotated[
        str, typer.Option("--mode", help="Strategy mode: adaptive, shift, stretch, local, none.")
    ] = "adaptive",
    output: Annotated[
        Path | None, typer.Option("--output", "-o", help="Plan JSON output path.")
    ] = None,
    preserve_pitch: Annotated[
        bool,
        typer.Option(
            "--preserve-pitch/--no-preserve-pitch", help="Preserve pitch when stretching."
        ),
    ] = True,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Create a deterministic alignment plan for a track (no session changes)."""
    run_command(
        "daw ardour track alignment plan",
        lambda: daw_track_alignment_plan_impl(
            path,
            track,
            preset=preset,
            strength=strength,
            subdivision=subdivision,
            mode=mode,
            output=output,
            preserve_pitch=preserve_pitch,
        ),
        fmt=fmt,
        as_json=as_json,
    )


@track_alignment_app.command("apply")
def daw_track_alignment_apply(
    path: Annotated[Path, typer.Argument(help=SESSION_HELP)],
    track: Annotated[str, typer.Argument(help="Vocal track name.")],
    plan: Annotated[Path, typer.Option("--plan", help="Alignment plan JSON file.")],
    dry_run: DryRunOption = False,
    backup: Annotated[
        bool,
        typer.Option("--backup/--no-backup", help="Create a session backup (mandatory)."),
    ] = True,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Apply a validated alignment plan transactionally (never overwrites sources)."""
    run_command(
        "daw ardour track alignment apply",
        lambda: daw_track_alignment_apply_impl(path, track, plan, dry_run=dry_run, backup=backup),
        fmt=fmt,
        as_json=as_json,
    )


@track_alignment_app.command("check")
def daw_track_alignment_check(
    path: Annotated[Path, typer.Argument(help=SESSION_HELP)],
    track: Annotated[str, typer.Argument(help="Vocal track name.")],
    subdivision: Annotated[
        int, typer.Option("--subdivision", help="Grid note value: 4, 8, 16 or 32.")
    ] = 16,
    max_median_ms: Annotated[
        float, typer.Option("--max-median-ms", help="QC median onset error limit.")
    ] = 25.0,
    max_p95_ms: Annotated[
        float, typer.Option("--max-p95-ms", help="QC p95 onset error limit.")
    ] = 60.0,
    max_pitch_cents: Annotated[
        float, typer.Option("--max-pitch-cents", help="QC pitch deviation limit.")
    ] = 10.0,
    min_stretch_ratio: Annotated[
        float, typer.Option("--min-stretch-ratio", help="Minimum allowed local stretch ratio.")
    ] = 0.90,
    max_stretch_ratio: Annotated[
        float, typer.Option("--max-stretch-ratio", help="Maximum allowed local stretch ratio.")
    ] = 1.10,
    max_boundary_clicks: Annotated[
        int, typer.Option("--max-boundary-clicks", help="QC boundary click limit.")
    ] = 0,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Run timing/audio QC after alignment (exit 4 when QC fails)."""
    run_command(
        "daw ardour track alignment check",
        lambda: daw_track_alignment_check_impl(
            path,
            track,
            subdivision=subdivision,
            max_median_ms=max_median_ms,
            max_p95_ms=max_p95_ms,
            max_pitch_cents=max_pitch_cents,
            min_stretch_ratio=min_stretch_ratio,
            max_stretch_ratio=max_stretch_ratio,
            max_boundary_clicks=max_boundary_clicks,
        ),
        fmt=fmt,
        as_json=as_json,
    )


@track_alignment_app.command("restore")
def daw_track_alignment_restore(
    path: Annotated[Path, typer.Argument(help=SESSION_HELP)],
    track: Annotated[str | None, typer.Argument(help="Optional track name.")] = None,
    backup_id: Annotated[
        str | None, typer.Option("--backup-id", help="Backup id (default: latest).")
    ] = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Restore session XML from an alignment backup (default: latest backup)."""
    run_command(
        "daw ardour track alignment restore",
        lambda: daw_track_alignment_restore_impl(path, track, backup_id=backup_id),
        fmt=fmt,
        as_json=as_json,
    )


@track_alignment_app.command("fit-grid")
def daw_track_alignment_fit_grid(
    path: Annotated[Path, typer.Argument(help=SESSION_HELP)],
    track: Annotated[str, typer.Argument(help="Vocal track name.")],
    bpm: Annotated[float | None, typer.Option("--bpm", help="Tempo hint in BPM.")] = None,
    meter: Annotated[int, typer.Option("--meter", min=1, help="Beats per bar.")] = 4,
    preset: Annotated[
        str | None, typer.Option("--preset", help="Groove preset for anchor thresholds.")
    ] = None,
    subdivision: Annotated[
        int, typer.Option("--subdivision", help="Grid note value: 4, 8, 16 or 32.")
    ] = 16,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Grid-to-Vocal: suggest BPM and downbeat candidates from a DAW track."""
    run_command(
        "daw ardour track alignment fit-grid",
        lambda: daw_track_alignment_fit_grid_impl(
            path, track, bpm=bpm, meter=meter, preset=preset, subdivision=subdivision
        ),
        fmt=fmt,
        as_json=as_json,
    )


@track_alignment_app.command("run")
def daw_track_alignment_run(
    path: Annotated[Path, typer.Argument(help=SESSION_HELP)],
    track: Annotated[str, typer.Argument(help="Vocal track name.")],
    preset: Annotated[
        str | None,
        typer.Option(
            "--preset", help="Groove preset: natural, bedroom-pop, indie-pop, rnb, pop, tight."
        ),
    ] = None,
    strength: Annotated[
        float | None, typer.Option("--strength", min=0.0, max=1.0, help="Correction strength 0..1.")
    ] = None,
    subdivision: Annotated[
        int, typer.Option("--subdivision", help="Grid note value: 4, 8, 16 or 32.")
    ] = 16,
    mode: Annotated[
        str, typer.Option("--mode", help="Strategy mode: adaptive, shift, stretch, local, none.")
    ] = "adaptive",
    preserve_pitch: Annotated[
        bool,
        typer.Option(
            "--preserve-pitch/--no-preserve-pitch", help="Preserve pitch when stretching."
        ),
    ] = True,
    apply: Annotated[
        bool, typer.Option("--apply", help="Apply changes (default only previews the plan).")
    ] = False,
    max_median_ms: Annotated[float, typer.Option("--max-median-ms")] = 25.0,
    max_p95_ms: Annotated[float, typer.Option("--max-p95-ms")] = 60.0,
    max_pitch_cents: Annotated[float, typer.Option("--max-pitch-cents")] = 10.0,
    min_stretch_ratio: Annotated[float, typer.Option("--min-stretch-ratio")] = 0.90,
    max_stretch_ratio: Annotated[float, typer.Option("--max-stretch-ratio")] = 1.10,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Analyze, plan and (only with --apply) apply + QC + rollback on failure."""
    run_command(
        "daw ardour track alignment run",
        lambda: daw_track_alignment_run_impl(
            path,
            track,
            preset=preset,
            strength=strength,
            subdivision=subdivision,
            mode=mode,
            preserve_pitch=preserve_pitch,
            apply=apply,
            max_median_ms=max_median_ms,
            max_p95_ms=max_p95_ms,
            max_pitch_cents=max_pitch_cents,
            min_stretch_ratio=min_stretch_ratio,
            max_stretch_ratio=max_stretch_ratio,
        ),
        fmt=fmt,
        as_json=as_json,
    )


_OSC_HOST = Annotated[str, typer.Option("--host", help="Ardour OSC host.")]
_OSC_PORT = Annotated[int, typer.Option("--port", min=1, max=65535, help="Ardour OSC UDP port.")]


@osc_app.command("play")
def daw_osc_play(
    host: _OSC_HOST = "127.0.0.1",
    port: _OSC_PORT = 3819,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Start playback in the running Ardour session."""
    run_command(
        "daw ardour osc play", lambda: daw_osc_play_impl(host, port), fmt=fmt, as_json=as_json
    )


@osc_app.command("stop")
def daw_osc_stop(
    host: _OSC_HOST = "127.0.0.1",
    port: _OSC_PORT = 3819,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Stop playback in the running Ardour session."""
    run_command(
        "daw ardour osc stop", lambda: daw_osc_stop_impl(host, port), fmt=fmt, as_json=as_json
    )


@osc_app.command("save")
def daw_osc_save(
    host: _OSC_HOST = "127.0.0.1",
    port: _OSC_PORT = 3819,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Save the running Ardour session state."""
    run_command(
        "daw ardour osc save", lambda: daw_osc_save_impl(host, port), fmt=fmt, as_json=as_json
    )


@osc_app.command("goto-start")
def daw_osc_goto_start(
    host: _OSC_HOST = "127.0.0.1",
    port: _OSC_PORT = 3819,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Move the playhead to the session start."""
    run_command(
        "daw ardour osc goto-start",
        lambda: daw_osc_goto_start_impl(host, port),
        fmt=fmt,
        as_json=as_json,
    )


@osc_app.command("gain")
def daw_osc_gain(
    strip_id: Annotated[int, typer.Argument(help="OSC strip id.")],
    gain_db: Annotated[float, typer.Option("--db", help="Track gain in dB.")],
    host: _OSC_HOST = "127.0.0.1",
    port: _OSC_PORT = 3819,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Set an Ardour strip gain in dB."""
    run_command(
        "daw ardour osc gain",
        lambda: daw_osc_gain_impl(strip_id, gain_db, host, port),
        fmt=fmt,
        as_json=as_json,
    )


@osc_app.command("mute")
def daw_osc_mute(
    strip_id: Annotated[int, typer.Argument(help="OSC strip id.")],
    enabled: Annotated[bool, typer.Option("--enabled/--disabled", help="Mute state.")] = True,
    host: _OSC_HOST = "127.0.0.1",
    port: _OSC_PORT = 3819,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Mute or unmute an Ardour strip."""
    run_command(
        "daw ardour osc mute",
        lambda: daw_osc_mute_impl(strip_id, enabled, host, port),
        fmt=fmt,
        as_json=as_json,
    )


@osc_app.command("solo")
def daw_osc_solo(
    strip_id: Annotated[int, typer.Argument(help="OSC strip id.")],
    enabled: Annotated[bool, typer.Option("--enabled/--disabled", help="Solo state.")] = True,
    host: _OSC_HOST = "127.0.0.1",
    port: _OSC_PORT = 3819,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Solo or unsolo an Ardour strip."""
    run_command(
        "daw ardour osc solo",
        lambda: daw_osc_solo_impl(strip_id, enabled, host, port),
        fmt=fmt,
        as_json=as_json,
    )


@osc_app.command("pan")
def daw_osc_pan(
    strip_id: Annotated[int, typer.Argument(help="OSC strip id.")],
    position: Annotated[float, typer.Argument(help="Stereo pan position.")],
    host: _OSC_HOST = "127.0.0.1",
    port: _OSC_PORT = 3819,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Set an Ardour strip stereo pan position."""
    run_command(
        "daw ardour osc pan",
        lambda: daw_osc_pan_impl(strip_id, position, host, port),
        fmt=fmt,
        as_json=as_json,
    )


@osc_app.command("action")
def daw_osc_action(
    name: Annotated[str, typer.Argument(help="Ardour action name.")],
    host: _OSC_HOST = "127.0.0.1",
    port: _OSC_PORT = 3819,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Trigger an Ardour action via /access_action."""
    run_command(
        "daw ardour osc action",
        lambda: daw_osc_action_impl(name, host, port),
        fmt=fmt,
        as_json=as_json,
    )


_OSC_CONFIG = Annotated[
    Path | None, typer.Option("--config", help="Override Ardour user config path.")
]


@osc_app.command("enable")
def daw_osc_enable(
    config: _OSC_CONFIG = None,
    dry_run: DryRunOption = False,
    force: Annotated[
        bool, typer.Option("--force", help="Edit even if ardour9 appears to be running.")
    ] = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Enable Ardour's OSC control protocol in the user config (Ardour must be stopped)."""
    run_command(
        "daw ardour osc enable",
        lambda: daw_osc_enable_impl(config, dry_run=dry_run, force=force),
        fmt=fmt,
        as_json=as_json,
    )


@osc_app.command("disable")
def daw_osc_disable(
    config: _OSC_CONFIG = None,
    dry_run: DryRunOption = False,
    force: Annotated[
        bool, typer.Option("--force", help="Edit even if ardour9 appears to be running.")
    ] = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Disable Ardour's OSC control protocol in the user config (Ardour must be stopped)."""
    run_command(
        "daw ardour osc disable",
        lambda: daw_osc_disable_impl(config, dry_run=dry_run, force=force),
        fmt=fmt,
        as_json=as_json,
    )


@osc_app.command("status")
def daw_osc_status(
    config: _OSC_CONFIG = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Show whether Ardour's OSC control protocol is enabled in the user config."""
    run_command(
        "daw ardour osc status",
        lambda: daw_osc_status_impl(config),
        fmt=fmt,
        as_json=as_json,
    )


@osc_app.command("send")
def daw_osc_send(
    address: Annotated[str, typer.Argument(help="OSC address, e.g. /transport_play.")],
    args: Annotated[list[str] | None, typer.Argument(help="OSC arguments (int/float/str).")] = None,
    host: _OSC_HOST = "127.0.0.1",
    port: _OSC_PORT = 3819,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Send an arbitrary Ardour OSC message (all endpoints)."""
    run_command(
        "daw ardour osc send",
        lambda: daw_osc_send_impl(address, args or [], host, port),
        fmt=fmt,
        as_json=as_json,
    )


@osc_app.command("trigger")
def daw_osc_trigger(
    name: Annotated[str, typer.Argument(help="Named OSC button action.")],
    value: Annotated[float | None, typer.Option("--value", help="Optional press/value.")] = None,
    host: _OSC_HOST = "127.0.0.1",
    port: _OSC_PORT = 3819,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Send a named Ardour OSC button/action from `osc actions`."""
    run_command(
        "daw ardour osc trigger",
        lambda: daw_osc_trigger_impl(name, value, host, port),
        fmt=fmt,
        as_json=as_json,
    )


@osc_app.command("query")
def daw_osc_query(
    address: Annotated[str, typer.Argument(help="OSC query address.")],
    args: Annotated[list[str] | None, typer.Argument(help="OSC arguments (int/float/str).")] = None,
    timeout: Annotated[float, typer.Option("--timeout", help="Seconds to wait for replies.")] = 1.0,
    reply_port: Annotated[
        int, typer.Option("--reply-port", min=1, max=65535, help="Local UDP port for replies.")
    ] = 8000,
    host: _OSC_HOST = "127.0.0.1",
    port: _OSC_PORT = 3819,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Send an OSC query and collect replies on the reply port."""
    run_command(
        "daw ardour osc query",
        lambda: daw_osc_query_impl(address, args or [], timeout, reply_port, host, port),
        fmt=fmt,
        as_json=as_json,
    )


@osc_app.command("actions")
def daw_osc_actions(
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """List named actions accepted by `osc trigger`."""
    run_command("daw ardour osc actions", daw_osc_actions_impl, fmt=fmt, as_json=as_json)
