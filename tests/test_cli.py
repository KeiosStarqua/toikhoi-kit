"""CLI smoke tests (in-process, synthetic fixtures, no network)."""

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


def test_version_and_rhythm_list():
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert "toikhoi-kit" in result.stdout

    result = runner.invoke(app, ["rhythm", "list"])
    assert result.exit_code == 0
    assert "bedroom_pop" in result.stdout


def test_audio_inspect_and_normalize(tmp_path):
    wav = _tone(tmp_path / "tone.wav")
    result = runner.invoke(app, ["audio", "inspect", str(wav), "--json"])
    assert result.exit_code == 0
    assert '"sample_rate": 8000' in result.stdout

    out = tmp_path / "norm.wav"
    result = runner.invoke(
        app, ["audio", "normalize", str(wav), "--out", str(out), "--target-db", "-1"]
    )
    assert result.exit_code == 0 and out.is_file()
    result = runner.invoke(app, ["audio", "inspect", str(out), "--json"])
    assert '"peak_db": -1.0' in result.stdout


def test_harmony_validate_exit_codes(tmp_path):
    chords = tmp_path / "chords.yaml"
    chords.write_text("key: C major\nchords: [C, G, Am, F]\n", encoding="utf-8")
    result = runner.invoke(app, ["harmony", "validate", str(chords)])
    assert result.exit_code == 0
    assert json.loads(result.stdout)["ok"] is True

    bad = tmp_path / "bad.yaml"
    bad.write_text("key: C major\nchords: [C, NotAChord]\n", encoding="utf-8")
    result = runner.invoke(app, ["harmony", "validate", str(bad)])
    assert result.exit_code == 1
    assert json.loads(result.stdout)["ok"] is False


def test_output_mode_follows_herdr_core(tmp_path, monkeypatch):
    chords = tmp_path / "chords.yaml"
    chords.write_text("key: C major\nchords: [C, G, Am, F]\n", encoding="utf-8")

    # Piped stdout (agent/script) is JSON even without --json.
    piped = runner.invoke(app, ["harmony", "validate", str(chords)])
    assert piped.exit_code == 0 and json.loads(piped.stdout)["ok"] is True

    # A TTY gets the human view; --json forces JSON there too.
    monkeypatch.setattr("toikhoi_kit.cli._stdout_is_tty", lambda: True)
    human = runner.invoke(app, ["harmony", "validate", str(chords)])
    assert human.exit_code == 0 and "OK" in human.stdout
    forced = runner.invoke(app, ["harmony", "validate", str(chords), "--json"])
    assert forced.exit_code == 0 and json.loads(forced.stdout)["ok"] is True


def test_rhythm_render_and_sample_registry(tmp_path):
    wav = tmp_path / "drums.wav"
    midi = tmp_path / "drums.mid"
    result = runner.invoke(
        app,
        [
            "rhythm",
            "render",
            "--style",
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
    result = runner.invoke(
        app,
        [
            "rhythm",
            "generate",
            "--style",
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

    registry = tmp_path / "registry.json"
    result = runner.invoke(
        app,
        [
            "sample",
            "ingest",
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
    result = runner.invoke(app, ["arrange", "validate", str(song)])
    assert result.exit_code == 0
    assert json.loads(result.stdout)["ok"] is True


def test_qc_waveform_scans_and_exits_nonzero_on_click(tmp_path, monkeypatch):
    good = _tone(tmp_path / "good.wav")
    result = runner.invoke(app, ["qc", "waveform", str(good), "--json"])
    assert result.exit_code == 1  # _tone has abrupt boundaries
    assert '"start_boundary_click_risk"' in result.stdout
    faded = tmp_path / "faded.wav"
    AudioBuffer.load(good).edge_fades(20).save(faded)
    result = runner.invoke(app, ["qc", "waveform", str(faded)])
    assert result.exit_code == 0
    assert json.loads(result.stdout)["summary"]["flagged"] == 0
    monkeypatch.setattr("toikhoi_kit.cli._stdout_is_tty", lambda: True)
    result = runner.invoke(app, ["qc", "waveform", str(faded)])
    assert result.exit_code == 0
    assert "flagged: 0" in result.stdout


def test_daw_ardour_render_timestamp_and_mute_dry_run(tmp_path):
    # dry-run path validation uses an existing session fixture-like file
    from test_ardour import SESSION_XML

    from toikhoi_kit.daw.ardour import ArdourSession

    session_dir = tmp_path / "demo"
    session_dir.mkdir()
    (session_dir / "demo.ardour").write_text(SESSION_XML, encoding="utf-8")
    out = tmp_path / "mix.wav"
    result = runner.invoke(
        app,
        [
            "daw",
            "ardour",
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
    result = runner.invoke(
        app,
        [
            "daw",
            "ardour",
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
    assert ArdourSession(session_dir).file.is_file()
