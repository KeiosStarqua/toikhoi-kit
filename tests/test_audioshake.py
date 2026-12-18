"""Tests for the AudioShake CLI/service integration using fake clients only."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from toikhoi_kit.audioshake import (
    AudioShakeServiceError,
    collect_sources,
    normalize_models,
    output_dirs,
    parse_since,
    source_stem,
)
from toikhoi_kit.cli import app

runner = CliRunner()


class FakeModel:
    def __init__(self, model_id: str, *, enabled: bool = True) -> None:
        self.id = model_id
        self.name = model_id.title()
        self.category = "stem"
        self.description = f"{model_id} model"
        self.credits_per_minute = 2.5
        self.output_formats = ("wav", "mp3")
        self.input_formats = ("wav", "mp3")
        self.supported_languages = ()
        self.max_input_seconds = 600
        self.access = "enabled" if enabled else "request"
        self.enabled = enabled
        self.raw = {"id": model_id}


class FakeTarget:
    def __init__(self, model: str, *, status: str = "completed", error: str | None = None):
        self.model = model
        self.status = status
        self.cost = 1.5
        self.duration = 12.0
        self.error = error
        self.outputs = (SimpleNamespace(name=model, format="wav", link="https://x/y.wav"),)


class FakeTask:
    def __init__(self, task_id: str, targets: list[FakeTarget]) -> None:
        self.id = task_id
        self.targets = tuple(targets)
        self.raw = {"assetId": "asset_1"}
        self.created_at = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)

    @property
    def done(self) -> bool:
        return bool(self.targets) and all(t.status in ("completed", "failed") for t in self.targets)

    @property
    def failed(self) -> tuple[FakeTarget, ...]:
        return tuple(t for t in self.targets if t.status == "failed")

    @property
    def cost(self) -> float:
        return sum(t.cost for t in self.targets)


class FakeResult:
    def __init__(self, task: FakeTask, files: tuple[Path, ...], asset_id: str = "asset_1"):
        self.task = task
        self.files = files
        self.asset = SimpleNamespace(id=asset_id) if asset_id else None
        self.failed = task.failed


class FakeModels:
    def __init__(self) -> None:
        self.calls: list[bool] = []

    def list(self, *, enabled_only: bool = True):
        self.calls.append(enabled_only)
        return [FakeModel("vocals"), FakeModel("experimental", enabled=False)]


class FakeTasks:
    def __init__(self) -> None:
        self.list_calls: list[tuple[int, object]] = []

    def list(self, *, limit: int = 20, since=None):
        self.list_calls.append((limit, since))
        task = FakeTask("task_1", [FakeTarget("vocals")])
        return [task]


class FakeClient:
    def __init__(self, *, fail=None, partial: bool = False) -> None:
        self.models = FakeModels()
        self.tasks = FakeTasks()
        self.runs: list[dict] = []
        self.closed = False
        self.fail = fail
        self.partial = partial

    def run(self, source, models, **kwargs):
        self.runs.append({"source": source, "models": models, **kwargs})
        if self.fail is not None:
            raise self.fail
        folder: Path = kwargs["output_dir"]
        folder.mkdir(parents=True, exist_ok=True)
        files = []
        targets = []
        for model in models:
            if self.partial and model == "drums":
                targets.append(FakeTarget(model, status="failed", error="boom"))
                continue
            path = folder / f"{model}.wav"
            path.write_bytes(b"fake")
            files.append(path)
            targets.append(FakeTarget(model))
        return FakeResult(FakeTask("task_new", targets), tuple(files))

    def close(self) -> None:
        self.closed = True


def _json(result):
    return json.loads(result.stdout)


def _wav(path: Path) -> Path:
    path.write_bytes(b"fake-wav")
    return path


def test_source_helpers_expand_and_dedupe(tmp_path):
    _wav(tmp_path / "song.wav")
    _wav(tmp_path / "other.MP3")
    (tmp_path / "notes.txt").write_text("skip", encoding="utf-8")
    nested = tmp_path / "sub"
    nested.mkdir()
    _wav(nested / "nested.flac")

    top = collect_sources([tmp_path])
    assert [p.name for p in top] == ["other.MP3", "song.wav"]
    deep = collect_sources([tmp_path], recursive=True)
    assert {p.name for p in deep} == {"other.MP3", "song.wav", "nested.flac"}
    url = "https://example.com/path/song.mp3?token=secret"
    assert collect_sources([url]) == [url]
    assert source_stem(url) == "song"
    dirs = output_dirs(Path("out"), [tmp_path / "a" / "take.wav", tmp_path / "b" / "take.wav"])
    assert [d.as_posix() for d in dirs] == ["out/take", "out/take-2"]

    with pytest.raises(AudioShakeServiceError) as missing:
        collect_sources([tmp_path / "missing.wav"])
    assert missing.value.kind == "usage"
    (tmp_path / "empty").mkdir()
    with pytest.raises(AudioShakeServiceError):
        collect_sources([tmp_path / "empty"])

    assert normalize_models(["vocals,drums", "bass"]) == ["vocals", "drums", "bass"]
    with pytest.raises(AudioShakeServiceError):
        normalize_models(["vocals", "vocals"])
    with pytest.raises(AudioShakeServiceError):
        normalize_models(["vocals,"])

    since = parse_since("24h")
    assert (
        datetime.now(UTC) - timedelta(hours=25) < since <= datetime.now(UTC) - timedelta(hours=23)
    )
    assert parse_since("2026-01-02T03:04:00Z").tzinfo is UTC
    with pytest.raises(AudioShakeServiceError):
        parse_since("not-a-date")


def test_cli_audioshake_models_and_tasks(monkeypatch):
    fake = FakeClient()
    monkeypatch.setattr("toikhoi_kit.audioshake.service.create_client", lambda **_: fake)

    result = runner.invoke(app, ["audioshake", "models", "--json"])
    assert result.exit_code == 0, result.output
    envelope = _json(result)
    assert envelope["command"] == "audioshake models"
    assert envelope["data"][0]["id"] == "vocals"
    assert envelope["data"][0]["credits_per_minute"] == 2.5
    assert envelope["data"][0]["output_formats"] == ["wav", "mp3"]
    assert fake.models.calls == [True]
    assert fake.closed is True

    fake.closed = False
    result = runner.invoke(app, ["audioshake", "models", "--all", "--json"])
    assert result.exit_code == 0, result.output
    assert fake.models.calls[-1] is False
    assert len(_json(result)["data"]) == 2

    fake.closed = False
    result = runner.invoke(
        app, ["audioshake", "tasks", "list", "--limit", "2", "--since", "24h", "--json"]
    )
    assert result.exit_code == 0, result.output
    envelope = _json(result)
    assert envelope["command"] == "audioshake tasks list"
    task = envelope["data"][0]
    assert task["id"] == "task_1"
    assert task["status"] == "completed"
    assert task["cost"] == 1.5
    assert task["targets"][0]["model"] == "vocals"
    assert fake.tasks.list_calls[0][0] == 2
    assert fake.tasks.list_calls[0][1] is not None

    result = runner.invoke(app, ["audioshake", "tasks", "list", "--limit", "0", "--json"])
    assert result.exit_code == 2


def test_cli_audioshake_run_writes_one_folder_per_source(tmp_path, monkeypatch):
    folder = tmp_path / "album"
    folder.mkdir()
    _wav(folder / "a.wav")
    _wav(folder / "b.wav")
    out = tmp_path / "stems"
    fake = FakeClient()
    monkeypatch.setattr("toikhoi_kit.audioshake.service.create_client", lambda **_: fake)

    result = runner.invoke(
        app,
        [
            "audioshake",
            "run",
            str(folder),
            "-m",
            "vocals,drums",
            "-o",
            str(out),
            "--language",
            "en",
            "--output-format",
            "mp3",
            "--residual",
            "--json",
        ],
    )
    assert result.exit_code == 0, result.output
    envelope = _json(result)
    assert envelope["command"] == "audioshake run"
    data = envelope["data"]
    assert data["models"] == ["vocals", "drums"]
    assert [Path(entry["output_dir"]).name for entry in data["sources"]] == ["a", "b"]
    assert data["summary"]["completed"] == 2
    assert data["summary"]["files_written"] == 4
    assert len(envelope["artifacts"]) == 4
    assert all((out / "a" / "vocals.wav").exists() for _ in [0])
    assert (out / "b" / "drums.wav").exists()
    run_call = fake.runs[0]
    assert run_call["models"] == ["vocals", "drums"]
    assert run_call["format"] == "mp3"
    assert run_call["language"] == "en"
    assert run_call["residual"] is True
    assert run_call["output_dir"] == out / "a"
    assert fake.closed is True


def test_cli_audioshake_run_dry_run_does_not_create_client(tmp_path, monkeypatch):
    wav = _wav(tmp_path / "song.wav")

    def boom(**_):
        raise AssertionError("dry-run must not create a client")

    monkeypatch.setattr("toikhoi_kit.audioshake.service.create_client", boom)
    out = tmp_path / "out"
    result = runner.invoke(
        app,
        [
            "audioshake",
            "run",
            str(wav),
            "-m",
            "vocals",
            "-o",
            str(out),
            "--dry-run",
            "--json",
        ],
    )
    assert result.exit_code == 0, result.output
    data = _json(result)["data"]
    assert data["dry_run"] is True
    assert data["sources"] == [{"source": str(wav), "output_dir": str(out / "song")}]
    assert not out.exists()


def test_cli_audioshake_run_failure_and_partial(tmp_path, monkeypatch):
    wav = _wav(tmp_path / "song.wav")

    class AuthenticationError(Exception):
        pass

    fake = FakeClient(fail=AuthenticationError("bad key"))
    monkeypatch.setattr("toikhoi_kit.audioshake.service.create_client", lambda **_: fake)
    result = runner.invoke(
        app,
        ["audioshake", "run", str(wav), "-m", "vocals", "-o", str(tmp_path / "o"), "--json"],
    )
    assert result.exit_code == 5
    envelope = _json(result)
    assert envelope["status"] == "failed"
    entry = envelope["data"]["sources"][0]
    assert entry["status"] == "failed"
    assert entry["error_kind"] == "auth"
    assert "bad key" in entry["error"]
    assert envelope["warnings"]

    fake = FakeClient(partial=True)
    monkeypatch.setattr("toikhoi_kit.audioshake.service.create_client", lambda **_: fake)
    result = runner.invoke(
        app,
        [
            "audioshake",
            "run",
            str(wav),
            "-m",
            "vocals,drums",
            "-o",
            str(tmp_path / "p"),
            "--json",
        ],
    )
    assert result.exit_code == 5
    envelope = _json(result)
    entry = envelope["data"]["sources"][0]
    assert entry["status"] == "partial"
    assert entry["failed_models"] == ["drums"]
    assert len(entry["files"]) == 1
    assert len(envelope["artifacts"]) == 1


def test_cli_audioshake_usage_and_missing_credentials(tmp_path, monkeypatch):
    result = runner.invoke(
        app, ["audioshake", "run", str(tmp_path / "missing.wav"), "-m", "vocals", "--json"]
    )
    assert result.exit_code == 2
    result = runner.invoke(app, ["audioshake", "run", str(tmp_path), "-m", "vocals", "--json"])
    assert result.exit_code == 2 or result.exit_code == 3

    from toikhoi_kit.audioshake import create_client

    monkeypatch.setattr(
        "toikhoi_kit.audioshake.service.resolve_credentials", lambda *_, **__: (None, None)
    )
    with pytest.raises(AudioShakeServiceError) as exc:
        create_client()
    assert exc.value.kind == "auth"

    wav = _wav(tmp_path / "song.wav")
    result = runner.invoke(
        app,
        ["audioshake", "run", str(wav), "-m", "vocals", "-o", str(tmp_path / "o"), "--json"],
    )
    assert result.exit_code == 5
    assert "credentials" in result.output


def test_cli_audioshake_auth_whoami(monkeypatch):
    monkeypatch.setattr(
        "toikhoi_kit.lyrics.auth.whoami",
        lambda: {"credential": "api_key", "api_key_source": "env:AUDIOSHAKE_API_KEY"},
    )
    result = runner.invoke(app, ["audioshake", "auth", "whoami", "--json"])
    assert result.exit_code == 0, result.output
    envelope = _json(result)
    assert envelope["command"] == "audioshake auth whoami"
    assert envelope["data"]["credential"] == "api_key"
