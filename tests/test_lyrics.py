"""Lyrics engine tests: normalization, SQLite cache/resume and `tk vocal lyrics` CLI."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from toikhoi_kit.cli import app
from toikhoi_kit.core import AudioBuffer
from toikhoi_kit.lyrics.analysis import (
    bars_to_window_ms,
    build_context,
    build_phrases,
    find_gaps,
    infer_sections,
    parse_duration_ms,
)
from toikhoi_kit.lyrics.cache import build_cache_key, hash_audio
from toikhoi_kit.lyrics.errors import LyricsNotFoundError, LyricsProviderError
from toikhoi_kit.lyrics.exporters import export_json, export_lrc, export_srt, export_txt
from toikhoi_kit.lyrics.models import LyricsArtifact
from toikhoi_kit.lyrics.normalize import normalize_raw
from toikhoi_kit.lyrics.providers.base import LyricsProvider, ProviderTaskState
from toikhoi_kit.lyrics.repository import LyricsRepository
from toikhoi_kit.lyrics.service import (
    context_for_audio,
    lines_for_audio,
    show_lyrics,
    transcribe_audio,
    words_for_audio,
)
from toikhoi_kit.lyrics.validate import validate_artifact

runner = CliRunner()


RAW_ALIGNMENT = {
    "results": {
        "alignment": {
            "duration": 14.0,
            "lines": [
                {
                    "text": "I remember you",
                    "start": 7.2,
                    "end": 10.8,
                    "words": [
                        {"word": "I", "start": 7.2, "end": 7.5},
                        {"word": "remember", "start": 7.5, "end": 8.9},
                        {"word": "you", "start": 8.9, "end": 10.8},
                    ],
                },
                {
                    "text": "Second line",
                    "start": 12.0,
                    "end": 14.0,
                    "words": [
                        {"word": "Second", "start": 12.0, "end": 12.8},
                        {"word": "line", "start": 12.8, "end": 14.0},
                    ],
                },
            ],
        }
    }
}


class FakeProvider(LyricsProvider):
    name = "audioshake"

    def __init__(self, raw=None, *, create_error: LyricsProviderError | None = None):
        self.raw = raw if raw is not None else RAW_ALIGNMENT
        self.create_error = create_error
        self.uploads = 0
        self.creates = 0
        self.waits = 0
        self.gets = 0
        self.downloads = 0
        self.completed_on_wait = False

    def upload(self, path: Path) -> str:
        self.uploads += 1
        return "asset_test"

    def create_task(self, asset_id: str, *, model: str, language: str | None) -> ProviderTaskState:
        self.creates += 1
        if self.create_error is not None:
            raise self.create_error
        return ProviderTaskState(
            id=f"task_test_{self.creates}",
            status="processing",
            asset_id=asset_id,
            cost=1.0,
            duration_ms=14000,
        )

    def get_task(self, task_id: str) -> ProviderTaskState:
        self.gets += 1
        return ProviderTaskState(
            id=task_id,
            status="completed" if self.completed_on_wait else "processing",
            cost=1.0,
            duration_ms=14000,
        )

    def wait_task(self, task_id, *, timeout, poll_interval, on_poll=None) -> ProviderTaskState:
        self.waits += 1
        self.completed_on_wait = True
        state = ProviderTaskState(id=task_id, status="completed", cost=1.0, duration_ms=14000)
        if on_poll is not None:
            on_poll(state)
        return state

    def download_raw(self, task_id: str, output_dir: Path) -> Path:
        self.downloads += 1
        output_dir.mkdir(parents=True, exist_ok=True)
        path = output_dir / "alignment.json"
        path.write_text(json.dumps(self.raw), encoding="utf-8")
        return path


def _tone(path: Path, sr: int = 8000, seconds: float = 0.5) -> Path:
    import numpy as np

    t = np.arange(round(sr * seconds), dtype=np.float32) / sr
    AudioBuffer((0.2 * np.sin(2 * np.pi * 220 * t))[None, :], sr).save(path)
    return path


def test_normalize_common_shapes_and_no_fake_timestamps():
    artifact = normalize_raw(RAW_ALIGNMENT, provider="audioshake", model="alignment", language="en")
    assert artifact.duration_ms == 14000
    assert [line.text for line in artifact.lines] == ["I remember you", "Second line"]
    assert artifact.lines[0].start_ms == 7200
    assert artifact.lines[0].end_ms == 10800
    assert artifact.lines[0].words[1].text == "remember"
    assert artifact.lines[0].words[1].start_ms == 7500
    assert artifact.lines[1].words[1].end_ms == 14000
    assert validate_artifact(artifact)["ok"] is True

    # Line-level only raw JSON (no word list) still normalizes.
    line_only = normalize_raw(
        {"transcription": {"lines": [{"text": "Hi", "start_ms": 1000, "end_ms": 2000}]}},
        provider="audioshake",
        model="transcription",
    )
    assert line_only.lines[0].start_ms == 1000
    assert line_only.lines[0].words == ()

    # Missing timestamps stay None instead of being invented.
    untimed = normalize_raw({"text": "just words"}, provider="audioshake", model="transcription")
    assert untimed.lines[0].start_ms is None
    assert validate_artifact(untimed)["ok"] is False
    assert any("missing line timestamps" in issue for issue in validate_artifact(untimed)["issues"])

    # Top-level words group into one line without inventing breaks.
    words_only = normalize_raw(
        {
            "words": [
                {"word": "a", "start": 0.0, "end": 0.5},
                {"word": "b", "start": 0.5, "end": 1.0},
            ]
        },
        provider="audioshake",
        model="alignment",
    )
    assert len(words_only.lines) == 1
    assert words_only.lines[0].text == "a b"


def test_cache_hash_and_key_ignore_filename(tmp_path):
    a = _tone(tmp_path / "a.wav")
    b = tmp_path / "renamed.wav"
    b.write_bytes(a.read_bytes())
    assert hash_audio(a) == hash_audio(b)
    assert build_cache_key("h", "audioshake", "alignment", "en") == build_cache_key(
        "h", "audioshake", "alignment", "en"
    )
    assert build_cache_key("h", "audioshake", "alignment", "en") != build_cache_key(
        "h", "audioshake", "alignment", "vi"
    )
    assert build_cache_key("h", "audioshake", "alignment", "en") != build_cache_key(
        "h2", "audioshake", "alignment", "en"
    )


def test_transcribe_persists_artifacts_and_reuses_cache(tmp_path):
    wav = _tone(tmp_path / "vocal.wav")
    db = tmp_path / "lyrics.sqlite3"
    out = tmp_path / "artifact"
    fake = FakeProvider()
    result = transcribe_audio(
        wav,
        provider=fake,
        output_dir=out,
        db_path=db,
        timeout=5,
        poll_interval=0.01,
    )
    assert result["status"] == "completed"
    assert result["cached"] is False
    assert result["language"] == "auto"
    assert result["duration_ms"] == 14000
    assert result["line_count"] == 2
    assert result["word_count"] == 5
    assert fake.uploads == 1 and fake.creates == 1 and fake.downloads == 1
    for name in (
        "manifest.json",
        "provider.raw.json",
        "lyrics.json",
        "lyrics.txt",
        "lyrics.lrc",
        "lyrics.srt",
    ):
        assert (out / name).is_file(), name
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["model"] == "alignment"
    assert manifest["provider"] == "audioshake"
    assert json.loads((out / "provider.raw.json").read_text(encoding="utf-8")) == RAW_ALIGNMENT

    # Renamed copy hits the same content-addressed cache without any provider call.
    renamed = tmp_path / "renamed.wav"
    renamed.write_bytes(wav.read_bytes())
    fake2 = FakeProvider()
    again = transcribe_audio(
        renamed, provider=fake2, output_dir=out, db_path=db, timeout=5, poll_interval=0.01
    )
    assert again["cached"] is True
    assert again["artifact_id"] == result["artifact_id"]
    assert fake2.uploads == 0 and fake2.creates == 0 and fake2.downloads == 0

    # --force bypasses the completed cache but never duplicates an active task.
    forced = transcribe_audio(
        wav,
        provider=fake,
        output_dir=out,
        db_path=db,
        timeout=5,
        poll_interval=0.01,
        force=True,
    )
    assert forced["cached"] is False
    assert forced["artifact_id"] != result["artifact_id"]
    assert fake.uploads == 2 and fake.creates == 2


def test_transcribe_resume_reuses_remote_task_without_resubmit(tmp_path):
    wav = _tone(tmp_path / "vocal.wav")
    db = tmp_path / "lyrics.sqlite3"
    fake = FakeProvider()
    first = transcribe_audio(
        wav,
        provider=fake,
        output_dir=tmp_path / "out",
        db_path=db,
        wait=False,
        timeout=5,
        poll_interval=0.01,
    )
    assert first["status"] in ("submitted", "processing")
    assert first["task_id"] == "task_test_1"
    assert fake.creates == 1
    assert fake.downloads == 0

    second = transcribe_audio(
        wav,
        provider=fake,
        output_dir=tmp_path / "out",
        db_path=db,
        timeout=5,
        poll_interval=0.01,
    )
    assert second["status"] == "completed"
    assert second["resumed"] is True
    assert second["cached"] is False
    assert fake.uploads == 1
    assert fake.creates == 1
    assert fake.waits == 1
    assert fake.downloads == 1


def test_submission_unknown_is_not_retried_automatically(tmp_path):
    wav = _tone(tmp_path / "vocal.wav")
    db = tmp_path / "lyrics.sqlite3"
    fake = FakeProvider(create_error=LyricsProviderError("lost response", ambiguous=True))
    with pytest.raises(LyricsProviderError) as excinfo:
        transcribe_audio(wav, provider=fake, db_path=db, output_dir=tmp_path / "out")
    assert excinfo.value.ambiguous is True
    assert fake.creates == 1
    with LyricsRepository(db) as repo:
        jobs = repo.list_jobs()
        assert jobs[0].status == "submission_unknown"
        assert jobs[0].remote_task_id is None

    with pytest.raises(LyricsProviderError, match="unknown"):
        transcribe_audio(wav, provider=fake, db_path=db, output_dir=tmp_path / "out")
    assert fake.creates == 1

    with pytest.raises(LyricsProviderError):
        transcribe_audio(wav, provider=fake, db_path=db, output_dir=tmp_path / "out", force=True)
    assert fake.creates == 2


def test_local_analysis_phrases_gaps_context_and_sections():
    artifact = normalize_raw(RAW_ALIGNMENT, provider="audioshake", model="alignment", language="en")
    phrases = build_phrases(artifact, pause_threshold_ms=300)
    assert len(phrases) == 2
    assert phrases[0]["text"] == "I remember you"
    assert phrases[0]["next_gap_ms"] == 1200
    gaps = find_gaps(phrases, duration_ms=14000, min_duration_ms=500)
    assert len(gaps) == 1
    assert gaps[0]["duration_ms"] == 1200
    assert gaps[0]["previous_phrase_id"] == 1
    assert find_gaps(phrases, min_duration_ms=2000) == []

    context = build_context(
        artifact,
        bpm=134,
        include="lyrics,lines,phrases,gaps,statistics",
    )
    assert context["language"] == "en"
    assert context["bpm"] == 134
    assert context["lyrics"] == "I remember you\nSecond line"
    assert context["statistics"]["line_count"] == 2
    assert context["statistics"]["word_count"] == 5
    assert context["statistics"]["phrase_count"] == 2
    assert context["statistics"]["gap_count"] == 1
    assert "words" not in context and "sections" not in context

    text_only = build_context(artifact, profile="text")
    assert set(text_only) == {"language", "bpm", "duration_ms", "lyrics"}
    with pytest.raises(ValueError, match="unknown context include"):
        build_context(artifact, include="bogus")
    with pytest.raises(ValueError, match="unknown context profile"):
        build_context(artifact, profile="bogus")

    repeated = LyricsArtifact(
        provider="audioshake",
        model="alignment",
        language="en",
        duration_ms=8000,
        lines=tuple(
            normalize_raw(
                {
                    "lines": [
                        {"text": "la la", "start": i * 2.0, "end": i * 2.0 + 1.5} for i in range(4)
                    ]
                },
                provider="audioshake",
                model="alignment",
            ).lines
        ),
    )
    sections = infer_sections(repeated)
    assert sections and all(section["inferred"] is True for section in sections)


def test_time_filters_and_bar_math():
    assert parse_duration_ms("500ms") == 500
    assert parse_duration_ms("4s") == 4000
    assert parse_duration_ms("1m") == 60000
    assert bars_to_window_ms("8:16", 134) == (
        round(7 * 60000 / 134 * 4),
        round(16 * 60000 / 134 * 4),
    )
    assert bars_to_window_ms("1:1", 120, time_signature="3/4") == (0, 1500)

    artifact = normalize_raw(RAW_ALIGNMENT, provider="audioshake", model="alignment", language="en")
    sliced = build_context(
        normalize_raw(
            {"lines": [{"text": "x", "start_ms": 7200, "end_ms": 10800}]},
            provider="audioshake",
            model="alignment",
        ),
        include="lines",
    )
    assert sliced["lines"][0]["text"] == "x"
    assert artifact.lines[0].start_ms == 7200


def test_exporters_and_validation():
    artifact = normalize_raw(RAW_ALIGNMENT, provider="audioshake", model="alignment", language="en")
    assert json.loads(export_json(artifact))["lines"][0]["text"] == "I remember you"
    assert export_txt(artifact) == "I remember you\nSecond line\n"
    lrc = export_lrc(artifact)
    assert "[00:07.20]I remember you" in lrc
    srt = export_srt(artifact)
    assert "1\n00:00:07,200 --> 00:00:10,800\nI remember you" in srt
    assert validate_artifact(artifact)["ok"] is True

    bad = LyricsArtifact(
        provider="audioshake",
        model="alignment",
        language="en",
        duration_ms=1000,
        lines=normalize_raw(
            {"lines": [{"text": "x", "start_ms": 500, "end_ms": 400}]},
            provider="audioshake",
            model="alignment",
        ).lines,
    )
    assert validate_artifact(bad)["ok"] is False


def test_service_query_functions_do_not_call_provider(tmp_path):
    wav = _tone(tmp_path / "vocal.wav")
    db = tmp_path / "lyrics.sqlite3"
    fake = FakeProvider()
    transcribe_audio(wav, provider=fake, output_dir=tmp_path / "out", db_path=db)
    calls = (fake.uploads, fake.creates, fake.waits, fake.downloads)
    assert show_lyrics(wav, db_path=db)["text"] == "I remember you\nSecond line"
    assert len(words_for_audio(wav, db_path=db)["words"]) == 5
    assert len(lines_for_audio(wav, db_path=db)["lines"]) == 2
    assert context_for_audio(wav, db_path=db, profile="full")["statistics"]["word_count"] == 5
    assert (fake.uploads, fake.creates, fake.waits, fake.downloads) == calls
    sliced_words = words_for_audio(wav, db_path=db, start_ms=12000, end_ms=14000)["words"]
    assert [word["text"] for word in sliced_words] == ["Second", "line"]
    with pytest.raises(LyricsNotFoundError):
        show_lyrics(tmp_path / "missing.wav", db_path=db)


def test_cli_vocal_lyrics_commands(tmp_path, monkeypatch):
    from toikhoi_kit.lyrics import service as service_module

    wav = _tone(tmp_path / "vocal.wav")
    db = tmp_path / "lyrics.sqlite3"
    out = tmp_path / "out"
    fake = FakeProvider()
    monkeypatch.setattr(service_module, "get_provider", lambda name="audioshake": fake)

    base = ["vocal", "lyrics", "transcribe", str(wav), "--db", str(db), "--output", str(out)]
    result = runner.invoke(app, [*base, "--timeout", "5", "--poll-interval", "0.01", "--json"])
    assert result.exit_code == 0, result.output
    envelope = json.loads(result.stdout)
    assert envelope["command"] == "vocal lyrics transcribe"
    assert envelope["data"]["status"] == "completed"
    assert envelope["data"]["cached"] is False
    assert envelope["data"]["line_count"] == 2
    assert Path(envelope["data"]["result_dir"]) == out
    assert envelope["artifacts"]

    result = runner.invoke(app, [*base, "--timeout", "5", "--poll-interval", "0.01", "--json"])
    assert result.exit_code == 0
    assert json.loads(result.stdout)["data"]["cached"] is True
    assert fake.creates == 1

    calls = (fake.uploads, fake.creates, fake.waits, fake.downloads)
    show = runner.invoke(app, ["vocal", "lyrics", "show", str(wav), "--db", str(db), "--json"])
    assert show.exit_code == 0, show.output
    assert json.loads(show.stdout)["data"]["text"] == "I remember you\nSecond line"

    filtered = runner.invoke(
        app,
        [
            "vocal",
            "lyrics",
            "show",
            str(wav),
            "--db",
            str(db),
            "--from",
            "7s",
            "--to",
            "11s",
            "--json",
        ],
    )
    assert filtered.exit_code == 0
    assert json.loads(filtered.stdout)["data"]["text"] == "I remember you"

    bars = runner.invoke(
        app,
        [
            "vocal",
            "lyrics",
            "lines",
            str(wav),
            "--db",
            str(db),
            "--bars",
            "4:4",
            "--bpm",
            "120",
            "--json",
        ],
    )
    assert bars.exit_code == 0, bars.output
    lines = json.loads(bars.stdout)["data"]["lines"]
    assert [line["text"] for line in lines] == ["I remember you"]
    assert lines[0]["duration_ms"] == 3600

    words = runner.invoke(
        app,
        [
            "vocal",
            "lyrics",
            "words",
            str(wav),
            "--db",
            str(db),
            "--from",
            "12s",
            "--json",
        ],
    )
    assert words.exit_code == 0
    assert [w["text"] for w in json.loads(words.stdout)["data"]["words"]] == [
        "Second",
        "line",
    ]

    ctx = runner.invoke(
        app,
        [
            "vocal",
            "lyrics",
            "context",
            str(wav),
            "--db",
            str(db),
            "--bpm",
            "134",
            "--profile",
            "arrangement",
            "--json",
        ],
    )
    assert ctx.exit_code == 0, ctx.output
    context_data = json.loads(ctx.stdout)["data"]
    assert context_data["bpm"] == 134
    assert context_data["gaps"][0]["duration_ms"] == 1200
    assert "words" not in context_data
    assert (fake.uploads, fake.creates, fake.waits, fake.downloads) == calls

    alone = runner.invoke(
        app,
        [
            "vocal",
            "lyrics",
            "context",
            str(wav),
            "--db",
            str(db),
            "--profile",
            "text",
            "--json",
        ],
    )
    assert alone.exit_code == 0
    assert "lines" not in json.loads(alone.stdout)["data"]

    missing = runner.invoke(
        app,
        ["vocal", "lyrics", "show", str(tmp_path / "none.wav"), "--db", str(db), "--json"],
    )
    assert missing.exit_code == 3
    assert "not found" in missing.output


def test_auth_api_key_storage_permissions_and_precedence(tmp_path, monkeypatch):
    from toikhoi_kit.infrastructure import secrets as kit_secrets

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.delenv("TOIKHOI_KIT_CREDENTIALS", raising=False)
    monkeypatch.delenv("AUDIOSHAKE_API_KEY", raising=False)
    path = kit_secrets.credentials_path()
    assert path == tmp_path / "config" / "toikhoi-kit" / "credentials.json"
    assert kit_secrets.audioshake_api_key() is None
    assert kit_secrets.audioshake_credential_source() is None

    saved = kit_secrets.save_audioshake_api_key(" key-123 ")
    assert saved == path and path.is_file()
    assert (path.stat().st_mode & 0o777) == 0o600
    assert kit_secrets.audioshake_api_key() == "key-123"
    assert kit_secrets.audioshake_credential_source() == f"config:{path}"

    monkeypatch.setenv("AUDIOSHAKE_API_KEY", "env-key")
    assert kit_secrets.audioshake_api_key() == "env-key"
    assert kit_secrets.audioshake_credential_source() == "env:AUDIOSHAKE_API_KEY"
    monkeypatch.delenv("AUDIOSHAKE_API_KEY")
    assert kit_secrets.clear_audioshake_api_key() is True
    assert kit_secrets.audioshake_api_key() is None
    assert kit_secrets.clear_audioshake_api_key() is False

    path.write_text("{bad json", encoding="utf-8")
    assert kit_secrets.stored_audioshake_api_key() is None
    with pytest.raises(ValueError, match="must not be empty"):
        kit_secrets.save_audioshake_api_key("   ")


def test_provider_resolves_stored_key_and_cached_login_session(tmp_path, monkeypatch):
    import audioshake.auth as sdk_auth

    from toikhoi_kit.infrastructure import secrets as kit_secrets
    from toikhoi_kit.lyrics.providers.audioshake import _resolve_credentials

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.delenv("AUDIOSHAKE_API_KEY", raising=False)
    monkeypatch.delenv("TOIKHOI_KIT_CREDENTIALS", raising=False)
    monkeypatch.setattr(sdk_auth, "get_valid_token", lambda: None)
    assert _resolve_credentials() == (None, None)

    kit_secrets.save_audioshake_api_key("stored-key")
    called: list[int] = []

    def fake_token():
        called.append(1)
        return type("Token", (), {"api_token": "bearer-token"})()

    monkeypatch.setattr(sdk_auth, "get_valid_token", fake_token)
    assert _resolve_credentials() == ("stored-key", None)
    assert called == []

    kit_secrets.clear_audioshake_api_key()
    assert _resolve_credentials() == (None, "bearer-token")
    assert called == [1]
    assert _resolve_credentials("explicit-key") == ("explicit-key", None)


def test_cli_auth_commands(tmp_path, monkeypatch):
    import audioshake.auth as sdk_auth

    from toikhoi_kit.infrastructure import secrets as kit_secrets

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("AUDIOSHAKE_CONFIG_DIR", str(tmp_path / "audioshake"))
    monkeypatch.delenv("AUDIOSHAKE_API_KEY", raising=False)
    monkeypatch.delenv("TOIKHOI_KIT_CREDENTIALS", raising=False)

    result = runner.invoke(app, ["vocal", "lyrics", "auth", "set-key", "secret-key-1", "--json"])
    assert result.exit_code == 0, result.output
    envelope = json.loads(result.stdout)
    assert envelope["command"] == "vocal lyrics auth set-key"
    assert envelope["data"]["stored"] is True
    assert "secret-key-1" not in result.stdout
    assert kit_secrets.audioshake_api_key() == "secret-key-1"

    piped = runner.invoke(
        app,
        ["vocal", "lyrics", "auth", "set-key", "--json"],
        input="secret-key-2\n",
    )
    assert piped.exit_code == 0, piped.output
    assert kit_secrets.audioshake_api_key() == "secret-key-2"

    monkeypatch.setattr(sdk_auth, "get_valid_token", lambda: None)
    who = runner.invoke(app, ["vocal", "lyrics", "auth", "whoami", "--json"])
    assert who.exit_code == 0, who.output
    who_data = json.loads(who.stdout)["data"]
    assert who_data["credential"] == "api_key"
    assert who_data["api_key_source"].startswith("config:")
    assert "secret-key-2" not in who.stdout

    captured: dict[str, object] = {}

    class FakeTokens:
        expires_at = 123.0

        def describe(self) -> str:
            return "user@example.com"

    def fake_login(*, open_browser=True, timeout=300.0, on_url=None):
        captured["open_browser"] = open_browser
        captured["timeout"] = timeout
        if on_url is not None:
            on_url("https://signin.example/url")
        return FakeTokens()

    monkeypatch.setattr(sdk_auth, "login", fake_login)
    login = runner.invoke(app, ["vocal", "lyrics", "auth", "login", "--no-browser", "--json"])
    assert login.exit_code == 0, login.output
    login_data = json.loads(login.stdout)["data"]
    assert login_data["credential"] == "session"
    assert login_data["signed_in_as"] == "user@example.com"
    assert captured["open_browser"] is False
    assert "https://signin.example/url" in login.output

    logged_out: dict[str, object] = {}

    def fake_logout(*, everything=False):
        logged_out["everything"] = everything

    monkeypatch.setattr(sdk_auth, "logout", fake_logout)
    logout = runner.invoke(app, ["vocal", "lyrics", "auth", "logout", "--all", "--json"])
    assert logout.exit_code == 0, logout.output
    logout_data = json.loads(logout.stdout)["data"]
    assert logout_data["signed_out"] is True
    assert logout_data["cleared_api_key"] is True
    assert logged_out["everything"] is True
    assert kit_secrets.audioshake_api_key() is None

    empty = runner.invoke(app, ["vocal", "lyrics", "auth", "set-key", "   "])
    assert empty.exit_code == 2


def test_cli_vocal_lyrics_errors(tmp_path, monkeypatch):
    from toikhoi_kit.lyrics import service as service_module

    wav = _tone(tmp_path / "vocal.wav")
    db = tmp_path / "lyrics.sqlite3"
    result = runner.invoke(
        app,
        ["vocal", "lyrics", "transcribe", str(wav), "--provider", "unknown", "--db", str(db)],
    )
    assert result.exit_code == 2
    result = runner.invoke(app, ["vocal", "lyrics", "show", str(wav), "--db", str(db)])
    assert result.exit_code == 3

    failing = FakeProvider(create_error=LyricsProviderError("server down", ambiguous=True))
    monkeypatch.setattr(service_module, "get_provider", lambda name="audioshake": failing)
    result = runner.invoke(
        app,
        ["vocal", "lyrics", "transcribe", str(wav), "--db", str(db), "--json"],
    )
    assert result.exit_code == 5
    assert "unknown" in result.output
