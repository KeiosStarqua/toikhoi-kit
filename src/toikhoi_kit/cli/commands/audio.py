"""`tk audio` commands: inspection, analysis, editing and spectrograms."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import typer

from ..context import audio_result, load_buffer, run_command, write_buffer
from ..errors import CLIError, ExitCode
from ..options import (
    ForceOption,
    InputFile,
    JsonFlag,
    OutputDir,
    OutputFormat,
    OutputOption,
    SampleRateOption,
)
from ..output import CommandResult

audio_app = typer.Typer(
    no_args_is_help=True,
    help="Audio inspection, analysis, editing and spectrogram rendering.",
)

_CLICK_MESSAGES = {
    "start_boundary_click_risk": ("BOUNDARY_CLICK_RISK", "abrupt start boundary"),
    "end_boundary_click_risk": ("BOUNDARY_CLICK_RISK", "abrupt end boundary"),
    "clipping": ("CLIPPING", "samples at/above the clipping threshold"),
    "dc_offset": ("DC_OFFSET", "DC offset above the limit"),
}


def audio_inspect_impl(path: Path) -> CommandResult:
    buf = load_buffer(path)
    info = {"path": str(path), **buf.info()}
    human = [f"{key}: {value}" for key, value in info.items()]
    return CommandResult(data=info, human=human)


def audio_analyze_impl(path: Path) -> CommandResult:
    from ...analysis import analyze

    buf = load_buffer(path)
    data = {"path": str(path), **analyze(buf)}
    human = [
        (
            f"duration: {data['duration']:.3f}s  sample_rate: {data['sample_rate']}  "
            f"channels: {data['channels']}"
        ),
        f"tempo: {data['tempo']:.2f} BPM  key: {data['key']}  centroid_mean: {data['centroid_mean']:.1f} Hz",
        (
            f"peak_db: {data['peak_db']:.2f}  rms_db: {data['rms_db']:.2f}  "
            f"lufs: {data['lufs']:.2f}  onsets: {len(data['onsets'])}"
        ),
    ]
    return CommandResult(data=data, human=human)


def _check_one(path: Path) -> dict[str, Any]:
    from ...analysis import waveform_report

    buf = load_buffer(path)
    rec = waveform_report(buf)
    flags = list(rec.get("flags") or [])
    issues: list[dict[str, Any]] = []
    if rec.get("empty"):
        issues.append({"code": "EMPTY_AUDIO", "severity": "warning", "message": "no audio frames"})
    elif float(rec.get("rms_dbfs", 0.0)) <= -60.0:
        issues.append({"code": "SILENCE", "severity": "warning", "message": "RMS below -60 dBFS"})
    for flag in flags:
        code, message = _CLICK_MESSAGES.get(flag, (str(flag).upper(), str(flag).replace("_", " ")))
        issues.append({"code": code, "severity": "warning", "message": message})
    return {
        "path": str(path),
        "sample_rate": rec.get("sample_rate"),
        "channels": rec.get("channels"),
        "duration_sec": rec.get("duration_seconds"),
        "peak_dbfs": rec.get("peak_dbfs"),
        "rms_dbfs": rec.get("rms_dbfs"),
        "clipping": "clipping" in flags,
        "dc_offset": rec.get("dc_offset", 0.0),
        "issues": issues,
    }


def audio_check_impl(paths: list[Path]) -> CommandResult:
    if not paths:
        raise CLIError("provide at least one audio file", ExitCode.USAGE)
    files = [_check_one(path) for path in paths]
    ok = not any(item["issues"] for item in files)
    warnings: list[str] = []
    codes = {issue["code"] for item in files for issue in item["issues"]}
    if "BOUNDARY_CLICK_RISK" in codes:
        warnings.append("Potential audible click at audio boundary")
    if "CLIPPING" in codes:
        warnings.append("Clipping detected")
    if "DC_OFFSET" in codes:
        warnings.append("DC offset detected")
    if "SILENCE" in codes or "EMPTY_AUDIO" in codes:
        warnings.append("Silent or empty audio detected")
    human: list[str] = []
    for item in files:
        issues = item["issues"]
        status = "OK" if not issues else "ISSUES: " + ", ".join(i["code"] for i in issues)
        human.append(
            f"{item['path']}: {status}  "
            f"(sr={item['sample_rate']}, ch={item['channels']}, "
            f"duration={item['duration_sec']}s, clipping={item['clipping']}, "
            f"dc_offset={item['dc_offset']})"
        )
    return CommandResult(
        data={"ok": ok, "files": files},
        human=human,
        warnings=warnings,
        status="ok" if ok else "failed",
        exit_code=0 if ok else int(ExitCode.VALIDATION),
    )


def legacy_qc_waveform_impl(
    paths: list[Path],
    *,
    start_limit: float = 0.005,
    start8_limit: float = 0.020,
    end_limit: float = 0.005,
    end8_limit: float = 0.020,
    dc_limit: float = 0.001,
) -> CommandResult:
    from ...analysis import scan_waveforms

    report = scan_waveforms(
        paths,
        start_limit=start_limit,
        start8_limit=start8_limit,
        end_limit=end_limit,
        end8_limit=end8_limit,
        dc_limit=dc_limit,
    )
    s = report["summary"]
    human = [
        (
            f"files: {s['files']}  flagged: {s['flagged']}  "
            f"start: {s['start_boundary_issues']}  end: {s['end_boundary_issues']}  "
            f"clipping: {s['clipping']}  dc: {s['dc_offset']}"
        )
    ]
    for item in report["files"]:
        if item.get("flags"):
            human.append(
                f"  {item['path']}: {', '.join(item['flags'])} "
                f"(start={item.get('start_abs')}, end={item.get('end_abs')})"
            )
    return CommandResult(
        data=report,
        human=human,
        exit_code=0 if report["ok"] else int(ExitCode.VALIDATION),
    )


def audio_convert_impl(
    path: Path,
    out: Path,
    *,
    sample_rate: int | None = None,
    subtype: str | None = None,
    force: bool = False,
) -> CommandResult:
    buf = load_buffer(path)
    if sample_rate is not None:
        buf = buf.resample(sample_rate)
    write_buffer(buf, out, path, force=force, subtype=subtype)
    return audio_result(buf, out, extra={"source": str(path)})


def audio_resample_impl(
    path: Path, out: Path, sample_rate: int, *, force: bool = False
) -> CommandResult:
    source = load_buffer(path)
    source_sr = source.sample_rate
    buf = source.resample(sample_rate)
    write_buffer(buf, out, path, force=force)
    return audio_result(buf, out, extra={"source": str(path), "source_sample_rate": source_sr})


def audio_normalize_impl(
    path: Path, out: Path, target_db: float = -3.0, *, force: bool = False
) -> CommandResult:
    buf = load_buffer(path).normalize(target_db)
    write_buffer(buf, out, path, force=force)
    return audio_result(buf, out, extra={"source": str(path), "target_peak_dbfs": target_db})


def audio_trim_impl(
    path: Path,
    out: Path,
    *,
    start_sec: float = 0.0,
    end_sec: float | None = None,
    force: bool = False,
) -> CommandResult:
    buf = load_buffer(path).trim(start=start_sec, end=end_sec)
    write_buffer(buf, out, path, force=force)
    return audio_result(
        buf,
        out,
        extra={"source": str(path), "start_sec": start_sec, "end_sec": end_sec},
    )


def audio_split_impl(
    path: Path,
    output_dir: Path,
    *,
    count: int | None = None,
    duration_sec: float | None = None,
) -> CommandResult:
    if count is not None and duration_sec is not None:
        raise CLIError("pass either --count or --duration-sec, not both", ExitCode.USAGE)
    if count is None and duration_sec is None:
        count = 4
    if count is not None and count < 1:
        raise CLIError("--count must be >= 1", ExitCode.USAGE)
    if duration_sec is not None and duration_sec <= 0:
        raise CLIError("--duration-sec must be > 0", ExitCode.USAGE)
    buf = load_buffer(path)
    if buf.frames == 0:
        raise CLIError("cannot split empty audio", ExitCode.VALIDATION)
    spans: list[tuple[int, int]] = []
    if count is not None:
        if count > buf.frames:
            raise CLIError("--count cannot exceed number of frames", ExitCode.USAGE)
        for i in range(count):
            a = round(i * buf.frames / count)
            b = round((i + 1) * buf.frames / count)
            if b > a:
                spans.append((a, b))
    else:
        if duration_sec is None:
            raise CLIError("--duration-sec is required when --count is omitted", ExitCode.USAGE)
        step = max(1, round(float(duration_sec) * buf.sample_rate))
        for start in range(0, buf.frames, step):
            spans.append((start, min(buf.frames, start + step)))
    from ...core import AudioBuffer

    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for i, (a, b) in enumerate(spans, start=1):
        clip = AudioBuffer(buf.data[:, a:b].copy(), buf.sample_rate)
        dst = output_dir / f"{path.stem}_{i:02d}.wav"
        write_buffer(clip, dst)
        written.append(str(dst))
    return CommandResult(
        data={"clips": written, "count": len(written), "source": str(path)},
        human=[f"Wrote {len(written)} block(s) to {output_dir}", *[f"  {p}" for p in written]],
        artifacts=written,
    )


def audio_concat_impl(files: list[Path], out: Path, *, force: bool = False) -> CommandResult:
    import numpy as np

    from ...core import AudioBuffer

    if not files:
        raise CLIError("provide at least one input audio file", ExitCode.USAGE)
    buffers = [load_buffer(path) for path in files]
    target_sr = max(buf.sample_rate for buf in buffers)
    buffers = [buf if buf.sample_rate == target_sr else buf.resample(target_sr) for buf in buffers]
    if any(buf.channels > 2 for buf in buffers):
        raise CLIError("concat supports mono or stereo audio only", ExitCode.USAGE)
    use_stereo = any(buf.channels == 2 for buf in buffers)
    aligned = [(buf.to_stereo() if use_stereo and buf.channels == 1 else buf) for buf in buffers]
    data = np.concatenate([buf.data for buf in aligned], axis=1)
    result = AudioBuffer(data, target_sr)
    write_buffer(result, out, files[0] if len(files) == 1 else None, force=force)
    return audio_result(result, out, extra={"sources": [str(p) for p in files]})


def audio_fade_impl(
    path: Path,
    out: Path,
    *,
    fade_in_ms: float = 10.0,
    fade_out_ms: float = 30.0,
    force: bool = False,
) -> CommandResult:
    if fade_in_ms < 0 or fade_out_ms < 0:
        raise CLIError("fade durations must be >= 0", ExitCode.USAGE)
    buf = load_buffer(path)
    result = buf
    if fade_in_ms > 0:
        result = result.fade_in(fade_in_ms)
    if fade_out_ms > 0:
        result = result.fade_out(fade_out_ms)
    write_buffer(result, out, path, force=force)
    return audio_result(
        result,
        out,
        extra={"source": str(path), "fade_in_ms": fade_in_ms, "fade_out_ms": fade_out_ms},
    )


def audio_spectrogram_impl(
    path: Path,
    out: Path,
    *,
    n_fft: int = 2048,
    hop_length: int = 512,
) -> CommandResult:
    try:
        import matplotlib

        matplotlib.use("Agg")
        import librosa
        import librosa.display
        import matplotlib.pyplot as plt
    except ImportError as exc:
        raise CLIError(f"spectrogram requires matplotlib: {exc}", ExitCode.DEPENDENCY) from exc
    buf = load_buffer(path).to_mono()
    y = buf.data[0]
    sr = buf.sample_rate
    spec = librosa.amplitude_to_db(
        abs(librosa.stft(y, n_fft=n_fft, hop_length=hop_length)), ref=1.0
    )
    fig, ax = plt.subplots(figsize=(10, 3))
    img = librosa.display.specshow(
        spec, sr=sr, hop_length=hop_length, x_axis="time", y_axis="log", ax=ax
    )
    fig.colorbar(img, ax=ax, format="%+2.0f dB")
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, bbox_inches="tight", dpi=120)
    plt.close(fig)
    return CommandResult(
        data={"out": str(out), "source": str(path)},
        human=f"Wrote {out}",
        artifacts=[str(out)],
    )


def audio_mic_benchmark_impl(
    specs: list[str],
    out: Path,
    *,
    timeline_path: Path | None = None,
) -> CommandResult:
    import json

    if not specs:
        raise CLIError("provide at least one LABEL=PATH recording", ExitCode.USAGE)
    recordings = {}
    for spec in specs:
        if "=" in spec:
            label, raw_path = spec.split("=", 1)
        else:
            raw_path = spec
            label = Path(spec).stem
        label = label.strip()
        raw_path = raw_path.strip()
        if not label or not raw_path:
            raise CLIError(
                f"invalid recording spec: {spec!r} (expected LABEL=PATH)", ExitCode.USAGE
            )
        if label in recordings:
            raise CLIError(f"duplicate recording label: {label}", ExitCode.USAGE)
        recordings[label] = load_buffer(Path(raw_path))
    timeline = None
    if timeline_path is not None:
        try:
            timeline = json.loads(timeline_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise
        except (OSError, ValueError) as exc:
            raise CLIError(f"cannot read timeline {timeline_path}: {exc}", ExitCode.USAGE) from exc
        if not isinstance(timeline, dict):
            raise CLIError(
                "timeline JSON must be an object of segment -> [start, end]", ExitCode.USAGE
            )
    from ...analysis import write_mic_benchmark_report

    result = write_mic_benchmark_report(recordings, out, timeline=timeline)
    human = []
    for label, device in result["devices"].items():
        human.append(
            f"{label}: noise_floor={device['noise_floor_dbfs']} dBFS  "
            f"snr={device['snr_db']} dB  dynamic={device['dynamic_range_db']} dB  "
            f"clipping={device['clipping']['detected']}  "
            f"objective_score={device['scores']['objective_score']}"
        )
    artifacts = list(result["artifacts"].values())
    human.append(f"Wrote {result['artifacts']['html']} and {result['artifacts']['metrics']}")
    return CommandResult(
        data=result, human=human, warnings=result.get("warnings", []), artifacts=artifacts
    )


# ---------------------------------------------------------------------------
# Typer commands
# ---------------------------------------------------------------------------
@audio_app.command("inspect")
def audio_inspect(
    path: InputFile,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Show duration, sample rate, channels and loudness/peak levels."""
    run_command("audio inspect", lambda: audio_inspect_impl(path), fmt=fmt, as_json=as_json)


@audio_app.command("analyze")
def audio_analyze(
    path: InputFile,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Estimate BPM, key, RMS and spectral features."""
    run_command("audio analyze", lambda: audio_analyze_impl(path), fmt=fmt, as_json=as_json)


@audio_app.command("check")
def audio_check(
    paths: Annotated[list[Path], typer.Argument(help="Audio file(s) to check.")],
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Check clipping, DC offset, silence and abrupt boundary clicks."""
    run_command("audio check", lambda: audio_check_impl(paths), fmt=fmt, as_json=as_json)


@audio_app.command("convert")
def audio_convert(
    path: InputFile,
    out: OutputOption,
    sample_rate: SampleRateOption = None,
    subtype: Annotated[str | None, typer.Option("--subtype", help="Output audio subtype.")] = None,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Convert an audio file's container/codec (format inferred from output extension)."""
    run_command(
        "audio convert",
        lambda: audio_convert_impl(
            path, out, sample_rate=sample_rate, subtype=subtype, force=force
        ),
        fmt=fmt,
        as_json=as_json,
    )


@audio_app.command("resample")
def audio_resample(
    path: InputFile,
    out: OutputOption,
    sample_rate: Annotated[
        int, typer.Option("--sample-rate", min=1, help="Target sample rate in Hz.")
    ],
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Resample audio to a new sample rate."""
    run_command(
        "audio resample",
        lambda: audio_resample_impl(path, out, sample_rate, force=force),
        fmt=fmt,
        as_json=as_json,
    )


@audio_app.command("normalize")
def audio_normalize(
    path: InputFile,
    out: OutputOption,
    target_db: Annotated[
        float,
        typer.Option("--target-peak-dbfs", "--target-db", "-t", help="Target peak dBFS."),
    ] = -3.0,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Peak-normalize audio to a target dBFS level."""
    run_command(
        "audio normalize",
        lambda: audio_normalize_impl(path, out, target_db, force=force),
        fmt=fmt,
        as_json=as_json,
    )


@audio_app.command("trim")
def audio_trim(
    path: InputFile,
    out: OutputOption,
    start_sec: Annotated[
        float, typer.Option("--start-sec", "--start", help="Start time in seconds.")
    ] = 0.0,
    end_sec: Annotated[
        float | None, typer.Option("--end-sec", "--end", help="End time in seconds.")
    ] = None,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Trim audio to a [start, end) time range in seconds."""
    run_command(
        "audio trim",
        lambda: audio_trim_impl(path, out, start_sec=start_sec, end_sec=end_sec, force=force),
        fmt=fmt,
        as_json=as_json,
    )


@audio_app.command("split")
def audio_split(
    path: InputFile,
    output_dir: OutputDir = Path("samples/chops"),
    count: Annotated[
        int | None, typer.Option("--count", min=1, help="Number of equal blocks.")
    ] = None,
    duration_sec: Annotated[
        float | None, typer.Option("--duration-sec", help="Block length in seconds.")
    ] = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Split audio into equal or fixed-duration blocks."""
    run_command(
        "audio split",
        lambda: audio_split_impl(path, output_dir, count=count, duration_sec=duration_sec),
        fmt=fmt,
        as_json=as_json,
    )


@audio_app.command("concat")
def audio_concat(
    files: Annotated[list[Path], typer.Argument(help="Input audio files to join in order.")],
    out: OutputOption,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Concatenate audio files sequentially."""
    run_command(
        "audio concat",
        lambda: audio_concat_impl(files, out, force=force),
        fmt=fmt,
        as_json=as_json,
    )


@audio_app.command("fade")
def audio_fade(
    path: InputFile,
    out: OutputOption,
    fade_in_ms: Annotated[
        float, typer.Option("--fade-in-ms", help="Fade-in length in milliseconds.")
    ] = 10.0,
    fade_out_ms: Annotated[
        float, typer.Option("--fade-out-ms", help="Fade-out length in milliseconds.")
    ] = 30.0,
    force: ForceOption = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Apply fade-in and/or fade-out envelopes."""
    run_command(
        "audio fade",
        lambda: audio_fade_impl(
            path, out, fade_in_ms=fade_in_ms, fade_out_ms=fade_out_ms, force=force
        ),
        fmt=fmt,
        as_json=as_json,
    )


@audio_app.command("spectrogram")
def audio_spectrogram(
    path: InputFile,
    out: OutputOption,
    n_fft: Annotated[int, typer.Option("--n-fft", min=16, help="STFT size.")] = 2048,
    hop_length: Annotated[
        int, typer.Option("--hop-length", "--hop", min=1, help="STFT hop length.")
    ] = 512,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Render a log-frequency spectrogram image."""
    run_command(
        "audio spectrogram",
        lambda: audio_spectrogram_impl(path, out, n_fft=n_fft, hop_length=hop_length),
        fmt=fmt,
        as_json=as_json,
    )


@audio_app.command("mic-benchmark")
def audio_mic_benchmark(
    specs: Annotated[
        list[str],
        typer.Argument(help="Recordings as LABEL=PATH pairs (first is the timing reference)."),
    ],
    out: Annotated[Path, typer.Option("--out", help="Directory for metrics.json, HTML and plots.")],
    timeline: Annotated[
        Path | None,
        typer.Option("--timeline", help="JSON file mapping segment names to start,end seconds."),
    ] = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Compare microphone recordings of the same vocal test and write a report."""
    run_command(
        "audio mic-benchmark",
        lambda: audio_mic_benchmark_impl(specs, out, timeline_path=timeline),
        fmt=fmt,
        as_json=as_json,
    )
