"""`tk` command line interface for toikhoi-kit."""

from __future__ import annotations

import json
import shlex
import sys
from pathlib import Path
from typing import Any, NoReturn

import typer

from .. import __version__
from ..arrangement import diff_arrangements, load_song
from ..audio import AudioBuffer
from ..core import MusicRequest
from ..dsp import Chain, HighPass, LowPass, compress
from ..mastering import analyze_master
from ..mixing import gain_stage, sidechain_duck
from ..pipeline import run_pipeline
from ..rhythm import list_presets, load_preset
from ..samples import Sample, SampleRegistry
from ..skills import (
    get_skill,
    install_command,
    list_skills,
    run_install,
    skills_text,
)
from ..theory import HarmonyEngine
from ..vocal import VocalAnalyzer

app = typer.Typer(
    no_args_is_help=True, add_completion=False, help="toikhoi-kit music production SDK."
)
audio_app = typer.Typer(no_args_is_help=True, help="Audio buffer inspection and transforms.")
vocal_app = typer.Typer(
    no_args_is_help=True, help="Vocal analysis: pitch, phrases, intensity, breath."
)
harmony_app = typer.Typer(no_args_is_help=True, help="Harmony and chord progression tools.")
rhythm_app = typer.Typer(
    no_args_is_help=True, help="Drum pattern presets, MIDI export and rendering."
)
sample_app = typer.Typer(
    no_args_is_help=True, help="Sample ingest, chopping, registry and validation."
)
dsp_app = typer.Typer(no_args_is_help=True, help="Audio DSP commands.")
arrange_app = typer.Typer(
    no_args_is_help=True, help="Arrangement YAML validation, IR build and diff."
)
daw_app = typer.Typer(no_args_is_help=True, help="DAW adapters.")
ardour_app = typer.Typer(
    no_args_is_help=True, help="Ardour session inspection and headless render."
)
generate_app = typer.Typer(no_args_is_help=True, help="AI or local music generation providers.")
mix_app = typer.Typer(no_args_is_help=True, help="Mixing helpers: gain staging, sidechain ducking.")
qc_app = typer.Typer(no_args_is_help=True, help="Quality control reports.")
pipeline_app = typer.Typer(no_args_is_help=True, help="Cached production pipeline.")
skills_app = typer.Typer(no_args_is_help=True, help="Agent skills bundled with toikhoi-kit.")

app.add_typer(audio_app, name="audio")
app.add_typer(vocal_app, name="vocal")
app.add_typer(harmony_app, name="harmony")
app.add_typer(rhythm_app, name="rhythm")
app.add_typer(sample_app, name="sample")
app.add_typer(dsp_app, name="dsp")
app.add_typer(arrange_app, name="arrange")
app.add_typer(mix_app, name="mix")
app.add_typer(qc_app, name="qc")
app.add_typer(pipeline_app, name="pipeline")
app.add_typer(generate_app, name="generate")
app.add_typer(daw_app, name="daw")
app.add_typer(skills_app, name="skills")
daw_app.add_typer(ardour_app, name="ardour")


def _stdout_is_tty() -> bool:
    return sys.stdout.isatty()


def _json_mode(as_json: bool = False) -> bool:
    # herdr-core rule: --json forces JSON, otherwise a terminal gets the human view and a pipe gets JSON.
    return as_json or not _stdout_is_tty()


def _fail(message: str, code: int = 1, *, as_json: bool = False) -> NoReturn:
    if _json_mode(as_json or "--json" in sys.argv):
        body = {"error": {"message": message}}
        typer.echo(json.dumps(body, ensure_ascii=False, default=str), err=True)
    else:
        typer.echo(f"error: {message}", err=True)
    raise typer.Exit(code)


def _print_json(data: Any) -> None:
    typer.echo(json.dumps(data, indent=2, ensure_ascii=False, default=str))


def _emit(data: Any, human: str | list[str], as_json: bool = False) -> None:
    if _json_mode(as_json):
        _print_json(data)
        return
    for line in [human] if isinstance(human, str) else human:
        typer.echo(line)


def _guard_output(src: Path, dst: Path) -> None:
    if src.exists() and dst.exists() and src.resolve() == dst.resolve():
        _fail(f"refusing to overwrite input in place: {src} (pass a different --out)")


def _write_result(buffer: AudioBuffer, dst: Path, src: Path | None = None) -> None:
    if src is not None:
        _guard_output(src, dst)
    try:
        buffer.save(dst)
    except Exception as exc:
        _fail(f"could not write {dst}: {exc}")


def _wrote(buffer: AudioBuffer, dst: Path) -> str:
    return f"Wrote {dst} ({buffer.duration:.3f}s, {buffer.sample_rate} Hz, {buffer.channels}ch)"


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"toikhoi-kit {__version__}")
        raise typer.Exit()


def _skills_callback(value: bool) -> None:
    if value:
        try:
            typer.echo(skills_text())
        except ValueError as exc:
            _fail(str(exc))
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(
        None, "--version", callback=_version_callback, is_eager=True, help="Show SDK version."
    ),
    skills: bool = typer.Option(
        None,
        "--skills",
        callback=_skills_callback,
        is_eager=True,
        help="Print the bundled agent skills as Markdown and exit.",
    ),
) -> None:
    """toikhoi-kit — programmable music production toolkit."""


# ---------------------------------------------------------------------------
# audio
# ---------------------------------------------------------------------------
@audio_app.command("inspect")
def audio_inspect(
    path: Path = typer.Argument(..., exists=True, dir_okay=False, help="Audio file."),
    as_json: bool = typer.Option(False, "--json", help="Machine-readable output."),
) -> None:
    """Show duration, sample rate, channels and loudness/peak levels."""
    try:
        buf = AudioBuffer.load(path)
    except Exception as exc:
        _fail(f"cannot load {path}: {exc}")
    info = {"path": str(path), **buf.info()}
    _emit(info, [f"{key}: {value}" for key, value in info.items()], as_json)


@audio_app.command("normalize")
def audio_normalize(
    path: Path = typer.Argument(..., exists=True, dir_okay=False),
    out: Path = typer.Option(..., "--out", "-o", help="Output WAV/FLAC path."),
    target_db: float = typer.Option(-3.0, "--target-db", "-t", help="Target peak dBFS."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Peak-normalize audio to a target dBFS (non-destructive)."""
    src = path
    try:
        buf = AudioBuffer.load(path).normalize(target_db)
    except Exception as exc:
        _fail(str(exc))
    _write_result(buf, out, src)
    _emit({"out": str(out), **buf.info()}, _wrote(buf, out), as_json)


@audio_app.command("trim")
def audio_trim(
    path: Path = typer.Argument(..., exists=True, dir_okay=False),
    out: Path = typer.Option(..., "--out", "-o"),
    start: float = typer.Option(0.0, "--start", help="Start time in seconds."),
    end: float | None = typer.Option(None, "--end", help="End time in seconds."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Trim audio to a [start, end) time range."""
    src = path
    try:
        buf = AudioBuffer.load(path).trim(start=start, end=end)
    except Exception as exc:
        _fail(str(exc))
    _write_result(buf, out, src)
    _emit({"out": str(out), **buf.info()}, _wrote(buf, out), as_json)


# ---------------------------------------------------------------------------
# vocal
# ---------------------------------------------------------------------------
def _analyze_vocal(path: Path, bpm: float | None, key: str | None):
    try:
        return VocalAnalyzer.analyze(str(path), bpm=bpm, key=key)
    except Exception as exc:
        _fail(f"vocal analysis failed: {exc}")


@vocal_app.command("analyze")
def vocal_analyze(
    path: Path = typer.Argument(..., exists=True, dir_okay=False),
    bpm: float | None = typer.Option(None, "--bpm"),
    key: str | None = typer.Option(None, "--key", help='Key, e.g. "Db major".'),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Analyze vocal pitch contour, phrases, breath, silence and intensity regions."""
    report = _analyze_vocal(path, bpm, key)
    human = [
        f"duration: {report.duration:.2f}s",
        f"phrases: {len(report.phrases)}",
        f"breath_regions: {len(report.breath_regions)}",
        f"silence_regions: {len(report.silence_regions)}",
        f"high_intensity_regions: {len(report.high_intensity_regions)}",
    ]
    for sec in report.suggested_sections:
        human.append(f"  {sec.start:.2f}-{sec.end:.2f}s: {sec.suggestion} ({sec.reason})")
    _emit(report.to_dict(), human, as_json)


@vocal_app.command("phrases")
def vocal_phrases(
    path: Path = typer.Argument(..., exists=True, dir_okay=False),
    bpm: float | None = typer.Option(None, "--bpm"),
    key: str | None = typer.Option(None, "--key"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """List detected vocal phrase regions."""
    report = _analyze_vocal(path, bpm, key)
    data = [{"start": p.start, "end": p.end} for p in report.phrases]
    human = [
        f"{i:02d}  {p['start']:.3f} - {p['end']:.3f}  ({p['end'] - p['start']:.3f}s)"
        for i, p in enumerate(data, 1)
    ]
    _emit(data, human, as_json)


@vocal_app.command("pitch")
def vocal_pitch(
    path: Path = typer.Argument(..., exists=True, dir_okay=False),
    bpm: float | None = typer.Option(None, "--bpm"),
    key: str | None = typer.Option(None, "--key"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Print vocal pitch-contour summary."""
    report = _analyze_vocal(path, bpm, key)
    contour = report.pitch_contour
    voiced = contour.hz[contour.voiced] if len(contour.voiced) else contour.hz
    summary = {
        "frames": len(contour.time),
        "voiced_frames": int(contour.voiced.sum()) if len(contour.voiced) else 0,
        "min_hz": float(voiced.min()) if len(voiced) else None,
        "max_hz": float(voiced.max()) if len(voiced) else None,
        "times": [round(float(t), 3) for t in contour.time[:10]],
        "hz": [round(float(h), 2) for h in contour.hz[:10]],
    }
    _emit(
        summary,
        f"frames: {summary['frames']}, voiced: {summary['voiced_frames']}, "
        f"range: {summary['min_hz']} .. {summary['max_hz']} Hz",
        as_json,
    )


@vocal_app.command("intensity")
def vocal_intensity(
    path: Path = typer.Argument(..., exists=True, dir_okay=False),
    bpm: float | None = typer.Option(None, "--bpm"),
    key: str | None = typer.Option(None, "--key"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """List high-intensity vocal regions (scream/peak candidates; confirm by ear)."""
    report = _analyze_vocal(path, bpm, key)
    data = [
        {"start": r.start, "end": r.end, "score": r.score} for r in report.high_intensity_regions
    ]
    human = [
        f"{i:02d}  {r['start']:.3f} - {r['end']:.3f}  score={r['score']}"
        for i, r in enumerate(data, 1)
    ]
    _emit(data, human, as_json)


# ---------------------------------------------------------------------------
# harmony
# ---------------------------------------------------------------------------
@harmony_app.command("validate")
def harmony_validate(
    file: Path | None = typer.Argument(
        None, exists=True, dir_okay=False, help="YAML/JSON chords file."
    ),
    chords: str | None = typer.Option(None, "--chords", help="Comma-separated chord symbols."),
    key: str | None = typer.Option(None, "--key", help='Key, e.g. "Db major".'),
    bpm: float = typer.Option(120.0, "--bpm"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Validate a chord progression against a key."""
    import yaml

    chord_list: list[str] = []
    file_key: str | None = None
    if file is not None:
        try:
            data = yaml.safe_load(file.read_text(encoding="utf-8"))
        except Exception as exc:
            _fail(f"cannot read {file}: {exc}")
        if isinstance(data, list):
            chord_list = [str(c) for c in data]
        elif isinstance(data, dict):
            raw = data.get("chords") or []
            chord_list = [str(c) for c in raw] if isinstance(raw, list) else []
            file_key = data.get("key")
        else:
            _fail("chords file must be a YAML list or mapping with 'chords'")
    if chords:
        chord_list = [c.strip() for c in chords.split(",") if c.strip()]
    if not chord_list:
        _fail("provide a chords file or --chords 'C, G, Am, F'")
    engine = HarmonyEngine(key=key or file_key or "C major", bpm=bpm)
    report = engine.validate_progression(chord_list)
    data = {
        "ok": report.ok,
        "key": report.key,
        "items": [
            {
                "symbol": i.symbol,
                "degree": i.degree_label,
                "diatonic": i.diatonic,
                "notes": i.notes,
                "issues": i.issues,
            }
            for i in report.items
        ],
        "issues": report.issues,
    }
    human = [f"{'OK' if report.ok else 'INVALID'}  key={report.key}"]
    for item in report.items:
        suffix = "" if item.diatonic else "  (non-diatonic)"
        human.append(f"  {item.symbol:<10} {item.degree_label:<6}{suffix}")
        for issue in item.issues:
            human.append(f"    - {issue}")
    for issue in report.issues:
        human.append(f"  issue: {issue}")
    _emit(data, human, as_json)
    if not report.ok:
        raise typer.Exit(1)


@harmony_app.command("suggest")
def harmony_suggest(
    key: str = typer.Option("C major", "--key"),
    bars: int = typer.Option(4, "--bars", min=1),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Suggest a diatonic chord progression in a key."""
    engine = HarmonyEngine(key=key)
    progression = engine.suggest_chords(bars=bars)
    _emit({"key": key, "bars": bars, "chords": progression}, " | ".join(progression), as_json)


# ---------------------------------------------------------------------------
# rhythm
# ---------------------------------------------------------------------------
def _pattern(style: str, bpm: float | None, bars: int | None, seed: int, humanize: bool):
    name = style.replace("-", "_")
    try:
        pattern = load_preset(name, bpm=bpm, bars=bars)
    except Exception as exc:
        _fail(f"{exc} (available: {', '.join(list_presets())})")
    if humanize:
        pattern = pattern.humanize(seed=seed)
    return pattern


@rhythm_app.command("list")
def rhythm_list(as_json: bool = typer.Option(False, "--json")) -> None:
    """List built-in drum pattern presets."""
    presets = list_presets()
    _emit(presets, list(presets), as_json)


@rhythm_app.command("generate")
def rhythm_generate(
    out: Path = typer.Option(..., "--out", "-o", help="Output MIDI file."),
    style: str = typer.Option("bedroom_pop", "--style", help="Pattern preset name."),
    bpm: float | None = typer.Option(None, "--bpm"),
    bars: int | None = typer.Option(None, "--bars"),
    seed: int = typer.Option(0, "--seed"),
    humanize: bool = typer.Option(True, "--humanize/--no-humanize"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Generate a drum pattern MIDI file from a preset."""
    pattern = _pattern(style, bpm, bars, seed, humanize)
    try:
        path = pattern.export_midi(out)
    except Exception as exc:
        _fail(str(exc))
    notes = len(pattern.events())
    _emit(
        {"out": str(path), "notes": notes, "bpm": pattern.bpm, "bars": pattern.bars},
        f"Wrote {path} ({notes} notes, {pattern.bpm} BPM, {pattern.bars} bars)",
        as_json,
    )


@rhythm_app.command("render")
def rhythm_render(
    style: str = typer.Option("bedroom_pop", "--style"),
    out: Path = typer.Option(..., "--out", "-o", help="Output WAV path."),
    bpm: float | None = typer.Option(None, "--bpm"),
    bars: int | None = typer.Option(None, "--bars"),
    seed: int = typer.Option(0, "--seed"),
    humanize: bool = typer.Option(True, "--humanize/--no-humanize"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Render a preset drum pattern to audio with deterministic synthesis."""
    pattern = _pattern(style, bpm, bars, seed, humanize)
    buf = pattern.render()
    try:
        buf.save(out)
    except Exception as exc:
        _fail(str(exc))
    _emit(
        {"out": str(out), **buf.info()},
        f"Wrote {out} ({buf.duration:.3f}s, {buf.sample_rate} Hz)",
        as_json,
    )


@rhythm_app.command("audition")
def rhythm_audition(
    style: str = typer.Option("bedroom_pop", "--style"),
    out: Path | None = typer.Option(None, "--out", "-o"),
    bpm: float | None = typer.Option(None, "--bpm"),
    bars: int | None = typer.Option(None, "--bars"),
    seed: int = typer.Option(0, "--seed"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Render a preset to a quick audition WAV (default out/audition_<style>.wav)."""
    target = out or Path("out") / f"audition_{style.replace('-', '_')}.wav"
    pattern = _pattern(style, bpm, bars, seed, True)
    pattern.render().save(target)
    _emit({"out": str(target)}, f"Wrote {target}", as_json)


# ---------------------------------------------------------------------------
# sample
# ---------------------------------------------------------------------------
DEFAULT_REGISTRY = Path("library/samples/registry.json")


@sample_app.command("ingest")
def sample_ingest(
    path: Path = typer.Argument(..., exists=True, dir_okay=False),
    registry: Path = typer.Option(DEFAULT_REGISTRY, "--registry"),
    instrument: str | None = typer.Option(None, "--instrument"),
    style: str | None = typer.Option(None, "--style"),
    tags: list[str] | None = typer.Option(None, "--tag", help="Repeatable tag."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Ingest an audio file into the metadata registry (analyzes if fields missing)."""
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
    except Exception as exc:
        _fail(f"ingest failed: {exc}")
    _emit(
        saved.model_dump(),
        [
            f"Registered {saved.id}: instrument={saved.instrument} style={saved.style} bpm={saved.bpm} key={saved.key}",
            f"Registry: {registry}",
        ],
        as_json,
    )


@sample_app.command("analyze")
def sample_analyze(
    path: Path = typer.Argument(..., exists=True, dir_okay=False),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Analyze a sample: bpm, key, transients and heuristic instrument class."""
    try:
        analysis = Sample.ingest(path).analyze()
    except Exception as exc:
        _fail(str(exc))
    _emit(analysis, [f"{key}: {value}" for key, value in analysis.items()], as_json)


@sample_app.command("chop")
def sample_chop(
    path: Path = typer.Argument(..., exists=True, dir_okay=False),
    out_dir: Path = typer.Option(Path("samples/chops"), "--out-dir"),
    mode: str = typer.Option("bars", "--mode", help="bars | equal | transients"),
    bars: int = typer.Option(1, "--bars", min=1),
    bpm: float = typer.Option(134.0, "--bpm", help="Target grid tempo for bars mode."),
    count: int | None = typer.Option(None, "--count", help="Clip count for equal mode."),
    fade_ms: float = typer.Option(2.0, "--fade-ms"),
    registry: Path | None = typer.Option(None, "--registry", help="Also register clips here."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Chop a sample into clips (bars by target BPM, equal parts, or transients)."""
    try:
        sample = Sample.ingest(path)
        kwargs: dict[str, Any] = {"mode": mode, "bars": bars, "target_bpm": bpm}
        if count is not None:
            kwargs["count"] = count
        clips = sample.chop(**kwargs)
    except Exception as exc:
        _fail(f"chop failed: {exc}")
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
    _emit(
        {"clips": written, "count": len(written)},
        [f"Wrote {len(written)} clip(s) to {out_dir}", *[f"  {p}" for p in written]],
        as_json,
    )


@sample_app.command("search")
def sample_search(
    registry: Path = typer.Option(DEFAULT_REGISTRY, "--registry"),
    instrument: str | None = typer.Option(None, "--instrument"),
    style: str | None = typer.Option(None, "--style"),
    tag: list[str] | None = typer.Option(None, "--tag"),
    text: str | None = typer.Option(None, "--text"),
    bpm: float | None = typer.Option(None, "--bpm"),
    key: str | None = typer.Option(None, "--key"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Search the sample registry by metadata."""
    try:
        reg = SampleRegistry(registry)
        results = reg.search(
            instrument=instrument, style=style, tags=tag or None, bpm=bpm, key=key, text=text
        )
    except Exception as exc:
        _fail(str(exc))
    human = (
        ["No samples matched."]
        if not results
        else [
            f"{m.id}  instrument={m.instrument} style={m.style} bpm={m.bpm} tags={m.tags} path={m.path}"
            for m in results
        ]
    )
    _emit([m.model_dump() for m in results], human, as_json)


@sample_app.command("validate")
def sample_validate(
    files: list[Path] | None = typer.Argument(None, help="Audio files to validate."),
    all_samples: bool = typer.Option(False, "--all", help="Validate every registry entry."),
    registry: Path = typer.Option(DEFAULT_REGISTRY, "--registry"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Validate samples (clipping, silence, too short)."""
    paths: list[Path] = list(files or [])
    if all_samples:
        try:
            for meta in SampleRegistry(registry).all():
                if meta.path:
                    paths.append(Path(meta.path))
        except Exception as exc:
            _fail(str(exc))
    if not paths:
        _fail("provide audio files or --all")
    report: list[dict[str, Any]] = []
    bad = 0
    for p in paths:
        try:
            issues = Sample.ingest(p).validate()
        except Exception as exc:
            issues = [f"load failed: {exc}"]
        if issues:
            bad += 1
        report.append({"path": str(p), "issues": issues})
    human = [
        f"{item['path']}: {'OK' if not item['issues'] else 'ISSUES: ' + '; '.join(item['issues'])}"
        for item in report
    ]
    _emit(report, human, as_json)
    if bad:
        raise typer.Exit(1)


# ---------------------------------------------------------------------------
# dsp
# ---------------------------------------------------------------------------
@dsp_app.command("compress")
def dsp_compress(
    path: Path = typer.Argument(..., exists=True, dir_okay=False),
    out: Path = typer.Option(..., "--out", "-o"),
    threshold_db: float = typer.Option(-18.0, "--threshold-db"),
    ratio: float = typer.Option(3.0, "--ratio"),
    attack_ms: float = typer.Option(15.0, "--attack-ms"),
    release_ms: float = typer.Option(120.0, "--release-ms"),
    makeup_db: float = typer.Option(0.0, "--makeup-db"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Compress an audio file."""
    src = path
    try:
        result = compress(
            AudioBuffer.load(path),
            threshold_db=threshold_db,
            ratio=ratio,
            attack_ms=attack_ms,
            release_ms=release_ms,
            makeup_db=makeup_db,
        )
    except Exception as exc:
        _fail(str(exc))
    _write_result(result, out, src)
    _emit({"out": str(out), **result.info()}, _wrote(result, out), as_json)


@dsp_app.command("filter")
def dsp_filter(
    path: Path = typer.Argument(..., exists=True, dir_okay=False),
    out: Path = typer.Option(..., "--out", "-o"),
    lowpass: float | None = typer.Option(None, "--lowpass", help="Low-pass cutoff Hz."),
    highpass: float | None = typer.Option(None, "--highpass", help="High-pass cutoff Hz."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Apply high-pass and/or low-pass filters."""
    if lowpass is None and highpass is None:
        _fail("provide --lowpass and/or --highpass")
    chain: list[Any] = []
    if highpass is not None:
        chain.append(HighPass(highpass))
    if lowpass is not None:
        chain.append(LowPass(lowpass))
    src = path
    try:
        result = Chain(chain).process(AudioBuffer.load(path))
    except Exception as exc:
        _fail(str(exc))
    _write_result(result, out, src)
    _emit({"out": str(out), **result.info()}, _wrote(result, out), as_json)


@dsp_app.command("spectrogram")
def dsp_spectrogram(
    path: Path = typer.Argument(..., exists=True, dir_okay=False),
    out: Path = typer.Option(..., "--out", "-o", help="Output PNG/SVG path."),
    n_fft: int = typer.Option(2048, "--n-fft"),
    hop_length: int = typer.Option(512, "--hop"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Render a log-frequency spectrogram image."""
    try:
        import matplotlib

        matplotlib.use("Agg")
        import librosa
        import librosa.display
        import matplotlib.pyplot as plt

        buf = AudioBuffer.load(path).to_mono()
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
    except Exception as exc:
        _fail(f"spectrogram failed: {exc}")
    _emit({"out": str(out)}, f"Wrote {out}", as_json)


# ---------------------------------------------------------------------------
# arrange
# ---------------------------------------------------------------------------
def _load_song_or_fail(path: Path):
    try:
        return load_song(path)
    except Exception as exc:
        _fail(f"cannot load arrangement {path}: {exc}")


@arrange_app.command("inspect")
def arrange_inspect(
    path: Path = typer.Argument(..., exists=True, dir_okay=False),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Inspect an arrangement YAML and print its IR summary."""
    song = _load_song_or_fail(path)
    ir = song.to_ir()
    data = ir.model_dump() if hasattr(ir, "model_dump") else dict(ir)
    data["issues"] = song.validate()
    human = [f"name: {song.name}  bpm: {song.bpm}  key: {song.key}  total_bars: {song.total_bars}"]
    for sec in data.get("sections", []):
        human.append(
            f"  {sec.get('name'):<12} bars={sec.get('bars')} start_bar={sec.get('start_bar')} "
            f"tracks={','.join(sec.get('tracks', []))}"
        )
    if data["issues"]:
        human.append("issues:")
        for issue in data["issues"]:
            human.append(f"  - {issue}")
    _emit(data, human, as_json)


@arrange_app.command("validate")
def arrange_validate(
    path: Path = typer.Argument(..., exists=True, dir_okay=False),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Validate an arrangement YAML file."""
    song = _load_song_or_fail(path)
    issues = song.validate()
    if not issues:
        human = [f"OK  {path} ({song.total_bars} bars, {len(song.tracks)} tracks)"]
    else:
        human = [f"INVALID  {path}", *[f"  - {issue}" for issue in issues]]
    _emit({"ok": not issues, "issues": issues}, human, as_json)
    if issues:
        raise typer.Exit(1)


@arrange_app.command("diff")
def arrange_diff(
    a: Path = typer.Argument(..., exists=True, dir_okay=False),
    b: Path = typer.Argument(..., exists=True, dir_okay=False),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Diff two arrangement YAML files."""
    changes = diff_arrangements(_load_song_or_fail(a), _load_song_or_fail(b))
    _emit(changes, list(changes) if changes else "No differences.", as_json)


@arrange_app.command("build")
def arrange_build(
    path: Path = typer.Argument(..., exists=True, dir_okay=False),
    out: Path | None = typer.Option(None, "--out", "-o", help="Output IR JSON path."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Validate an arrangement and write its DAW-agnostic IR JSON."""
    song = _load_song_or_fail(path)
    issues = song.validate()
    if issues:
        _fail("arrangement invalid: " + "; ".join(issues))
    ir = song.to_ir()
    data = ir.model_dump() if hasattr(ir, "model_dump") else dict(ir)
    target = out or Path("out") / f"{path.stem}.ir.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    _emit({"out": str(target)}, f"Wrote {target}", as_json)


# ---------------------------------------------------------------------------
# mix
# ---------------------------------------------------------------------------
@mix_app.command("gain-stage")
def mix_gain_stage(
    files: list[Path] = typer.Argument(..., exists=True, dir_okay=False),
    target_rms_db: float = typer.Option(-18.0, "--target-rms-db"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Compute per-track gain offsets to reach a target RMS."""
    tracks: dict[str, AudioBuffer] = {}
    for p in files:
        try:
            tracks[p.stem] = AudioBuffer.load(p)
        except Exception as exc:
            _fail(f"cannot load {p}: {exc}")
    try:
        gains = gain_stage(tracks, target_rms_db=target_rms_db)
    except Exception as exc:
        _fail(str(exc))
    _emit(gains, [f"{name}: {db:+.2f} dB" for name, db in gains.items()], as_json)


@mix_app.command("sidechain")
def mix_sidechain(
    source: Path = typer.Argument(
        ..., exists=True, dir_okay=False, help="Trigger audio (e.g. kick)."
    ),
    target: Path = typer.Argument(
        ..., exists=True, dir_okay=False, help="Audio to duck (e.g. bass)."
    ),
    out: Path = typer.Option(..., "--out", "-o"),
    depth_db: float = typer.Option(-6.0, "--depth-db"),
    attack_ms: float = typer.Option(5.0, "--attack-ms"),
    release_ms: float = typer.Option(120.0, "--release-ms"),
    threshold_db: float = typer.Option(-30.0, "--threshold-db"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Duck target audio using a trigger envelope (sidechain compression)."""
    try:
        trigger = AudioBuffer.load(source)
        target_buf = AudioBuffer.load(target)
        result = sidechain_duck(
            target_buf,
            trigger,
            depth_db=depth_db,
            attack_ms=attack_ms,
            release_ms=release_ms,
            threshold_db=threshold_db,
        )
    except Exception as exc:
        _fail(str(exc))
    _write_result(result, out, target)
    _emit({"out": str(out), **result.info()}, _wrote(result, out), as_json)


# ---------------------------------------------------------------------------
# qc
# ---------------------------------------------------------------------------
@qc_app.command("audio")
def qc_audio(
    path: Path = typer.Argument(..., exists=True, dir_okay=False),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Mastering-style audio QC: LUFS, peak, true peak, clipping."""
    try:
        report = analyze_master(AudioBuffer.load(path))
    except Exception as exc:
        _fail(str(exc))
    _emit(
        report,
        [
            f"lufs: {report['lufs']:.2f}",
            f"peak_db: {report['peak_db']:.2f}",
            f"true_peak_db: {report['true_peak_db']:.2f}",
            f"clipping: {report['clipping']}",
        ],
        as_json,
    )
    if report["clipping"]:
        raise typer.Exit(1)


@qc_app.command("waveform")
def qc_waveform(
    paths: list[Path] = typer.Argument(
        ..., exists=True, help="Audio files and/or directories to scan."
    ),
    start_limit: float = typer.Option(0.005, "--start-limit"),
    start8_limit: float = typer.Option(0.020, "--start8-limit"),
    end_limit: float = typer.Option(0.005, "--end-limit"),
    end8_limit: float = typer.Option(0.020, "--end8-limit"),
    dc_limit: float = typer.Option(0.001, "--dc-limit"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Audit waveform edges for boundary clicks, clipping and DC offset."""
    from ..analysis import scan_waveforms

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
    for f in report["files"]:
        if f.get("flags"):
            human.append(
                f"  {f['path']}: {', '.join(f['flags'])} "
                f"(start={f.get('start_abs')}, end={f.get('end_abs')})"
            )
    _emit(report, human, as_json)
    if not report["ok"]:
        raise typer.Exit(1)


@qc_app.command("arrangement")
def qc_arrangement(
    path: Path = typer.Argument(..., exists=True, dir_okay=False),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Arrangement QC (alias for arrange validate)."""
    song = _load_song_or_fail(path)
    issues = song.validate()
    human = "OK" if not issues else "ISSUES:\n" + "\n".join(f"  - {issue}" for issue in issues)
    _emit({"ok": not issues, "issues": issues}, human, as_json)
    if issues:
        raise typer.Exit(1)


@qc_app.command("session")
def qc_session(
    path: Path = typer.Argument(..., exists=True, help="Ardour session directory or .ardour file."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Session QC summary via the Ardour adapter."""
    from ..daw.ardour import ArdourSession

    try:
        info = ArdourSession(path).inspect()
    except Exception as exc:
        _fail(str(exc))
    human = [f"name: {info.get('name')}  bpm: {info.get('bpm')}  sr: {info.get('sample_rate')}"]
    human.extend(f"  {tr}" for tr in info.get("tracks", []))
    _emit(info, human, as_json)


# ---------------------------------------------------------------------------
# pipeline
# ---------------------------------------------------------------------------
@pipeline_app.command("run")
def pipeline_run(
    config: Path = typer.Argument(..., exists=True, dir_okay=False, help="Pipeline YAML config."),
    workdir: Path | None = typer.Option(None, "--workdir"),
    force: bool = typer.Option(False, "--force", help="Re-run stages even if cached."),
    only: list[str] | None = typer.Option(None, "--only", help="Run only named stage(s)."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Run the configured production stages with stage-level caching."""
    try:
        results = run_pipeline(config, workdir=workdir, force=force, only=only)
    except Exception as exc:
        _fail(f"pipeline failed: {exc}")
    payload = [
        {"name": r.name, "status": r.status, "key": r.key, "result": r.result, "error": r.error}
        for r in results
    ]
    human: list[str] = []
    for r in results:
        human.append(f"[{r.status}] {r.name} ({r.key})")
        if r.error:
            human.append(f"  error: {r.error}")
    _emit(payload, human, as_json)
    if any(r.status == "failed" for r in results):
        raise typer.Exit(1)


# ---------------------------------------------------------------------------
# generate
# ---------------------------------------------------------------------------
@generate_app.command("sample")
def generate_sample(
    prompt: str = typer.Option(..., "--prompt"),
    provider_name: str = typer.Option("mozart", "--provider", help="mozart | local"),
    instrument: str | None = typer.Option(None, "--instrument"),
    bpm: float | None = typer.Option(None, "--bpm"),
    key: str | None = typer.Option(None, "--key"),
    bars: int | None = typer.Option(None, "--bars"),
    style: str | None = typer.Option(None, "--style"),
    out_dir: Path = typer.Option(Path("generated"), "--out-dir"),
    fmt: str = typer.Option("wav", "--format"),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Show cost/estimate without spending credits."
    ),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Generate a sample/stem via Mozart AI or the deterministic local provider."""
    request = MusicRequest(
        prompt=prompt, instrument=instrument, bpm=bpm, key=key, bars=bars, style=style
    )
    try:
        if provider_name == "local":
            from ..providers import LocalProvider

            provider = LocalProvider()
            job = provider.generate(request)
            job = provider.wait(job.id)
            paths = provider.wait_and_download(job, out_dir, fmt=fmt)
        elif provider_name == "mozart":
            from ..providers import MozartProvider

            provider = MozartProvider.from_env()
            if dry_run:
                result = provider.estimate(request)
                _emit(result, json.dumps(result, indent=2, default=str), as_json)
                return
            job = provider.generate(request)
            paths = provider.wait_and_download(job, out_dir, fmt=fmt)
        else:
            _fail(f"unknown provider {provider_name!r} (use mozart or local)")
    except Exception as exc:
        _fail(str(exc))
    _emit(
        {"job_id": job.id, "status": job.status, "outputs": [str(p) for p in paths]},
        [f"job {job.id}: {job.status}", *[f"  {p}" for p in paths]],
        as_json,
    )


# ---------------------------------------------------------------------------
# daw ardour
# ---------------------------------------------------------------------------
@ardour_app.command("inspect")
def ardour_inspect(
    path: Path = typer.Argument(..., exists=True, help="Ardour session dir or .ardour file."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Inspect an Ardour session XML file (read-only)."""
    from ..daw.ardour import ArdourSession

    try:
        info = ArdourSession(path).inspect()
    except Exception as exc:
        _fail(str(exc))
    human = [
        f"session: {info.get('name')}  bpm: {info.get('bpm')}  sample_rate: {info.get('sample_rate')}"
    ]
    for tr in info.get("tracks", []):
        human.append(
            f"  track {tr.get('name')}  kind={tr.get('kind')} muted={tr.get('muted')} "
            f"regions={tr.get('regions', tr.get('region_count'))}"
        )
    human.extend(f"  marker {mk}" for mk in info.get("markers", []))
    _emit(info, human, as_json)


@ardour_app.command("copy")
def ardour_copy(
    src: Path = typer.Argument(..., exists=True, help="Source session directory or .ardour file."),
    dst: Path = typer.Argument(..., help="New session directory (must not exist)."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Copy an Ardour session to a new version, sharing audio/peaks via symlinks."""
    from ..daw.ardour import ArdourSession, copy_session

    try:
        new_file = copy_session(src, dst)
        new_session = ArdourSession(new_file)
    except Exception as exc:
        _fail(f"session copy failed: {exc}")
    summary = new_session.inspect()["summary"]
    _emit(
        {
            "source": str(Path(src).resolve()),
            "destination": str(new_file.parent),
            "session_file": str(new_file),
            "name": new_session.name,
            "bpm": new_session.bpm,
            "sample_rate": new_session.sample_rate,
            "summary": summary,
        },
        f"Created {new_file} ({new_session.name}, {new_session.bpm:g} BPM, "
        f"{summary['track_count']} tracks, {summary['region_count']} regions); "
        f"audio and peaks shared with {Path(src).resolve()}",
        as_json,
    )


@ardour_app.command("render")
def ardour_render(
    path: Path = typer.Argument(..., exists=True, help="Ardour session dir or .ardour file."),
    out: Path = typer.Option(
        ..., "--out", "-o", help="Output WAV path (timestamp is appended unless --no-timestamp)."
    ),
    bits: int = typer.Option(24, "--bits"),
    mute: list[str] | None = typer.Option(
        None, "--mute", help="Route/bus name to mute for this render (repeatable)."
    ),
    timestamp: bool = typer.Option(
        True, "--timestamp/--no-timestamp", help="Append _YYYYMMDD-HHMMSS to the output filename."
    ),
    stamp: str | None = typer.Option(
        None, "--stamp", help="Override the timestamp postfix (testing/repro)."
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Print the render command without running."
    ),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Render an Ardour session headlessly with ardour9-export."""
    from ..daw.ardour import ArdourSession, render_session, timestamped_path

    target = timestamped_path(out, stamp) if timestamp else out
    try:
        session = ArdourSession(path)
        result = render_session(session, target, bits=bits, dry_run=dry_run, mute_routes=mute or ())
    except Exception as exc:
        _fail(str(exc))
    if dry_run:
        plan = (
            " ".join(str(part) for part in result)
            if isinstance(result, (list, tuple))
            else str(result)
        )
        _emit(
            {"dry_run": True, "out": str(target), "command": plan},
            f"Would run: {plan}",
            as_json,
        )
    else:
        _emit({"out": str(result)}, f"Wrote {result}", as_json)


# ---------------------------------------------------------------------------
# skills
# ---------------------------------------------------------------------------
@skills_app.command("list")
def skills_list(as_json: bool = typer.Option(False, "--json")) -> None:
    """List bundled agent skills with their descriptions."""
    try:
        skills = list_skills()
    except ValueError as exc:
        _fail(str(exc))
    _emit(
        [s.to_dict() for s in skills],
        [f"{skill.name}: {skill.description}" for skill in skills],
        as_json,
    )


@skills_app.command("show")
def skills_show(name: str = typer.Argument(..., help="Skill name, e.g. toikhoi-kit.")) -> None:
    """Print one bundled agent skill."""
    try:
        typer.echo(get_skill(name).content)
    except (KeyError, ValueError) as exc:
        _fail(str(exc))


@skills_app.command("install")
def skills_install(
    runtime: str = typer.Option(
        "auto", "--runtime", help="Skills CLI runner: auto (prefer bunx), bunx, or npx."
    ),
    skill: str = typer.Option("*", "--skill", help="Skill name or glob to install (default: all)."),
    agent: str | None = typer.Option(
        None, "--agent", help="Target agent for skills CLI (default: skills CLI detection)."
    ),
    force: bool = typer.Option(False, "--force", help="Reinstall skills that already exist."),
    cwd: Path | None = typer.Option(
        None, "--cwd", help="Project directory (default: current dir)."
    ),
    dry_run: bool = typer.Option(False, "--dry-run", help="Print the skills CLI command only."),
    as_json: bool = typer.Option(False, "--json", help="Forward --json to the skills CLI."),
) -> None:
    """Install bundled agent skills into the current project via bunx/npx skills."""
    root = (cwd or Path.cwd()).resolve()
    if not root.is_dir():
        _fail(f"project directory does not exist: {root}")
    try:
        cmd = install_command(
            runtime=runtime, skill=skill, agent=agent, force=force, json_output=as_json
        )
    except Exception as exc:
        _fail(str(exc))
    if dry_run:
        typer.echo(" ".join(shlex.quote(part) for part in cmd))
        return
    try:
        code = run_install(
            runtime=runtime,
            skill=skill,
            agent=agent,
            force=force,
            project_dir=root,
            json_output=as_json,
        )
    except Exception as exc:
        _fail(str(exc))
    if code != 0:
        raise typer.Exit(code)


if __name__ == "__main__":
    app()
