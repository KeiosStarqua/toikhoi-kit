"""End-to-end DAW-aware vocal alignment tests with synthetic Ardour sessions."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
from typer.testing import CliRunner

from toikhoi_kit.cli import app
from toikhoi_kit.core import SUPERCLOCK_PER_SECOND, AudioBuffer
from toikhoi_kit.daw.ardour import (
    ArdourSession,
    analyze_track_alignment,
    apply_track_alignment,
    check_track_alignment,
    fingerprint_session,
    inspect_grid,
    restore_alignment_backup,
    run_track_alignment,
)
from toikhoi_kit.vocal.alignment import (
    AlignmentConfig,
    create_alignment_plan,
)

runner = CliRunner()
SPS = SUPERCLOCK_PER_SECOND
SR = 24000
BPM = 108
BEAT = 60.0 / BPM

SESSION_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Session version="7004" sample-rate="24000" name="demo" uuid="fixed">
  <Config>
    <Option name="audio-search-path" value="{audio}"/>
  </Config>
  <Sources>
    <Source name="vocal.wav" type="audio" id="101" channel="0" gain="1"/>
    <Source name="drums.wav" type="audio" id="102" channel="0" gain="1"/>
  </Sources>
  <Locations>
    <Location id="1400" name="session" start="a0" end="a{end_sc}" flags="IsSessionRange" locked="0"/>
  </Locations>
  <Routes>
    <Route id="1" name="Master" default-type="audio" active="1">
      <MuteMaster muted="0"/>
      <Controllable name="mute" id="2" value="0"/>
    </Route>
    <Route id="20" name="Vocal" default-type="audio" active="1">
      <MuteMaster muted="0"/>
      <Controllable name="mute" id="21" value="0"/>
    </Route>
    <Route id="30" name="Drums" default-type="audio" active="1">
      <MuteMaster muted="0"/>
      <Controllable name="mute" id="31" value="0"/>
    </Route>
  </Routes>
  <Playlists>
    <Playlist id="200" name="Vocal.1" type="audio" orig-track-id="20">
      <Region name="vocal_region" muted="0" start="a{start_sc}" length="a{length_sc}@a{position_sc}" scale-amplitude="1" id="501" type="audio" source-0="101" channels="1"{locked}/>
    </Playlist>
    <Playlist id="201" name="Drums.1" type="audio" orig-track-id="30">
      <Region name="drums_region" muted="0" start="a0" length="a{end_sc}@a0" scale-amplitude="1" id="601" type="audio" source-0="102" channels="1"/>
    </Playlist>
  </Playlists>
  <TempoMap superclocks-per-second="282240000">
    <Tempos>
      <Tempo npm="108" enpm="108" note-type="4" type="Constant" sclock="0" quarters="0:0" bbt="1|1|0"/>
    </Tempos>
    <Meters>
      <Meter note-value="4" divisions-per-bar="4" sclock="0" quarters="0:0" bbt="1|1|0"/>
    </Meters>
  </TempoMap>
</Session>
"""


def _note(freq: float, seconds: float = 0.18, sr: int = SR) -> np.ndarray:
    n = np.arange(round(seconds * sr), dtype=np.float64) / sr
    env = np.minimum(1.0, n / 0.008) * np.minimum(1.0, (seconds - n) / 0.02) * np.exp(-n * 8.0)
    wave = (
        0.5 * np.sin(2 * np.pi * freq * n)
        + 0.25 * np.sin(2 * np.pi * 2 * freq * n)
        + 0.15 * np.sin(2 * np.pi * 3 * freq * n)
    )
    return (wave * env).astype(np.float32)


def _vocal_signal(onsets: list[float], duration: float, sr: int = SR) -> AudioBuffer:
    y = np.zeros(round(duration * sr), dtype=np.float32)
    for k, t in enumerate(onsets):
        note = _note(220.0 * (1.0 + 0.2 * (k % 4)), sr=sr)
        i = round(t * sr)
        end = min(y.size, i + note.size)
        if end > i:
            y[i:end] += note[: end - i]
    return AudioBuffer(y[None, :], sr)


def _make_session(
    tmp_path: Path,
    vocal: AudioBuffer,
    *,
    position: float = 0.0,
    source_start: float = 0.0,
    duration: float | None = None,
    locked: bool = False,
    name: str = "demo",
) -> tuple[Path, Path, Path]:
    session_dir = tmp_path / name
    audio_dir = session_dir / "interchange" / name / "audiofiles"
    audio_dir.mkdir(parents=True)
    vocal.save(audio_dir / "vocal.wav")
    AudioBuffer.silence(0.5, sr=SR, channels=1).save(audio_dir / "drums.wav")
    length = vocal.duration - source_start if duration is None else duration
    end_sc = round((position + length) * SPS)
    session_file = session_dir / f"{name}.ardour"
    session_file.write_text(
        SESSION_XML.format(
            audio=str(audio_dir),
            end_sc=end_sc,
            start_sc=round(source_start * SPS),
            length_sc=round(length * SPS),
            position_sc=round(position * SPS),
            locked=' locked="1"' if locked else "",
        ),
        encoding="utf-8",
    )
    return session_dir, session_file, audio_dir


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _global_offset_session(tmp_path: Path, *, offset: float = 0.04) -> tuple[Path, Path, Path]:
    # Region placed at beat 4; source has a 0.5 s offset so source->timeline matters.
    position = 4 * BEAT
    source_start = 0.5
    source_onsets = [source_start + (k + 1) * BEAT + offset for k in range(7)]
    duration = source_start + 7 * BEAT + 0.3
    vocal = _vocal_signal(source_onsets, duration)
    return _make_session(
        tmp_path,
        vocal,
        position=position,
        source_start=source_start,
        duration=duration - source_start,
    )


def test_grid_inspect_and_analysis_use_real_session_grid(tmp_path):
    session_dir, _, _ = _global_offset_session(tmp_path)
    grid = inspect_grid(session_dir, subdivision=16)
    assert grid["bpm"] == pytest.approx(108.0)
    assert grid["time_signature"] == "4/4"
    assert grid["grid_step_seconds"] == pytest.approx(BEAT / 4)
    assert len(grid["tempo_segments"]) == 1

    report = analyze_track_alignment(session_dir, "Vocal")
    assert report["grid"]["bpm"] == pytest.approx(108.0)
    assert report["diagnosis"] == "global_offset"
    assert report["strategy"] == "SHIFT_REGION"
    assert report["confidence"] >= 0.7
    assert report["anchor_count"] >= 7
    errors = [match["error_ms"] for match in report["matches"]]
    assert float(np.median(errors)) == pytest.approx(40.0, abs=12.0)
    # Source offset conversion: timeline matches are around position + beat multiples.
    first = report["matches"][0]
    assert first["original_time_sec"] == pytest.approx(4 * BEAT + BEAT + 0.04, abs=0.03)


def test_daw_global_shift_dry_run_apply_check_restore(tmp_path):
    session_dir, session_file, audio_dir = _global_offset_session(tmp_path)
    original_xml = session_file.read_bytes()
    original_hash = _sha(audio_dir / "vocal.wav")
    config = AlignmentConfig()
    analysis = analyze_track_alignment(session_dir, "Vocal", config=config)
    plan = create_alignment_plan(analysis, config=config)
    assert plan["strategy"] == "SHIFT_REGION"
    assert plan["safety"]["backup_required"] is True
    assert len(plan["operations"]) == 1
    shift = plan["operations"][0]["shift_sec"]
    assert -0.04 < shift < -0.01  # late vocal needs negative shift
    old_position = ArdourSession(session_dir).regions("Vocal")[0].position_seconds

    preview = apply_track_alignment(session_dir, "Vocal", plan, dry_run=True)
    assert preview["valid"] is True and preview["dry_run"] is True
    assert session_file.read_bytes() == original_xml

    result = apply_track_alignment(session_dir, "Vocal", plan)
    assert result["success"] is True
    assert result["created_files"] == []
    assert _sha(audio_dir / "vocal.wav") == original_hash
    new_position = ArdourSession(session_dir).regions("Vocal")[0].position_seconds
    assert new_position == pytest.approx(old_position + shift, abs=1e-4)

    qc = check_track_alignment(session_dir, "Vocal")
    assert qc["passed"] is True, qc["issues"]
    assert qc["metrics"]["clipping_samples"] == 0
    assert qc["metrics"]["unrelated_tracks_modified"] == 0
    assert qc["metrics"]["invalid_session_references"] == 0

    restored = restore_alignment_backup(session_dir)
    assert restored["success"] is True
    assert restored["backup_id"] == "backup-001"
    assert session_file.read_bytes() == original_xml


def test_daw_stretch_and_local_warp_apply_create_new_sources(tmp_path):
    position = 4 * BEAT
    source_onsets = [(k + 1) * BEAT for k in range(6)]
    duration = 6 * BEAT + 0.4
    vocal = _vocal_signal(source_onsets, duration)
    session_dir, _session_file, audio_dir = _make_session(
        tmp_path, vocal, position=position, name="stretch"
    )
    original_hash = _sha(audio_dir / "vocal.wav")
    fp = fingerprint_session(session_dir)
    base = {
        "schema_version": "1.0",
        "plan_id": "manual-stretch",
        "session": {"name": "stretch", "fingerprint": fp, "sample_rate": SR},
        "track": "Vocal",
        "mode": "vocal-to-grid",
        "strategy": "GLOBAL_STRETCH",
        "confidence": 0.9,
        "diagnosis": "tempo_drift",
        "flags": ["tempo_drift"],
        "before": {},
        "safety": {
            "preserve_original": True,
            "backup_required": True,
            "requires_manual_review": False,
        },
        "config": {
            "strength": 0.5,
            "preserve_pitch": True,
            "min_stretch_ratio": 0.90,
            "max_stretch_ratio": 1.10,
        },
        "operations": [
            {
                "operation_id": "op-001",
                "region_id": "501",
                "kind": "GLOBAL_STRETCH",
                "start_sec": position,
                "end_sec": position + duration,
                "shift_sec": 0.0,
                "stretch_ratio": 1.02,
                "strength": 0.5,
                "preserve_pitch": True,
                "min_stretch_ratio": 0.90,
                "max_stretch_ratio": 1.10,
                "confidence": 0.9,
                "reason": "test stretch",
            }
        ],
    }
    result = apply_track_alignment(session_dir, "Vocal", base)
    assert result["success"] is True
    assert len(result["created_files"]) == 1
    created = Path(result["created_files"][0])
    assert created.is_file() and "-aligned-" in created.name
    assert _sha(audio_dir / "vocal.wav") == original_hash
    region = ArdourSession(session_dir).regions("Vocal")[0]
    assert region.length_seconds == pytest.approx(duration * 1.01, abs=0.02)
    assert len(region.source_ids) == 1
    assert region.source_ids[0] not in ("101", "102")
    assert region.position_seconds == pytest.approx(position, abs=1e-4)
    assert check_track_alignment(session_dir, "Vocal", max_median_ms=200, max_p95_ms=300)[
        "metrics"
    ]["local_stretch_ratios"]

    # Now a local warp plan on the already stretched region.
    fp2 = fingerprint_session(session_dir)
    region2 = ArdourSession(session_dir).regions("Vocal")[0]
    local_plan = {
        **base,
        "plan_id": "manual-local",
        "session": {"name": "stretch", "fingerprint": fp2, "sample_rate": SR},
        "strategy": "LOCAL_WARP",
        "diagnosis": "local_timing_error",
        "flags": ["local_timing_error"],
        "operations": [
            {
                "operation_id": "op-001",
                "region_id": "501",
                "kind": "LOCAL_WARP",
                "start_sec": region2.position_seconds,
                "end_sec": region2.position_seconds + region2.length_seconds,
                "shift_sec": 0.0,
                "stretch_ratio": 1.0,
                "original_times": [0.5, 1.0],
                "target_times": [0.46, 0.96],
                "match_confidence": [0.9, 0.9],
                "strength": 0.5,
                "deadband_ms": 10.0,
                "max_local_shift_ms": 60.0,
                "min_ratio": 0.90,
                "max_ratio": 1.10,
                "preserve_pitch": True,
                "confidence": 0.9,
                "reason": "test local",
            }
        ],
    }
    result2 = apply_track_alignment(session_dir, "Vocal", local_plan)
    assert result2["success"] is True
    assert len(result2["created_files"]) == 1
    assert _sha(audio_dir / "vocal.wav") == original_hash


def test_daw_rejects_stale_locked_and_manual_plan(tmp_path):
    session_dir, session_file, _audio_dir = _global_offset_session(tmp_path)
    analysis = analyze_track_alignment(session_dir, "Vocal")
    plan = create_alignment_plan(analysis)
    original_xml = session_file.read_bytes()

    # Stale plan: session changes after planning.
    session_file.write_text(session_file.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="fingerprint mismatch"):
        apply_track_alignment(session_dir, "Vocal", plan)
    session_file.write_bytes(original_xml)

    # Manual review plan is refused.
    manual = {
        **plan,
        "strategy": "MANUAL_REVIEW",
        "operations": [],
        "safety": {**plan["safety"], "requires_manual_review": True},
    }
    with pytest.raises(ValueError, match="manual review"):
        apply_track_alignment(session_dir, "Vocal", manual)

    # Locked region is refused by apply even with a fresh fingerprint.
    locked_dir, locked_file, locked_audio = _global_offset_session(tmp_path / "locked")
    locked_vocal = locked_audio / "vocal.wav"
    locked_hash = _sha(locked_vocal)
    content = locked_file.read_text(encoding="utf-8").replace(
        'id="501" type="audio"', 'id="501" type="audio" locked="1"'
    )
    locked_file.write_text(content, encoding="utf-8")
    locked_fp = fingerprint_session(locked_dir)
    locked_plan = {
        **plan,
        "session": {**plan["session"], "fingerprint": locked_fp},
        "strategy": "SHIFT_REGION",
        "operations": [{**plan["operations"][0], "shift_sec": -0.02, "shift_seconds": -0.02}],
        "safety": {
            "preserve_original": True,
            "backup_required": True,
            "requires_manual_review": False,
        },
    }
    with pytest.raises(ValueError, match="locked"):
        apply_track_alignment(locked_dir, "Vocal", locked_plan)
    assert _sha(locked_vocal) == locked_hash
    locked_analysis = analyze_track_alignment(locked_dir, "Vocal")
    locked_generated = create_alignment_plan(locked_analysis)
    assert locked_generated["safety"]["requires_manual_review"] is True


def test_daw_run_preview_and_apply_and_cli(tmp_path):
    session_dir, _, _ = _global_offset_session(tmp_path / "run")
    preview = run_track_alignment(session_dir, "Vocal")
    assert preview["applied"] is False
    assert preview["strategy"] == "SHIFT_REGION"
    result = run_track_alignment(session_dir, "Vocal", apply=True)
    assert result["applied"] is True
    assert result["qc"]["passed"] is True

    cli_dir, _, _ = _global_offset_session(tmp_path / "cli")
    result = runner.invoke(app, ["daw", "ardour", "grid", "inspect", str(cli_dir), "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["data"]["bpm"] == pytest.approx(108.0)

    result = runner.invoke(
        app,
        ["daw", "ardour", "track", "alignment", "analyze", str(cli_dir), "Vocal", "--json"],
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["data"]["diagnosis"] == "global_offset"

    plan_path = tmp_path / "plan.json"
    result = runner.invoke(
        app,
        [
            "daw",
            "ardour",
            "track",
            "alignment",
            "plan",
            str(cli_dir),
            "Vocal",
            "--preset",
            "indie-pop",
            "--output",
            str(plan_path),
            "--json",
        ],
    )
    assert result.exit_code == 0, result.output
    assert plan_path.is_file()
    plan_data = json.loads(result.stdout)["data"]
    assert plan_data["strategy"] == "SHIFT_REGION"

    result = runner.invoke(
        app,
        [
            "daw",
            "ardour",
            "track",
            "alignment",
            "apply",
            str(cli_dir),
            "Vocal",
            "--plan",
            str(plan_path),
            "--dry-run",
            "--json",
        ],
    )
    assert result.exit_code == 0, result.output
    result = runner.invoke(
        app,
        [
            "daw",
            "ardour",
            "track",
            "alignment",
            "apply",
            str(cli_dir),
            "Vocal",
            "--plan",
            str(plan_path),
            "--backup",
            "--json",
        ],
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["data"]["backup_id"] == "backup-001"

    result = runner.invoke(
        app,
        ["daw", "ardour", "track", "alignment", "check", str(cli_dir), "Vocal", "--json"],
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["data"]["passed"] is True

    result = runner.invoke(
        app,
        ["daw", "ardour", "track", "alignment", "restore", str(cli_dir), "Vocal", "--json"],
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["data"]["restored_files"]


def test_daw_run_rolls_back_when_qc_fails(tmp_path):
    session_dir, session_file, _ = _global_offset_session(tmp_path / "rollback")
    original_xml = session_file.read_bytes()
    result = run_track_alignment(
        session_dir,
        "Vocal",
        apply=True,
        check_thresholds={"max_median_ms": 0.0},
    )
    assert result["applied"] is False
    assert result["rolled_back"] is True
    assert result["qc"]["passed"] is False
    assert result["qc"]["issues"]
    assert session_file.read_bytes() == original_xml


def test_standalone_wav_plan_apply_check_cli(tmp_path):
    onsets = [(k + 1) * BEAT + 0.04 for k in range(8)]
    vocal = _vocal_signal(onsets, 8 * BEAT + 0.4)
    wav = tmp_path / "vocal.wav"
    vocal.save(wav)
    source_hash = _sha(wav)

    result = runner.invoke(app, ["vocal", "alignment", "anchors", str(wav), "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["data"]["count"] >= 7

    result = runner.invoke(app, ["vocal", "alignment", "match", str(wav), "--bpm", "108", "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["data"]["diagnosis"] == "global_offset"

    plan_path = tmp_path / "plan.json"
    result = runner.invoke(
        app,
        [
            "vocal",
            "alignment",
            "plan",
            str(wav),
            "--bpm",
            "108",
            "--preset",
            "tight",
            "-o",
            str(plan_path),
            "--json",
        ],
    )
    assert result.exit_code == 0, result.output
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    assert plan["strategy"] == "SHIFT_REGION"
    assert plan["operations"][0]["shift_sec"] < 0

    out = tmp_path / "aligned.wav"
    result = runner.invoke(
        app,
        [
            "vocal",
            "alignment",
            "apply",
            str(wav),
            "--plan",
            str(plan_path),
            "-o",
            str(out),
            "--json",
        ],
    )
    assert result.exit_code == 0, result.output
    assert out.is_file()
    assert _sha(wav) == source_hash
    assert AudioBuffer.load(out).duration < vocal.duration

    result = runner.invoke(app, ["vocal", "alignment", "check", str(out), "--bpm", "108", "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["data"]["passed"] is True

    result = runner.invoke(app, ["vocal", "alignment", "doctor", "--json"])
    assert result.exit_code == 0, result.output
    assert "rubberband_available" in json.loads(result.stdout)["data"]

    fit = runner.invoke(app, ["vocal", "alignment", "fit-grid", str(wav), "--bpm", "108", "--json"])
    assert fit.exit_code == 0, fit.output
    assert "downbeat_candidates" in json.loads(fit.stdout)["data"]
