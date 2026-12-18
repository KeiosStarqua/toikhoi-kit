"""Local ACE-Step Transcriber provider tests (synthetic, no model download)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from toikhoi_kit.cli import app
from toikhoi_kit.core import AudioBuffer
from toikhoi_kit.lyrics.errors import LyricsProviderError
from toikhoi_kit.lyrics.normalize import normalize_raw
from toikhoi_kit.lyrics.providers.local import (
    LocalProvider,
    build_raw_result,
    parse_transcript,
    resolve_model_id,
)
from toikhoi_kit.lyrics.service import transcribe_audio

runner = CliRunner()

TRANSCRIPT = """# Languages
vi

# Lyrics
[Intro - Acoustic Guitar]

[Verse 1]
Ngày mình gặp nhau
Stars are shining oh so bright
"""


def _tone(path: Path, sr: int = 8000, seconds: float = 0.5) -> Path:
    import numpy as np

    t = np.arange(round(sr * seconds), dtype=np.float32) / sr
    AudioBuffer((0.2 * np.sin(2 * np.pi * 220 * t))[None, :], sr).save(path)
    return path


def test_parse_transcript_and_language_detection():
    language, lines = parse_transcript(TRANSCRIPT)
    assert language == "vi"
    assert lines == [
        "[Intro - Acoustic Guitar]",
        "[Verse 1]",
        "Ngày mình gặp nhau",
        "Stars are shining oh so bright",
    ]
    assert parse_transcript("plain lyric line\nsecond") == (None, ["plain lyric line", "second"])

    raw = build_raw_result(
        TRANSCRIPT,
        model_id="ACE-Music/acestep-transcriber",
        duration_ms=14000,
        requested_language=None,
    )
    artifact = normalize_raw(raw, provider="local", model="acestep-transcriber", language="auto")
    assert artifact.language == "vi"
    assert artifact.duration_ms == 14000
    assert artifact.lines[2].text == "Ngày mình gặp nhau"
    assert artifact.lines[2].start_ms is None
    assert artifact.model == "acestep-transcriber"


def test_model_alias_resolution():
    assert resolve_model_id(None) == "ACE-Music/acestep-transcriber"
    assert resolve_model_id("acestep-transcriber") == "ACE-Music/acestep-transcriber"
    assert resolve_model_id("acestep/transcriber") == "ACE-Music/acestep-transcriber"
    assert resolve_model_id("me/other-model") == "me/other-model"


def test_local_provider_persists_task_and_service_caches(tmp_path):
    wav = _tone(tmp_path / "vocal.wav")
    calls: list[dict[str, object]] = []

    def fake_infer(audio_path: Path, **kwargs: object) -> dict[str, object]:
        calls.append({"audio": str(audio_path), **kwargs})
        return build_raw_result(
            TRANSCRIPT,
            model_id=str(kwargs["model_id"]),
            duration_ms=14000,
            requested_language=str(kwargs.get("language") or "") or None,
        )

    provider = LocalProvider(
        device="cpu",
        compute_type="float32",
        infer=fake_infer,
        tasks_dir=tmp_path / "tasks",
    )
    out = tmp_path / "out"
    db = tmp_path / "lyrics.sqlite3"
    result = transcribe_audio(
        wav,
        provider=provider,
        model="acestep-transcriber",
        output_dir=out,
        db_path=db,
    )
    assert result["status"] == "completed"
    assert result["language"] == "vi"
    assert result["provider"] == "local"
    assert result["model"] == "acestep-transcriber"
    assert result["cached"] is False
    assert result["duration_ms"] == 14000
    assert calls[0]["model_id"] == "ACE-Music/acestep-transcriber"
    assert calls[0]["device"] == "cpu"
    assert calls[0]["compute_type"] == "float32"
    for name in (
        "manifest.json",
        "provider.raw.json",
        "lyrics.json",
        "lyrics.txt",
        "lyrics.lrc",
        "lyrics.srt",
    ):
        assert (out / name).is_file(), name
    raw = json.loads((out / "provider.raw.json").read_text(encoding="utf-8"))
    assert raw["raw_output"].startswith("# Languages")

    # Same audio/provider/model/language hits the cached artifact without inference.
    again = transcribe_audio(
        wav,
        provider=provider,
        model="acestep-transcriber",
        output_dir=out,
        db_path=db,
    )
    assert again["cached"] is True
    assert len(calls) == 1


def test_local_provider_wraps_inference_errors(tmp_path):
    wav = _tone(tmp_path / "vocal.wav")

    def failing_infer(*args: object, **kwargs: object) -> dict[str, object]:
        raise RuntimeError("out of memory")

    provider = LocalProvider(infer=failing_infer, tasks_dir=tmp_path / "tasks")
    with pytest.raises(LyricsProviderError, match="out of memory"):
        transcribe_audio(
            wav,
            provider=provider,
            model="acestep-transcriber",
            output_dir=tmp_path / "out",
            db_path=tmp_path / "lyrics.sqlite3",
        )


def test_cli_vocal_transcribe_local_flags(tmp_path, monkeypatch):
    from toikhoi_kit.lyrics import service as service_module

    wav = _tone(tmp_path / "vocal.wav")
    captured: dict[str, object] = {}

    def fake_infer(audio_path: Path, **kwargs: object) -> dict[str, object]:
        return build_raw_result(
            TRANSCRIPT,
            model_id=str(kwargs["model_id"]),
            duration_ms=14000,
            requested_language=str(kwargs.get("language") or "") or None,
        )

    def fake_get_provider(name: str = "audioshake", **options: object) -> LocalProvider:
        captured["name"] = name
        captured.update(options)
        return LocalProvider(infer=fake_infer, tasks_dir=tmp_path / "tasks", **options)

    monkeypatch.setattr(service_module, "get_provider", fake_get_provider)
    result = runner.invoke(
        app,
        [
            "vocal",
            "transcribe",
            str(wav),
            "--provider",
            "local",
            "--device",
            "cpu",
            "--compute-type",
            "bfloat16",
            "--language",
            "auto",
            "--db",
            str(tmp_path / "lyrics.sqlite3"),
            "--output",
            str(tmp_path / "out"),
            "--json",
        ],
    )
    assert result.exit_code == 0, result.output
    envelope = json.loads(result.stdout)
    assert envelope["command"] == "vocal transcribe"
    assert envelope["data"]["provider"] == "local"
    assert envelope["data"]["model"] == "acestep-transcriber"
    assert envelope["data"]["language"] == "vi"
    assert captured == {"name": "local", "device": "cpu", "compute_type": "bfloat16"}
