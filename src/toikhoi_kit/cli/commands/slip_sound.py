"""`tk slip-sound` commands: Slip Sound MCP library access and OpenCode install."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any

import typer

from ..context import run_command
from ..errors import CLIError, ExitCode, require_path
from ..options import DryRunOption, JsonFlag, OutputFormat
from ..output import CommandResult

if TYPE_CHECKING:
    from ...samples.slip_sound import SlipSoundClient

slip_sound_app = typer.Typer(
    no_args_is_help=True,
    help="Slip Sound local sample library via its MCP server (and OpenCode MCP install).",
)

ConnectionOption = Annotated[
    Path | None,
    typer.Option(
        "--connection",
        help="Path to Slip Sound mcp-connection.json (default: auto-discover the running app).",
    ),
]


@contextmanager
def _client(connection: Path | None = None) -> Iterator[SlipSoundClient]:
    from ...samples.slip_sound import SlipSoundClient, SlipSoundConnectionError, SlipSoundError

    try:
        client = SlipSoundClient.connect(connection)
    except SlipSoundConnectionError as exc:
        raise CLIError(str(exc), ExitCode.DEPENDENCY) from exc
    except SlipSoundError as exc:
        raise CLIError(str(exc), ExitCode.PROVIDER) from exc
    try:
        yield client
    except SlipSoundConnectionError as exc:
        raise CLIError(str(exc), ExitCode.DEPENDENCY) from exc
    except SlipSoundError as exc:
        raise CLIError(str(exc), ExitCode.PROVIDER) from exc
    finally:
        client.close()


def _items(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, Mapping):
        for key in ("results", "sounds"):
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    return []


def _sound_line(item: Mapping[str, Any]) -> str:
    category = item.get("category") or "Uncategorized"
    subcategory = item.get("subcategory")
    label = f"{category} / {subcategory}" if subcategory else str(category)
    duration = item.get("duration")
    duration_text = f"{float(duration):.3f}s" if isinstance(duration, (int, float)) else "?s"
    channels = item.get("channels", "?")
    rate = item.get("sample_rate", "?")
    favorite = "*" if item.get("favorite") else ""
    return (
        f"{item.get('filename', '?')}{favorite}  [{label}]  {duration_text}  "
        f"{channels}ch {rate}Hz  {item.get('path', '')}"
    )


def _search_result(payload: Any) -> CommandResult:
    items = _items(payload)
    total = payload.get("total", len(items)) if isinstance(payload, Mapping) else len(items)
    human = [f"{total} sound(s)"] + [_sound_line(item) for item in items]
    return CommandResult(data=payload, human=human)


def slip_status_impl(connection: Path | None = None) -> CommandResult:
    with _client(connection) as client:
        payload = client.get_library_status()
        source = client.connection.source
        url = client.connection.url
    if isinstance(payload, Mapping) and payload:
        folder = payload.get("folder") or payload.get("library") or "?"
        count = payload.get("count", payload.get("sound_count", "?"))
        scanning = " (scanning)" if payload.get("scanning") else ""
        human = f"{folder}  sounds={count}{scanning}"
    elif payload:
        human = str(payload)
    else:
        human = "No library is open in Slip Sound."
    data = {
        "url": url,
        "connection_source": str(source) if source else None,
        "library": payload,
    }
    return CommandResult(data=data, human=human)


def slip_recent_impl(connection: Path | None = None) -> CommandResult:
    with _client(connection) as client:
        payload = client.get_recent_libraries()
    libraries = payload.get("libraries", []) if isinstance(payload, Mapping) else payload
    lines: list[str] = []
    if isinstance(libraries, list):
        for item in libraries:
            if isinstance(item, Mapping):
                folder = item.get("folder") or item.get("path") or item
                opened = item.get("openedAt") or item.get("opened_at")
                lines.append(f"{folder}" + (f"  ({opened})" if opened is not None else ""))
            else:
                lines.append(str(item))
    human = lines or ["No recent libraries."]
    return CommandResult(data=payload, human=human)


def slip_open_impl(folder: Path, connection: Path | None = None) -> CommandResult:
    target = require_path(folder, kind="dir", label="library folder").resolve()
    with _client(connection) as client:
        payload = client.open_library(target)
    return CommandResult(data=payload, human=f"Opened Slip Sound library: {target}")


def slip_reindex_impl(connection: Path | None = None) -> CommandResult:
    with _client(connection) as client:
        payload = client.reindex_library()
    if isinstance(payload, Mapping):
        files = payload.get("fileCount", payload.get("file_count", "?"))
        ms = payload.get("durationMs", payload.get("duration_ms"))
        human = f"Reindexed {files} file(s)" + (f" in {ms} ms" if ms is not None else "")
    else:
        human = str(payload)
    return CommandResult(data=payload, human=human)


def slip_categories_impl(connection: Path | None = None) -> CommandResult:
    with _client(connection) as client:
        payload = client.get_categories()
    lines: list[str] = []
    if isinstance(payload, list):
        for facet in payload:
            if isinstance(facet, Mapping):
                category = facet.get("category", "?")
                sub = facet.get("subcategory")
                label = f"{category} / {sub}" if sub else category
                lines.append(f"{label}: {facet.get('count', 0)}")
    elif isinstance(payload, Mapping):
        for cat in payload.get("categories", []):
            if isinstance(cat, Mapping):
                lines.append(f"{cat.get('category', '?')}: {cat.get('count', 0)}")
        for sub in payload.get("subcategories", []):
            if isinstance(sub, Mapping):
                lines.append(
                    f"  {sub.get('category', '?')} / {sub.get('subcategory', '?')}: "
                    f"{sub.get('count', 0)}"
                )
    if not lines and isinstance(payload, Mapping):
        lines = [f"{key}: {value}" for key, value in payload.items()]
    return CommandResult(data=payload, human=lines or ["No categories."])


def slip_search_impl(
    query: str = "",
    *,
    category: str | None = None,
    subcategory: str | None = None,
    folder: str | None = None,
    channels: int | None = None,
    min_duration_sec: float | None = None,
    max_duration_sec: float | None = None,
    favorite: bool = False,
    limit: int = 50,
    offset: int = 0,
    connection: Path | None = None,
) -> CommandResult:
    with _client(connection) as client:
        payload = client.search(
            query,
            category=category,
            subcategory=subcategory,
            folder=folder,
            channels=channels,
            min_duration=min_duration_sec,
            max_duration=max_duration_sec,
            favorite=True if favorite else None,
            limit=limit,
            offset=offset,
        )
    return _search_result(payload)


def slip_uncategorized_impl(
    *,
    page: int = 1,
    page_size: int = 25,
    connection: Path | None = None,
) -> CommandResult:
    with _client(connection) as client:
        payload = client.list_uncategorized(page=page, page_size=page_size)
    return _search_result(payload)


def slip_get_impl(path: str, connection: Path | None = None) -> CommandResult:
    with _client(connection) as client:
        payload = client.get_sound(path)
    human = _sound_line(payload) if isinstance(payload, Mapping) else str(payload)
    return CommandResult(data=payload, human=human)


def slip_set_category_impl(
    path: str,
    category: str,
    *,
    subcategory: str | None = None,
    connection: Path | None = None,
) -> CommandResult:
    with _client(connection) as client:
        payload = client.set_category(path, category, subcategory)
    label = f"{category} / {subcategory}" if subcategory else category
    return CommandResult(data=payload, human=f"Tagged {path} as {label}")


def slip_clear_category_impl(path: str, connection: Path | None = None) -> CommandResult:
    with _client(connection) as client:
        payload = client.clear_category(path)
    return CommandResult(data=payload, human=f"Cleared category for {path}")


def slip_toggle_favorite_impl(path: str, connection: Path | None = None) -> CommandResult:
    with _client(connection) as client:
        payload = client.toggle_favorite(path)
    favorite = payload.get("favorite") if isinstance(payload, Mapping) else payload
    human = f"{'Favorited' if favorite else 'Unfavorited'} {path}"
    return CommandResult(data=payload, human=human)


def slip_reveal_impl(path: str, connection: Path | None = None) -> CommandResult:
    with _client(connection) as client:
        payload = client.reveal_in_folder(path)
    human = payload if isinstance(payload, str) and payload else f"Revealed {path}"
    return CommandResult(data=payload, human=human)


def _export_processing(
    *,
    reverse: bool,
    mono: bool,
    speed: float | None,
    speed_mode: str | None,
    pitch_semitones: float | None,
    fade_in_sec: float | None,
    fade_out_sec: float | None,
    fade_curve: str | None,
    gain_db: float | None,
    normalize_peak_db: float | None,
    normalize_lufs: float | None,
    true_peak_db: float | None,
) -> dict[str, Any] | None:
    modes = sum(value is not None for value in (gain_db, normalize_peak_db, normalize_lufs))
    if modes > 1:
        raise CLIError(
            "use only one of --gain-db, --normalize-peak-db, --normalize-lufs",
            ExitCode.USAGE,
        )
    processing: dict[str, Any] = {}
    if reverse:
        processing["reverse"] = True
    if mono:
        processing["mono"] = True
    if speed is not None:
        processing["speed"] = speed
    if speed_mode is not None:
        processing["speedMode"] = speed_mode
    if pitch_semitones is not None:
        processing["pitch"] = pitch_semitones
    if fade_in_sec is not None:
        processing["fadeIn"] = fade_in_sec
    if fade_out_sec is not None:
        processing["fadeOut"] = fade_out_sec
    if fade_curve is not None:
        processing["fadeCurve"] = fade_curve
    if gain_db is not None:
        processing["gainMode"] = "gain"
        processing["gainDb"] = gain_db
    if normalize_peak_db is not None:
        processing["gainMode"] = "peak"
        processing["peakDb"] = normalize_peak_db
    if normalize_lufs is not None:
        processing["gainMode"] = "lufs"
        processing["lufs"] = normalize_lufs
    if true_peak_db is not None:
        processing["truePeakDb"] = true_peak_db
    return processing or None


def slip_export_impl(
    path: str,
    out: Path,
    *,
    format: str | None = None,
    sample_rate: int | None = None,
    bit_depth: int | None = None,
    ogg_quality: float | None = None,
    start_sec: float | None = None,
    end_sec: float | None = None,
    processing: Mapping[str, Any] | None = None,
    connection: Path | None = None,
) -> CommandResult:
    if bit_depth is not None and bit_depth not in (16, 24, 32):
        raise CLIError("--bit-depth must be 16, 24 or 32", ExitCode.USAGE)
    if ogg_quality is not None and not 0 <= ogg_quality <= 10:
        raise CLIError("--ogg-quality must be between 0 and 10", ExitCode.USAGE)
    with _client(connection) as client:
        payload = client.export_sound(
            path,
            out,
            format=format,
            sample_rate=sample_rate,
            bit_depth=bit_depth,
            ogg_quality=ogg_quality,
            start=start_sec,
            end=end_sec,
            processing=processing,
        )
    written = out
    if isinstance(payload, Mapping):
        candidate = payload.get("destPath") or payload.get("path")
        if isinstance(candidate, str) and candidate:
            written = Path(candidate)
    data = {"out": str(written), "source": path, "server": payload}
    return CommandResult(data=data, human=f"Wrote {written}", artifacts=[str(written)])


def slip_install_impl(
    *,
    connection: Path | None = None,
    project_dir: Path = Path("."),
    config: Path | None = None,
    timeout_ms: int = 120_000,
    dry_run: bool = False,
) -> CommandResult:
    from ...samples.slip_sound import install_opencode_mcp

    with _client(connection) as client:
        info = client.connection
        data = install_opencode_mcp(
            info,
            project_dir=project_dir,
            config_path=config,
            timeout_ms=timeout_ms,
            dry_run=dry_run,
        )
    if dry_run:
        verb = "Would configure"
    elif data["changed"]:
        verb = "Configured"
    else:
        verb = "Already configured"
    human = [
        f"{verb} slip-sound MCP in {data['config_path']}",
        f"  url: {data['url']}  token source: {data['connection_source']}",
        "  token rotates per Slip Sound launch; re-run `tk slip-sound install` after a restart",
    ]
    gitignore = data.get("gitignore")
    if isinstance(gitignore, dict) and gitignore.get("updated"):
        action = "Would add" if dry_run else "Added"
        human.append(
            f"  {action} {gitignore['entry']} to {gitignore['path']} (keeps the bearer token untracked)"
        )
    return CommandResult(
        data=data,
        human=human,
        artifacts=[] if dry_run else [str(data["config_path"])],
    )


# ---------------------------------------------------------------------------
# Typer commands
# ---------------------------------------------------------------------------
@slip_sound_app.command("status")
def slip_status(
    connection: ConnectionOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Show the running Slip Sound library status."""
    run_command("slip-sound status", lambda: slip_status_impl(connection), fmt=fmt, as_json=as_json)


@slip_sound_app.command("recent")
def slip_recent(
    connection: ConnectionOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """List recently opened Slip Sound libraries."""
    run_command("slip-sound recent", lambda: slip_recent_impl(connection), fmt=fmt, as_json=as_json)


@slip_sound_app.command("open")
def slip_open(
    folder: Annotated[Path, typer.Argument(help="Library folder to open.")],
    connection: ConnectionOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Open or switch the Slip Sound library folder."""
    run_command(
        "slip-sound open", lambda: slip_open_impl(folder, connection), fmt=fmt, as_json=as_json
    )


@slip_sound_app.command("reindex")
def slip_reindex(
    connection: ConnectionOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Reindex the currently open Slip Sound library."""
    run_command(
        "slip-sound reindex", lambda: slip_reindex_impl(connection), fmt=fmt, as_json=as_json
    )


@slip_sound_app.command("categories")
def slip_categories(
    connection: ConnectionOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """List Slip Sound categories with sound counts."""
    run_command(
        "slip-sound categories",
        lambda: slip_categories_impl(connection),
        fmt=fmt,
        as_json=as_json,
    )


@slip_sound_app.command("search")
def slip_search(
    query: Annotated[str, typer.Argument(help="Search text (per-word match).")] = "",
    category: Annotated[str | None, typer.Option("--category")] = None,
    subcategory: Annotated[str | None, typer.Option("--subcategory")] = None,
    folder: Annotated[str | None, typer.Option("--folder")] = None,
    channels: Annotated[int | None, typer.Option("--channels", min=1)] = None,
    min_duration_sec: Annotated[float | None, typer.Option("--min-duration-sec", min=0)] = None,
    max_duration_sec: Annotated[float | None, typer.Option("--max-duration-sec", min=0)] = None,
    favorite: Annotated[bool, typer.Option("--favorite", help="Only favorites.")] = False,
    limit: Annotated[int, typer.Option("--limit", min=1, max=200)] = 50,
    offset: Annotated[int, typer.Option("--offset", min=0)] = 0,
    connection: ConnectionOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Search the open Slip Sound library."""
    run_command(
        "slip-sound search",
        lambda: slip_search_impl(
            query,
            category=category,
            subcategory=subcategory,
            folder=folder,
            channels=channels,
            min_duration_sec=min_duration_sec,
            max_duration_sec=max_duration_sec,
            favorite=favorite,
            limit=limit,
            offset=offset,
            connection=connection,
        ),
        fmt=fmt,
        as_json=as_json,
    )


@slip_sound_app.command("uncategorized")
def slip_uncategorized(
    page: Annotated[int, typer.Option("--page", min=1)] = 1,
    page_size: Annotated[int, typer.Option("--page-size", min=1, max=200)] = 25,
    connection: ConnectionOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """List uncategorized sounds page by page."""
    run_command(
        "slip-sound uncategorized",
        lambda: slip_uncategorized_impl(page=page, page_size=page_size, connection=connection),
        fmt=fmt,
        as_json=as_json,
    )


@slip_sound_app.command("get")
def slip_get(
    path: Annotated[str, typer.Argument(help="Sound path from `tk slip-sound search`.")],
    connection: ConnectionOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Show metadata for one Slip Sound sound."""
    run_command("slip-sound get", lambda: slip_get_impl(path, connection), fmt=fmt, as_json=as_json)


@slip_sound_app.command("set-category")
def slip_set_category(
    path: Annotated[str, typer.Argument(help="Sound path.")],
    category: Annotated[str, typer.Argument(help="Category name.")],
    subcategory: Annotated[str | None, typer.Option("--subcategory")] = None,
    connection: ConnectionOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Assign a manual category (and optional subcategory) to a sound."""
    run_command(
        "slip-sound set-category",
        lambda: slip_set_category_impl(
            path, category, subcategory=subcategory, connection=connection
        ),
        fmt=fmt,
        as_json=as_json,
    )


@slip_sound_app.command("clear-category")
def slip_clear_category(
    path: Annotated[str, typer.Argument(help="Sound path.")],
    connection: ConnectionOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Clear a sound's category back to Uncategorized."""
    run_command(
        "slip-sound clear-category",
        lambda: slip_clear_category_impl(path, connection),
        fmt=fmt,
        as_json=as_json,
    )


@slip_sound_app.command("toggle-favorite")
def slip_toggle_favorite(
    path: Annotated[str, typer.Argument(help="Sound path.")],
    connection: ConnectionOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Toggle a sound's favorite flag."""
    run_command(
        "slip-sound toggle-favorite",
        lambda: slip_toggle_favorite_impl(path, connection),
        fmt=fmt,
        as_json=as_json,
    )


@slip_sound_app.command("reveal")
def slip_reveal(
    path: Annotated[str, typer.Argument(help="Sound path.")],
    connection: ConnectionOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Reveal a sound in the system file manager."""
    run_command(
        "slip-sound reveal", lambda: slip_reveal_impl(path, connection), fmt=fmt, as_json=as_json
    )


@slip_sound_app.command("export")
def slip_export(
    path: Annotated[str, typer.Argument(help="Sound path to export.")],
    out: Annotated[Path, typer.Option("--out", "-o", help="Destination audio path.")],
    format: Annotated[
        str | None, typer.Option("--format", help="Output format: wav or ogg.")
    ] = None,
    sample_rate: Annotated[int | None, typer.Option("--sample-rate", min=1000, max=192000)] = None,
    bit_depth: Annotated[int | None, typer.Option("--bit-depth")] = None,
    ogg_quality: Annotated[float | None, typer.Option("--ogg-quality")] = None,
    start_sec: Annotated[float | None, typer.Option("--start-sec", min=0)] = None,
    end_sec: Annotated[float | None, typer.Option("--end-sec", min=0)] = None,
    reverse: Annotated[bool, typer.Option("--reverse")] = False,
    mono: Annotated[bool, typer.Option("--mono")] = False,
    speed: Annotated[float | None, typer.Option("--speed")] = None,
    speed_mode: Annotated[
        str | None, typer.Option("--speed-mode", help="varispeed or stretch.")
    ] = None,
    pitch_semitones: Annotated[float | None, typer.Option("--pitch-semitones")] = None,
    fade_in_sec: Annotated[float | None, typer.Option("--fade-in-sec", min=0)] = None,
    fade_out_sec: Annotated[float | None, typer.Option("--fade-out-sec", min=0)] = None,
    fade_curve: Annotated[
        str | None, typer.Option("--fade-curve", help="linear, exp, log or scurve.")
    ] = None,
    gain_db: Annotated[float | None, typer.Option("--gain-db")] = None,
    normalize_peak_db: Annotated[float | None, typer.Option("--normalize-peak-db")] = None,
    normalize_lufs: Annotated[float | None, typer.Option("--normalize-lufs")] = None,
    true_peak_db: Annotated[float | None, typer.Option("--true-peak-db")] = None,
    connection: ConnectionOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Export a sound (optionally trimmed/resampled/processed) to WAV or OGG."""

    def impl() -> CommandResult:
        processing = _export_processing(
            reverse=reverse,
            mono=mono,
            speed=speed,
            speed_mode=speed_mode,
            pitch_semitones=pitch_semitones,
            fade_in_sec=fade_in_sec,
            fade_out_sec=fade_out_sec,
            fade_curve=fade_curve,
            gain_db=gain_db,
            normalize_peak_db=normalize_peak_db,
            normalize_lufs=normalize_lufs,
            true_peak_db=true_peak_db,
        )
        return slip_export_impl(
            path,
            out,
            format=format,
            sample_rate=sample_rate,
            bit_depth=bit_depth,
            ogg_quality=ogg_quality,
            start_sec=start_sec,
            end_sec=end_sec,
            processing=processing,
            connection=connection,
        )

    run_command("slip-sound export", impl, fmt=fmt, as_json=as_json)


@slip_sound_app.command("install")
def slip_install(
    connection: ConnectionOption = None,
    project_dir: Annotated[
        Path, typer.Option("--project-dir", help="Project root containing .opencode/.")
    ] = Path("."),
    config: Annotated[
        Path | None,
        typer.Option(
            "--config", help="Exact OpenCode config path (default: .opencode/opencode.json)."
        ),
    ] = None,
    timeout_ms: Annotated[
        int, typer.Option("--timeout-ms", min=1000, help="OpenCode MCP request timeout in ms.")
    ] = 120_000,
    dry_run: DryRunOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Install the Slip Sound MCP server entry into a project's .opencode/ config."""
    run_command(
        "slip-sound install",
        lambda: slip_install_impl(
            connection=connection,
            project_dir=project_dir,
            config=config,
            timeout_ms=timeout_ms,
            dry_run=dry_run,
        ),
        fmt=fmt,
        as_json=as_json,
    )
