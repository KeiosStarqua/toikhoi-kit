"""CLI contract tests: envelope, output modes, exit codes and deprecated aliases."""

import json
from pathlib import Path

import numpy as np
from typer.testing import CliRunner

from toikhoi_kit.cli import app
from toikhoi_kit.core import AudioBuffer

runner = CliRunner()


def _tone(path: Path, sr: int = 8000, seconds: float = 0.5) -> Path:
    t = np.arange(round(sr * seconds), dtype=np.float32) / sr
    AudioBuffer((0.3 * np.sin(2 * np.pi * 220 * t))[None, :], sr).save(path)
    return path


def _json(result):
    return json.loads(result.stdout)


def _data(result):
    return _json(result)["data"]


def test_version_and_rhythm_list():
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert "toikhoi-kit" in result.stdout

    result = runner.invoke(app, ["version", "--json"])
    assert result.exit_code == 0
    envelope = _json(result)
    assert envelope["schema_version"] == "1.0"
    assert envelope["command"] == "version"
    assert envelope["status"] == "ok"
    assert envelope["data"]["version"]

    result = runner.invoke(app, ["rhythm", "preset", "list", "--json"])
    assert result.exit_code == 0
    envelope = _json(result)
    assert envelope["command"] == "rhythm preset list"
    assert "bedroom_pop" in envelope["data"]

    # Deprecated alias keeps the old raw payload shape.
    result = runner.invoke(app, ["rhythm", "list"])
    assert result.exit_code == 0
    assert "bedroom_pop" in json.loads(result.stdout)
    assert "schema_version" not in json.loads(result.stdout)


def test_audio_inspect_and_normalize(tmp_path):
    wav = _tone(tmp_path / "tone.wav")
    result = runner.invoke(app, ["audio", "inspect", str(wav), "--json"])
    assert result.exit_code == 0
    envelope = _json(result)
    assert envelope["schema_version"] == "1.0"
    assert envelope["command"] == "audio inspect"
    assert envelope["status"] == "ok"
    assert envelope["data"]["sample_rate"] == 8000
    assert envelope["warnings"] == []
    assert envelope["artifacts"] == []

    out = tmp_path / "norm.wav"
    result = runner.invoke(
        app, ["audio", "normalize", str(wav), "--out", str(out), "--target-db", "-1"]
    )
    assert result.exit_code == 0 and out.is_file()
    assert _json(result)["artifacts"] == [str(out)]
    result = runner.invoke(app, ["audio", "inspect", str(out), "--json"])
    assert result.exit_code == 0
    assert _data(result)["peak_db"] == -1.0


def test_harmony_validate_exit_codes(tmp_path):
    chords = tmp_path / "chords.yaml"
    chords.write_text("key: C major\nchords: [C, G, Am, F]\n", encoding="utf-8")
    result = runner.invoke(app, ["harmony", "validate", str(chords)])
    assert result.exit_code == 0
    envelope = _json(result)
    assert envelope["status"] == "ok"
    assert envelope["data"]["ok"] is True

    bad = tmp_path / "bad.yaml"
    bad.write_text("key: C major\nchords: [C, NotAChord]\n", encoding="utf-8")
    result = runner.invoke(app, ["harmony", "validate", str(bad)])
    assert result.exit_code == 4
    envelope = _json(result)
    assert envelope["status"] == "failed"
    assert envelope["data"]["ok"] is False
    assert envelope["warnings"]


def test_output_mode_follows_herdr_core(tmp_path, monkeypatch):
    chords = tmp_path / "chords.yaml"
    chords.write_text("key: C major\nchords: [C, G, Am, F]\n", encoding="utf-8")

    # Piped stdout (agent/script) is JSON envelope even without --json.
    piped = runner.invoke(app, ["harmony", "validate", str(chords)])
    assert piped.exit_code == 0 and _json(piped)["data"]["ok"] is True

    # --format text forces the human view even when stdout is piped.
    text = runner.invoke(app, ["harmony", "validate", str(chords), "--format", "text"])
    assert text.exit_code == 0 and "OK" in text.stdout
    assert "schema_version" not in text.stdout

    # A TTY gets the human view; --json and --format json force JSON there too.
    monkeypatch.setattr("toikhoi_kit.cli.output._stdout_is_tty", lambda: True)
    human = runner.invoke(app, ["harmony", "validate", str(chords)])
    assert human.exit_code == 0 and "OK" in human.stdout
    forced = runner.invoke(app, ["harmony", "validate", str(chords), "--json"])
    assert forced.exit_code == 0 and _json(forced)["data"]["ok"] is True
    formatted = runner.invoke(app, ["harmony", "validate", str(chords), "--format", "json"])
    assert formatted.exit_code == 0 and _json(formatted)["command"] == "harmony validate"


def test_rhythm_render_and_sample_registry(tmp_path):
    wav = tmp_path / "drums.wav"
    midi = tmp_path / "drums.mid"
    result = runner.invoke(
        app,
        [
            "rhythm",
            "render",
            "bedroom-pop",
            "--out",
            str(wav),
            "--bpm",
            "160",
            "--bars",
            "1",
        ],
    )
    assert result.exit_code == 0 and wav.is_file()
    assert _data(result)["out"] == str(wav)
    result = runner.invoke(
        app,
        [
            "rhythm",
            "export-midi",
            "bedroom-pop",
            "--out",
            str(midi),
            "--bpm",
            "160",
            "--bars",
            "1",
            "--no-humanize",
        ],
    )
    assert result.exit_code == 0 and midi.is_file()
    assert _data(result)["notes"] > 0

    registry = tmp_path / "registry.json"
    result = runner.invoke(
        app,
        [
            "sample",
            "add",
            str(wav),
            "--registry",
            str(registry),
            "--instrument",
            "drums",
            "--style",
            "test",
            "--tag",
            "short",
        ],
    )
    assert result.exit_code == 0
    sample_id = _data(result)["id"]
    assert _data(result)["instrument"] == "drums"

    result = runner.invoke(app, ["sample", "list", "--registry", str(registry), "--json"])
    assert result.exit_code == 0 and _data(result)[0]["id"] == sample_id

    result = runner.invoke(
        app, ["sample", "inspect", sample_id, "--registry", str(registry), "--json"]
    )
    assert result.exit_code == 0 and _data(result)["style"] == "test"

    result = runner.invoke(
        app,
        ["sample", "search", "--registry", str(registry), "--tag", "short", "--json"],
    )
    assert result.exit_code == 0 and "drums" in result.stdout


def test_arrange_validate(tmp_path):
    song = tmp_path / "song.yaml"
    song.write_text(
        "name: t\nbpm: 120\nsections:\n  intro: {bars: 4, tracks: [keys]}\n",
        encoding="utf-8",
    )
    result = runner.invoke(app, ["arrangement", "validate", str(song)])
    assert result.exit_code == 0
    assert _json(result)["command"] == "arrangement validate"
    assert _data(result)["ok"] is True

    bad = tmp_path / "bad.yaml"
    bad.write_text("name: t\nbpm: 120\nsections: []\n", encoding="utf-8")
    result = runner.invoke(app, ["arrangement", "validate", str(bad), "--format", "json"])
    assert result.exit_code == 4
    assert _data(result)["ok"] is False

    # Legacy alias keeps old raw payload and old exit code.
    result = runner.invoke(app, ["arrange", "validate", str(bad)])
    assert result.exit_code == 1
    assert json.loads(result.stdout)["ok"] is False


def test_qc_waveform_scans_and_exits_nonzero_on_click(tmp_path, monkeypatch):
    good = _tone(tmp_path / "good.wav")
    result = runner.invoke(app, ["audio", "check", str(good)])
    assert result.exit_code == 4
    envelope = _json(result)
    assert envelope["status"] == "failed"
    issues = envelope["data"]["files"][0]["issues"]
    assert any(issue["code"] == "BOUNDARY_CLICK_RISK" for issue in issues)
    assert "Potential audible click" in envelope["warnings"][0]

    faded = tmp_path / "faded.wav"
    AudioBuffer.load(good).edge_fades(20).save(faded)
    result = runner.invoke(app, ["audio", "check", str(faded)])
    assert result.exit_code == 0
    assert _data(result)["ok"] is True

    # Legacy qc waveform alias preserves raw output shape and human view.
    result = runner.invoke(app, ["qc", "waveform", str(good), "--json"])
    assert result.exit_code == 1
    assert '"start_boundary_click_risk"' in result.stdout
    result = runner.invoke(app, ["qc", "waveform", str(faded)])
    assert result.exit_code == 0
    assert json.loads(result.stdout)["summary"]["flagged"] == 0
    monkeypatch.setattr("toikhoi_kit.cli.output._stdout_is_tty", lambda: True)
    result = runner.invoke(app, ["qc", "waveform", str(faded)])
    assert result.exit_code == 0
    assert "flagged: 0" in result.stdout


def test_daw_ardour_render_timestamp_and_mute_dry_run(tmp_path, monkeypatch):
    import shutil

    from test_ardour import SESSION_XML

    from toikhoi_kit.daw.ardour import ArdourSession

    monkeypatch.setattr(
        shutil,
        "which",
        lambda name: "/usr/bin/ardour9-export" if name == "ardour9-export" else None,
    )
    session_dir = tmp_path / "demo"
    session_dir.mkdir()
    (session_dir / "demo.ardour").write_text(SESSION_XML, encoding="utf-8")
    out = tmp_path / "mix.wav"
    result = runner.invoke(
        app,
        [
            "daw",
            "ardour",
            "session",
            "render",
            str(session_dir),
            "--out",
            str(out),
            "--stamp",
            "20261218-093000",
            "--dry-run",
        ],
    )
    assert result.exit_code == 0, result.stdout
    assert "mix_20261218-093000.wav" in result.stdout
    envelope = _json(result)
    assert envelope["command"] == "daw ardour session render"
    assert envelope["data"]["dry_run"] is True
    result = runner.invoke(
        app,
        [
            "daw",
            "ardour",
            "session",
            "render",
            str(session_dir),
            "--out",
            str(out),
            "--mute",
            "Drums",
            "--no-timestamp",
            "--dry-run",
        ],
    )
    assert result.exit_code == 0, result.stdout
    assert str(out) in result.stdout

    # Legacy alias keeps working.
    result = runner.invoke(
        app,
        ["daw", "ardour", "render", str(session_dir), "--out", str(out), "--dry-run"],
    )
    assert result.exit_code == 0, result.stdout
    assert ArdourSession(session_dir).file.is_file()


def test_exit_codes_for_missing_file_and_bad_arguments(tmp_path):
    missing = tmp_path / "missing.wav"
    result = runner.invoke(app, ["audio", "inspect", str(missing)])
    assert result.exit_code == 3
    assert _json_error(result)["error"]["exit_code"] == 3

    result = runner.invoke(app, ["audio", "inspect", str(missing), "--format", "xml"])
    assert result.exit_code == 2

    result = runner.invoke(
        app, ["mix", "sidechain", str(missing), "--output", str(tmp_path / "o.wav")]
    )
    assert result.exit_code == 2


def _json_error(result):
    return json.loads(result.stderr)


def test_deprecated_aliases_keep_old_output_and_failures(tmp_path):
    wav = _tone(tmp_path / "tone.wav")
    registry = tmp_path / "registry.json"
    result = runner.invoke(app, ["sample", "ingest", str(wav), "--registry", str(registry)])
    assert result.exit_code == 0
    assert "id" in json.loads(result.stdout)
    assert "schema_version" not in json.loads(result.stdout)

    result = runner.invoke(app, ["sample", "validate", str(wav), "--registry", str(registry)])
    assert result.exit_code == 0
    assert isinstance(json.loads(result.stdout), list)

    midi = tmp_path / "drums.mid"
    result = runner.invoke(
        app,
        [
            "rhythm",
            "generate",
            "--style",
            "bedroom_pop",
            "--out",
            str(midi),
            "--bpm",
            "160",
            "--bars",
            "1",
            "--no-humanize",
        ],
    )
    assert result.exit_code == 0 and midi.is_file()
    assert "out" in json.loads(result.stdout)

    result = runner.invoke(app, ["dsp", "spectrogram", str(wav), "--out", str(tmp_path / "s.png")])
    # Dependency may be absent in a minimal environment; if present it must return old shape.
    if result.exit_code == 0:
        assert set(json.loads(result.stdout)) == {"out"}

    result = runner.invoke(
        app,
        [
            "generate",
            "sample",
            "--provider",
            "local",
            "--prompt",
            "test",
            "--bpm",
            "120",
            "--key",
            "C major",
            "--bars",
            "1",
            "--out-dir",
            str(tmp_path / "gen"),
            "--format",
            "wav",
        ],
    )
    assert result.exit_code == 0, result.stdout
    generated = json.loads(result.stdout)
    assert {"job_id", "status", "outputs"} <= set(generated)


def test_version_fast_path_skips_typer_and_audio_stack():
    import subprocess
    import sys

    code = (
        "import sys; from toikhoi_kit.cli import main; "
        "sys.argv = ['tk', '--version']; main(); "
        "assert 'typer' not in sys.modules; assert 'numpy' not in sys.modules"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], check=False, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "toikhoi-kit 0.1.0"


def test_cli_limits_numeric_threads_and_preserves_overrides(monkeypatch):
    import os

    from toikhoi_kit.cli import _limit_numeric_threads

    for name in (
        "OMP_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "MKL_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
        "VECLIB_MAXIMUM_THREADS",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPENBLAS_NUM_THREADS", "4")
    _limit_numeric_threads()
    assert os.environ["OMP_NUM_THREADS"] == "1"
    assert os.environ["OPENBLAS_NUM_THREADS"] == "4"
    assert os.environ["MKL_NUM_THREADS"] == "1"


def test_package_exports_are_lazy():
    import subprocess
    import sys

    code = (
        "import sys; "
        "import toikhoi_kit, toikhoi_kit.core, toikhoi_kit.rhythm, "
        "toikhoi_kit.samples, toikhoi_kit.vocal; "
        "heavy = ('numpy', 'scipy', 'librosa', 'pydantic', 'soundfile', 'soxr', 'mido'); "
        "assert not [m for m in heavy if m in sys.modules]"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], check=False, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr


def test_domain_help_does_not_import_audio_stack():
    import subprocess
    import sys

    domains = (
        "audio",
        "dsp",
        "vocal",
        "harmony",
        "rhythm",
        "midi",
        "sample",
        "synth",
        "arrangement",
        "mix",
        "master",
        "daw",
        "pipeline",
        "web",
        "skill",
        "slip-sound",
    )
    code = """
import sys
from typer.testing import CliRunner
from toikhoi_kit.cli import app
result = CliRunner().invoke(app, [sys.argv[1], "--help"])
assert result.exit_code == 0, result.output
heavy = (
    "numpy", "scipy", "librosa", "soundfile", "soxr", "pyloudnorm", "pedalboard",
    "music21", "mido", "pretty_midi", "yaml", "httpx",
    "toikhoi_kit.analysis", "toikhoi_kit.dsp", "toikhoi_kit.rhythm",
    "toikhoi_kit.providers", "toikhoi_kit.samples", "toikhoi_kit.mixing",
    "toikhoi_kit.mastering", "toikhoi_kit.arrangement", "toikhoi_kit.synthesis",
    "toikhoi_kit.theory", "toikhoi_kit.midi", "toikhoi_kit.daw",
)
loaded = [name for name in heavy if name in sys.modules]
assert not loaded, loaded
"""
    for domain in domains:
        result = subprocess.run(
            [sys.executable, "-c", code, domain], check=False, capture_output=True, text=True
        )
        assert result.returncode == 0, (domain, result.stderr)
