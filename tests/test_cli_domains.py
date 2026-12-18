"""Domain CLI tests for migrated and newly exposed SDK commands."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from typer.testing import CliRunner

from toikhoi_kit.cli import app
from toikhoi_kit.core import AudioBuffer

runner = CliRunner()


def _tone(path: Path, sr: int = 8000, seconds: float = 0.5, amp: float = 0.3) -> Path:
    t = np.arange(round(sr * seconds), dtype=np.float32) / sr
    AudioBuffer((amp * np.sin(2 * np.pi * 220 * t))[None, :], sr).save(path)
    return path


def _json(result):
    return json.loads(result.stdout)


def _data(result):
    return _json(result)["data"]


def test_audio_editing_commands(tmp_path):
    wav = _tone(tmp_path / "tone.wav", sr=16000)
    out = tmp_path / "out"

    result = runner.invoke(app, ["audio", "analyze", str(wav), "--json"])
    assert result.exit_code == 0
    envelope = _json(result)
    assert envelope["command"] == "audio analyze"
    assert envelope["data"]["sample_rate"] == 16000

    for args in (
        ["audio", "convert", str(wav), "-o", str(out / "tone.flac")],
        ["audio", "resample", str(wav), "--sample-rate", "4000", "-o", str(out / "low.wav")],
        [
            "audio",
            "trim",
            str(wav),
            "--start-sec",
            "0.1",
            "--end-sec",
            "0.2",
            "-o",
            str(out / "trim.wav"),
        ],
        [
            "audio",
            "fade",
            str(wav),
            "--fade-in-ms",
            "5",
            "--fade-out-ms",
            "5",
            "-o",
            str(out / "fade.wav"),
        ],
        ["audio", "split", str(wav), "--count", "2", "--output-dir", str(out / "blocks")],
        ["audio", "concat", str(wav), str(wav), "-o", str(out / "joined.wav")],
    ):
        result = runner.invoke(app, args)
        assert result.exit_code == 0, result.stdout + result.stderr
        data = _data(result)
        if "out" in data:
            assert Path(data["out"]).is_file()
        else:
            assert data["count"] == 2
            assert all(Path(p).is_file() for p in data["clips"])
    assert AudioBuffer.load(out / "low.wav").sample_rate == 4000
    assert abs(AudioBuffer.load(out / "trim.wav").duration - 0.1) < 0.01


def test_dsp_effects_and_yaml_chain(tmp_path):
    wav = _tone(tmp_path / "tone.wav")
    out = tmp_path / "out.wav"
    result = runner.invoke(
        app,
        [
            "dsp",
            "compress",
            str(wav),
            "-o",
            str(out),
            "--threshold-db",
            "-12",
            "--ratio",
            "2",
            "--attack-ms",
            "5",
            "--release-ms",
            "50",
        ],
    )
    assert result.exit_code == 0 and out.is_file()
    assert _json(result)["command"] == "dsp compress"

    result = runner.invoke(
        app,
        [
            "dsp",
            "filter",
            str(wav),
            "--highpass-hz",
            "80",
            "--lowpass-hz",
            "3000",
            "-o",
            str(tmp_path / "f.wav"),
        ],
    )
    assert result.exit_code == 0
    result = runner.invoke(
        app, ["dsp", "gain", str(wav), "--gain-db", "-3", "-o", str(tmp_path / "g.wav")]
    )
    assert result.exit_code == 0
    result = runner.invoke(
        app, ["dsp", "pan", str(wav), "--pan", "0.5", "-o", str(tmp_path / "p.wav")]
    )
    assert result.exit_code == 0 and AudioBuffer.load(tmp_path / "p.wav").channels == 2
    result = runner.invoke(
        app,
        [
            "dsp",
            "reverb",
            str(wav),
            "--wet",
            "0.2",
            "--room",
            "0.3",
            "--seed",
            "1",
            "-o",
            str(tmp_path / "r.wav"),
        ],
    )
    assert result.exit_code == 0
    result = runner.invoke(
        app,
        [
            "dsp",
            "delay",
            str(wav),
            "--time-ms",
            "50",
            "--feedback",
            "0.2",
            "-o",
            str(tmp_path / "d.wav"),
        ],
    )
    assert result.exit_code == 0

    chain = tmp_path / "chain.yaml"
    chain.write_text(
        "chain:\n"
        "  - type: highpass\n"
        "    hz: 80\n"
        "  - type: compressor\n"
        "    threshold_db: -18\n"
        "    ratio: 3\n"
        "  - type: gain\n"
        "    db: -1\n",
        encoding="utf-8",
    )
    result = runner.invoke(app, ["dsp", "chain", "validate", "--config", str(chain), "--json"])
    assert result.exit_code == 0
    assert _data(result)["valid"] is True
    result = runner.invoke(
        app,
        ["dsp", "chain", "apply", str(wav), "--config", str(chain), "-o", str(tmp_path / "c.wav")],
    )
    assert result.exit_code == 0 and (tmp_path / "c.wav").is_file()

    bad = tmp_path / "bad.yaml"
    bad.write_text("chain:\n  - type: nope\n", encoding="utf-8")
    result = runner.invoke(app, ["dsp", "chain", "validate", "--config", str(bad)])
    assert result.exit_code == 4
    assert _data(result)["valid"] is False


def test_harmony_and_midi_commands(tmp_path):
    result = runner.invoke(app, ["harmony", "chord", "inspect", "Dbmaj7", "--json"])
    assert result.exit_code == 0
    chord = _data(result)
    assert chord["symbol"] == "Dbmaj7"
    assert chord["notes"] == ["Db", "F", "Ab", "C"]

    result = runner.invoke(app, ["harmony", "chord", "list", "--json"])
    assert result.exit_code == 0
    assert any(item["quality"] == "m7" for item in _data(result))

    result = runner.invoke(
        app,
        [
            "harmony",
            "transpose",
            "--chords",
            "C, G, Am, F",
            "--key",
            "C major",
            "--to-key",
            "Db major",
        ],
    )
    assert result.exit_code == 0
    assert _data(result)["chords"][0] == "Db"

    midi = tmp_path / "bass.mid"
    result = runner.invoke(
        app,
        [
            "harmony",
            "bassline",
            "generate",
            "--progression",
            "Db, Ab, Bbm, Gb",
            "--key",
            "Db major",
            "--bpm",
            "134",
            "-o",
            str(midi),
        ],
    )
    assert result.exit_code == 0 and midi.is_file()
    assert _data(result)["note_count"] == 4

    result = runner.invoke(
        app,
        ["harmony", "voicing", "generate", "Bbm7", "--inversion", "1", "--octave", "4", "--json"],
    )
    assert result.exit_code == 0
    assert len(_data(result)["pitches"]) == 4

    result = runner.invoke(
        app, ["harmony", "melody", "analyze", str(midi), "--key", "Db major", "--json"]
    )
    assert result.exit_code == 0
    assert _data(result)["note_count"] == 4

    result = runner.invoke(app, ["midi", "inspect", str(midi), "--json"])
    assert result.exit_code == 0
    assert abs(_data(result)["bpm"] - 134.0) < 0.1
    result = runner.invoke(app, ["midi", "validate", str(midi)])
    assert result.exit_code == 0
    assert _data(result)["ok"] is True

    notes_config = tmp_path / "notes.yaml"
    notes_config.write_text(
        "bpm: 120\nname: test\nnotes:\n"
        "  - {start: 0, duration: 1, pitch: 60, velocity: 100}\n"
        "  - {start: 1, duration: 0.5, pitch: 64}\n",
        encoding="utf-8",
    )
    created = tmp_path / "created.mid"
    result = runner.invoke(
        app, ["midi", "create", "--config", str(notes_config), "-o", str(created)]
    )
    assert result.exit_code == 0 and created.is_file()
    assert _data(result)["note_count"] == 2


def test_rhythm_presets_and_synth(tmp_path):
    result = runner.invoke(app, ["rhythm", "preset", "inspect", "bedroom-pop", "--json"])
    assert result.exit_code == 0
    assert _data(result)["event_count"] > 0
    assert _data(result)["bpm"] > 0

    out = tmp_path / "tone.wav"
    result = runner.invoke(
        app,
        [
            "synth",
            "tone",
            "--waveform",
            "sine",
            "--frequency-hz",
            "55",
            "--duration-sec",
            "0.2",
            "-o",
            str(out),
        ],
    )
    assert result.exit_code == 0 and out.is_file()
    assert _data(result)["sample_rate"] == 48000

    result = runner.invoke(
        app,
        [
            "synth",
            "note",
            "--frequency-hz",
            "220",
            "--duration-sec",
            "0.1",
            "--waveform",
            "saw",
            "-o",
            str(tmp_path / "note.wav"),
        ],
    )
    assert result.exit_code == 0
    result = runner.invoke(
        app,
        ["synth", "noise", "--duration-sec", "0.1", "--seed", "3", "-o", str(tmp_path / "n.wav")],
    )
    assert result.exit_code == 0
    result = runner.invoke(
        app,
        [
            "synth",
            "drum-hit",
            "--instrument",
            "kick",
            "--seed",
            "1",
            "-o",
            str(tmp_path / "kick.wav"),
        ],
    )
    assert result.exit_code == 0 and (tmp_path / "kick.wav").is_file()


def test_sample_generation_local_and_check(tmp_path):
    out_dir = tmp_path / "generated"
    result = runner.invoke(
        app,
        [
            "sample",
            "generate",
            "--provider",
            "local",
            "--prompt",
            "test chord",
            "--bpm",
            "120",
            "--key",
            "C major",
            "--bars",
            "1",
            "--output-dir",
            str(out_dir),
        ],
    )
    assert result.exit_code == 0, result.stdout + result.stderr
    data = _data(result)
    assert data["status"] == "succeeded"
    assert Path(data["outputs"][0]).is_file()
    assert _json(result)["artifacts"] == data["outputs"]

    wav = _tone(tmp_path / "ok.wav")
    result = runner.invoke(app, ["sample", "check", str(wav), "--json"])
    assert result.exit_code == 0
    assert _data(result)["ok"] is True


def test_sample_chop_equal(tmp_path):
    wav = _tone(tmp_path / "ok.wav")
    result = runner.invoke(
        app,
        [
            "sample",
            "chop",
            str(wav),
            "--mode",
            "equal",
            "--count",
            "2",
            "--output-dir",
            str(tmp_path / "chops"),
            "--json",
        ],
    )
    assert result.exit_code == 0, result.stdout + result.stderr
    assert _data(result)["count"] == 2


def test_arrangement_commands(tmp_path):
    arrangement = tmp_path / "song.yaml"
    result = runner.invoke(
        app,
        [
            "arrangement",
            "init",
            "-o",
            str(arrangement),
            "--bpm",
            "120",
            "--key",
            "C major",
            "--json",
        ],
    )
    assert result.exit_code == 0 and arrangement.is_file()

    arrangement.write_text(
        "name: demo\nbpm: 120\nkey: C major\n"
        "sections:\n"
        "  - name: intro\n"
        "    bars: 4\n"
        "    tracks: [keys, drums]\n"
        "    automation:\n"
        "      - {track: keys, parameter: gain_db, value: -3, bar: 2}\n"
        "  - name: chorus\n"
        "    bars: 8\n"
        "    tracks: [keys, drums, bass]\n",
        encoding="utf-8",
    )
    result = runner.invoke(app, ["arrangement", "inspect", str(arrangement), "--json"])
    assert result.exit_code == 0
    assert len(_data(result)["sections"]) == 2

    result = runner.invoke(app, ["arrangement", "section", "list", str(arrangement), "--json"])
    assert result.exit_code == 0 and len(_data(result)) == 2
    result = runner.invoke(
        app, ["arrangement", "section", "inspect", str(arrangement), "chorus", "--json"]
    )
    assert result.exit_code == 0 and _data(result)["bars"] == 8

    result = runner.invoke(app, ["arrangement", "track", "list", str(arrangement), "--json"])
    assert result.exit_code == 0
    assert {t["name"] for t in _data(result)} == {"keys", "drums", "bass"}
    result = runner.invoke(
        app, ["arrangement", "track", "inspect", str(arrangement), "bass", "--json"]
    )
    assert result.exit_code == 0 and _data(result)["sections"] == ["chorus"]

    ir = tmp_path / "song.ir.json"
    result = runner.invoke(app, ["arrangement", "build", str(arrangement), "-o", str(ir)])
    assert result.exit_code == 0 and ir.is_file()

    other = tmp_path / "song2.yaml"
    other.write_text(
        arrangement.read_text(encoding="utf-8").replace("bars: 8", "bars: 16"), encoding="utf-8"
    )
    result = runner.invoke(app, ["arrangement", "diff", str(arrangement), str(other), "--json"])
    assert result.exit_code == 0 and _data(result)


def test_mix_and_master_commands(tmp_path):
    kick = _tone(tmp_path / "kick.wav", seconds=0.5, amp=0.5)
    bass = _tone(tmp_path / "bass.wav", seconds=0.5, amp=0.2)
    result = runner.invoke(app, ["mix", "gain-stage", str(kick), str(bass), "--json"])
    assert result.exit_code == 0
    gains = _data(result)
    assert set(gains) == {"kick", "bass"}

    result = runner.invoke(app, ["mix", "analyze", str(kick), str(bass), "--json"])
    assert result.exit_code == 0
    assert set(_data(result)["tracks"]) == {"kick", "bass"}

    mix_out = tmp_path / "mix.wav"
    result = runner.invoke(app, ["mix", "render", str(kick), str(bass), "-o", str(mix_out)])
    assert result.exit_code == 0 and mix_out.is_file()

    result = runner.invoke(
        app, ["mix", "balance", str(kick), str(bass), "--output-dir", str(tmp_path / "balanced")]
    )
    assert result.exit_code == 0
    assert (tmp_path / "balanced" / "kick.wav").is_file()

    ducked = tmp_path / "ducked.wav"
    result = runner.invoke(
        app,
        ["mix", "sidechain", str(bass), "--trigger", str(kick), "-o", str(ducked)],
    )
    assert result.exit_code == 0 and ducked.is_file()
    # Legacy two-positional syntax.
    result = runner.invoke(
        app, ["mix", "sidechain", str(kick), str(bass), "-o", str(tmp_path / "ducked2.wav")]
    )
    assert result.exit_code == 0

    automation = tmp_path / "automation.yaml"
    automation.write_text(
        "points:\n  - {time: 0, value: 0}\n  - {time: 0.5, value: -6}\n", encoding="utf-8"
    )
    result = runner.invoke(
        app, ["mix", "automation", "validate", "--config", str(automation), "--json"]
    )
    assert result.exit_code == 0 and _data(result)["valid"] is True
    auto_out = tmp_path / "auto.wav"
    result = runner.invoke(
        app,
        ["mix", "automation", "apply", str(bass), "--config", str(automation), "-o", str(auto_out)],
    )
    assert result.exit_code == 0 and auto_out.is_file()

    mastered = tmp_path / "mastered.wav"
    result = runner.invoke(
        app,
        [
            "master",
            "render",
            str(mix_out),
            "--target-lufs",
            "-14",
            "--ceiling-db",
            "-1",
            "-o",
            str(mastered),
        ],
    )
    assert result.exit_code == 0 and mastered.is_file()
    result = runner.invoke(app, ["master", "analyze", str(mastered), "--json"])
    assert result.exit_code == 0
    report = _data(result)
    assert report["true_peak_db"] <= 0.0
    result = runner.invoke(app, ["master", "check", str(mastered), "--json"])
    assert result.exit_code == 0
    assert _data(result)["ok"] is True

    result = runner.invoke(
        app,
        [
            "master",
            "normalize",
            str(mix_out),
            "--target-lufs",
            "-16",
            "-o",
            str(tmp_path / "norm.wav"),
        ],
    )
    assert result.exit_code == 0
    result = runner.invoke(
        app,
        ["master", "limit", str(mix_out), "--ceiling-db", "-3", "-o", str(tmp_path / "lim.wav")],
    )
    assert result.exit_code == 0


def test_pipeline_validate_and_plan(tmp_path):
    cfg = tmp_path / "pipeline.yaml"
    cfg.write_text("seed: 1\nbpm: 120\nchords: [C, G, Am, F]\nkey: C major\n", encoding="utf-8")
    result = runner.invoke(app, ["pipeline", "validate", str(cfg), "--json"])
    assert result.exit_code == 0
    assert _data(result)["ok"] is True

    result = runner.invoke(app, ["pipeline", "plan", str(cfg), "--json"])
    assert result.exit_code == 0
    stages = {stage["name"]: stage for stage in _data(result)["stages"]}
    assert stages["harmony.validate"]["enabled"] is True
    assert stages["mix.qc"]["enabled"] is False


def test_skills_doctor_and_daw_inspection(tmp_path):
    result = runner.invoke(app, ["skill", "list", "--json"])
    assert result.exit_code == 0
    assert "toikhoi-kit" in {item["name"] for item in _data(result)}
    result = runner.invoke(app, ["skill", "show", "toikhoi-kit"])
    assert result.exit_code == 0 and result.stdout.startswith("---\n")

    result = runner.invoke(app, ["doctor", "--json"])
    assert result.exit_code == 0, result.stdout
    checks = {check["name"]: check for check in _data(result)["checks"]}
    assert checks["python>=3.12"]["ok"] is True

    from test_ardour import SESSION_XML

    session_dir = tmp_path / "demo"
    session_dir.mkdir()
    (session_dir / "demo.ardour").write_text(SESSION_XML, encoding="utf-8")
    result = runner.invoke(app, ["daw", "ardour", "session", "inspect", str(session_dir), "--json"])
    assert result.exit_code == 0 and _data(result)["name"] == "demo"
    result = runner.invoke(app, ["daw", "ardour", "session", "check", str(session_dir), "--json"])
    assert result.exit_code == 0 and _data(result)["ok"] is True
    result = runner.invoke(app, ["daw", "ardour", "track", "list", str(session_dir), "--json"])
    assert result.exit_code == 0 and len(_data(result)) == 4
    result = runner.invoke(
        app, ["daw", "ardour", "track", "inspect", str(session_dir), "Drums", "--json"]
    )
    assert result.exit_code == 0 and _data(result)["name"] == "Drums"
    result = runner.invoke(
        app, ["daw", "ardour", "region", "list", str(session_dir), "--track", "Drums", "--json"]
    )
    assert result.exit_code == 0 and len(_data(result)) == 2
    result = runner.invoke(
        app, ["daw", "ardour", "region", "inspect", str(session_dir), "loop_a", "--json"]
    )
    assert result.exit_code == 0 and _data(result)["name"] == "loop_a"
    result = runner.invoke(
        app, ["daw", "ardour", "plugin", "list", str(session_dir), "--track", "Drums", "--json"]
    )
    assert result.exit_code == 0 and _data(result)[0]["name"] == "ACE EQ"
    result = runner.invoke(
        app,
        [
            "daw",
            "ardour",
            "automation",
            "list",
            str(session_dir),
            "--track",
            "Drums",
            "--parameter",
            "gain",
            "--json",
        ],
    )
    assert result.exit_code == 0 and len(_data(result)) == 2
