"""Provider tests: Mozart REST protocol (mocked) and offline LocalProvider."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from toikhoi_kit.core import AudioBuffer, GenerationJob, MusicRequest
from toikhoi_kit.providers import (
    JobStore,
    LocalProvider,
    MozartProvider,
    MusicProvider,
    ProviderError,
)


def _client(handler: Any) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def _provider(
    handler: Any,
    tmp_path: Path,
    *,
    sleep: Any = None,
) -> MozartProvider:
    sleeps: list[float] = []
    return MozartProvider(
        api_key="test-api-key",
        base_url="http://mozart.test/v1",
        http_client=_client(handler),
        job_store=JobStore(tmp_path / "jobs.json"),
        sleep=sleep or sleeps.append,
    )


def test_from_env_missing_key_and_dotenv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MOZART_API_KEY", raising=False)
    monkeypatch.delenv("MOZART_API_BASE_URL", raising=False)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ProviderError):
        MozartProvider.from_env()
    with pytest.raises(ProviderError):
        MozartProvider()

    (tmp_path / ".env").write_text(
        "# comment\nMOZART_API_KEY=dotenv-secret\nMOZART_API_BASE_URL=http://example.test/v2\n",
        encoding="utf-8",
    )
    provider = MozartProvider.from_env()
    assert provider.api_key == "dotenv-secret"
    assert provider.base_url == "http://example.test/v2"
    assert "dotenv-secret" not in repr(provider.capabilities())

    monkeypatch.setenv("MOZART_API_KEY", "env-secret")
    monkeypatch.setenv("MOZART_API_BASE_URL", "http://env.test/v1")
    env_provider = MozartProvider.from_env()
    assert env_provider.api_key == "env-secret"
    assert env_provider.base_url == "http://env.test/v1"


def test_dry_run_estimate_and_context(tmp_path: Path) -> None:
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/v1/songs"
        assert request.headers["authorization"] == "Bearer test-api-key"
        body = json.loads(request.content)
        bodies.append(body)
        return httpx.Response(
            202,
            json={"estimate": {"credits_required": 25, "balance": 100, "balance_after": 75}},
        )

    provider = _provider(handler, tmp_path)
    request = MusicRequest(
        prompt="late night groove",
        instrument="bass",
        style="r&b",
        bpm=134,
        key="Db major",
        bars=8,
        duration_seconds=30,
        title="Night",
        instrumental=True,
    )
    estimate = provider.estimate(request)
    assert estimate == {"credits_required": 25, "balance": 100, "balance_after": 75}
    assert bodies[0]["dry_run"] is True
    assert bodies[0]["prompt"] == (
        "late night groove (instrument: bass; style: r&b; bpm: 134; "
        "key: Db major; bars: 8)"
    )
    assert bodies[0]["instrumental"] is True
    assert bodies[0]["duration_seconds"] == 30
    assert bodies[0]["title"] == "Night"
    assert "api_key" not in bodies[0]

    job = provider.generate(request, dry_run=True)
    assert job.status == "succeeded"
    assert job.provider == "mozart"
    assert job.outputs == []
    assert job.model_extra["dry_run"] is True
    assert job.model_extra["estimate"] == estimate
    assert provider.job_store.list() == []
    assert len(bodies) == 2

    with pytest.raises(ProviderError):
        provider.generate(
            MusicRequest(prompt="x", instrumental=True, lyrics="la la"), dry_run=True
        )


def test_submit_wait_download_and_store(tmp_path: Path) -> None:
    calls: list[tuple[str, str]] = []
    wait_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal wait_calls
        calls.append((request.method, request.url.path))
        if request.url.path == "/v1/songs":
            assert request.headers["authorization"] == "Bearer test-api-key"
            assert request.headers["idempotency-key"]
            assert json.loads(request.content) == {
                "prompt": "upbeat synth-pop about a summer road trip"
            }
            return httpx.Response(202, json={"job": {"id": "job-1"}})
        if request.url.path == "/v1/jobs/wait":
            wait_calls += 1
            body = json.loads(request.content)
            assert body["job_ids"] == ["job-1"]
            assert body["until"] == "complete"
            if wait_calls == 1:
                return httpx.Response(
                    200,
                    json={"jobs": [{"id": "job-1", "status": "running"}], "all_settled": False},
                )
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "id": "job-1",
                            "status": "succeeded",
                            "song_ids": ["song-a", "song-b"],
                            "credits_charged": 50,
                        }
                    ],
                    "all_settled": True,
                },
            )
        if request.url.path in ("/v1/songs/song-a/download", "/v1/songs/song-b/download"):
            assert request.headers["idempotency-key"]
            assert json.loads(request.content) == {"format": "wav"}
            song = request.url.path.split("/")[-2]
            return httpx.Response(200, json={"url": f"https://cdn.test/{song}.wav"})
        if request.url.host == "cdn.test":
            payload = b"RIFFa" if request.url.path == "/song-a.wav" else b"RIFFb"
            return httpx.Response(200, content=payload)
        raise AssertionError(f"Unexpected request {request.method} {request.url}")

    provider = _provider(handler, tmp_path)
    assert isinstance(provider, MusicProvider)
    assert provider.capabilities()["song_generation"] is True
    request = MusicRequest(prompt="upbeat synth-pop about a summer road trip")
    job = provider.generate(request)
    assert job.id == "job-1"
    assert job.status == "queued"
    stored = provider.job_store.get("job-1")
    assert stored is not None and stored.status == "queued"

    out_dir = tmp_path / "out"
    paths = provider.wait_and_download(job, out_dir, fmt="wav", timeout=5)
    assert [path.name for path in paths] == ["job-1-1.wav", "job-1-2.wav"]
    assert paths[0].read_bytes() == b"RIFFa"
    assert paths[1].read_bytes() == b"RIFFb"

    reloaded = JobStore(tmp_path / "jobs.json").get("job-1")
    assert reloaded is not None
    assert reloaded.status == "succeeded"
    assert reloaded.outputs == [str(path) for path in paths]
    assert reloaded.model_extra["song_ids"] == ["song-a", "song-b"]
    assert reloaded.model_extra["credits_charged"] == 50
    saved_text = (tmp_path / "jobs.json").read_text(encoding="utf-8")
    assert "test-api-key" not in saved_text
    assert "api_key" not in saved_text

    call_count = len(calls)
    cached = provider.get_status("job-1")
    assert cached.status == "succeeded"
    assert len(calls) == call_count


def test_retry_on_429_reuses_idempotency_key(tmp_path: Path) -> None:
    keys: list[str] = []
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        keys.append(request.headers["idempotency-key"])
        if len(keys) == 1:
            return httpx.Response(
                429,
                headers={"Retry-After": "0.25"},
                json={
                    "error": {
                        "code": "rate_limited",
                        "message": "slow down",
                        "type": "rate_limited",
                        "retry_after_seconds": 5,
                    }
                },
            )
        return httpx.Response(202, json={"job": {"id": "job-retry"}})

    provider = _provider(handler, tmp_path, sleep=sleeps.append)
    job = provider.generate(MusicRequest(prompt="retry me"), timeout=5)
    assert job.id == "job-retry"
    assert len(keys) == 2
    assert keys[0] == keys[1]
    assert sleeps == [0.25]


def test_non_retryable_submit_error(tmp_path: Path) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            400,
            json={
                "error": {
                    "code": "invalid_request",
                    "message": "prompt too long",
                    "next_step": "shorten it",
                }
            },
        )

    provider = _provider(handler, tmp_path)
    with pytest.raises(ProviderError) as excinfo:
        provider.generate(MusicRequest(prompt="bad"), timeout=5)
    assert excinfo.value.status == 400
    assert excinfo.value.retryable is False
    assert "invalid_request" in str(excinfo.value)
    assert "shorten it" in str(excinfo.value)
    assert calls == 1


def test_failed_job_preserves_job_id(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/songs":
            return httpx.Response(202, json={"job": {"id": "job-fail"}})
        if request.url.path == "/v1/jobs/wait":
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "id": "job-fail",
                            "status": "failed",
                            "error": {
                                "code": "content_policy",
                                "message": "Prompt rejected",
                                "next_step": "edit prompt",
                            },
                        }
                    ],
                    "all_settled": True,
                },
            )
        raise AssertionError("download must not be called for a failed job")

    provider = _provider(handler, tmp_path)
    job = provider.generate(MusicRequest(prompt="fail"))
    terminal = provider.wait(job.id, timeout=5)
    assert terminal.status == "failed"
    assert "content_policy" in (terminal.error or "")
    stored = provider.job_store.get("job-fail")
    assert stored is not None and stored.status == "failed"

    with pytest.raises(ProviderError) as excinfo:
        provider.wait_and_download("job-fail", tmp_path / "out", timeout=5)
    assert excinfo.value.job_id == "job-fail"
    assert "Prompt rejected" in str(excinfo.value)
    assert not (tmp_path / "out").exists()


def test_timeout_and_get_status_probe(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/songs":
            return httpx.Response(202, json={"job": {"id": "job-slow"}})
        if request.url.path == "/v1/jobs/wait":
            body = json.loads(request.content)
            assert body["wait_seconds"] == 1
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "id": body["job_ids"][0],
                            "status": "succeeded",
                            "song_ids": ["song-1"],
                            "credits_charged": 25,
                        }
                    ],
                    "all_settled": True,
                },
            )
        raise AssertionError(f"Unexpected request {request.url}")

    provider = _provider(handler, tmp_path)
    job = provider.generate(MusicRequest(prompt="slow"))
    with pytest.raises(ProviderError) as excinfo:
        provider.wait_and_download(job, tmp_path / "out", timeout=0.0)
    assert excinfo.value.job_id == job.id
    assert excinfo.value.retryable is True

    probed = provider.get_status("job-unknown")
    assert probed.status == "succeeded"
    assert probed.model_extra["song_ids"] == ["song-1"]


def test_resume_job_does_not_resubmit(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"No network expected when resuming: {request.url}")

    provider = _provider(handler, tmp_path)
    provider.job_store.put(
        GenerationJob(
            id="job-existing",
            provider="mozart",
            status="running",
            request=MusicRequest(prompt="original"),
        )
    )
    request = MusicRequest(prompt="resumed", resume_job_id="job-existing")
    job = provider.generate(request)
    assert job.id == "job-existing"
    assert job.status == "running"

    monkeypatch_env = {"MOZART_JOB_ID": "job-from-env"}
    import os

    old = os.environ.get("MOZART_JOB_ID")
    os.environ["MOZART_JOB_ID"] = monkeypatch_env["MOZART_JOB_ID"]
    try:
        env_job = provider.generate(MusicRequest(prompt="env resume"))
    finally:
        if old is None:
            os.environ.pop("MOZART_JOB_ID", None)
        else:
            os.environ["MOZART_JOB_ID"] = old
    assert env_job.id == "job-from-env"
    assert env_job.status == "queued"
    assert provider.job_store.get("job-from-env") is not None


def test_job_store_atomic_and_strips_secrets(tmp_path: Path) -> None:
    store_path = tmp_path / "nested" / "jobs.json"
    store = JobStore(store_path)
    request = MusicRequest(
        prompt="secret test",
        api_key="top-secret",
        nested={"api_key": "nested-secret", "token": "tok", "keep": "value"},
    )
    job = GenerationJob(
        id="job-store",
        provider="local",
        status="queued",
        request=request,
        outputs=["out.wav"],
    )
    store.put(job)
    assert store_path.is_file()
    assert not store_path.with_name(store_path.name + ".tmp").exists()
    text = store_path.read_text(encoding="utf-8")
    assert "top-secret" not in text
    assert "nested-secret" not in text
    assert '"tok"' not in text
    assert "value" in text

    loaded_store = JobStore(store_path)
    loaded = loaded_store.get("job-store")
    assert loaded is not None
    assert loaded.id == "job-store"
    assert loaded.request.prompt == "secret test"
    assert loaded.model_extra is not None
    assert [item.id for item in loaded_store.list()] == ["job-store"]
    assert loaded_store.get("missing") is None

    memory = JobStore()
    memory.put(job)
    assert memory.get("job-store") is not None


def test_local_provider_deterministic_wav(tmp_path: Path) -> None:
    store = JobStore(tmp_path / "local-jobs.json")
    provider = LocalProvider(job_store=store)
    assert provider.capabilities()["offline"] is True
    request = MusicRequest(prompt="short test", bpm=120, bars=1, key="C")

    job = provider.generate(request)
    assert job.provider == "local"
    assert job.status == "succeeded"
    assert provider.wait(job.id).id == job.id
    paths = provider.wait_and_download(job, tmp_path / "out1")
    assert len(paths) == 1
    assert paths[0].name == f"{job.id}.wav"
    audio = AudioBuffer.load(paths[0])
    assert audio.sample_rate == 48000
    assert audio.channels == 2
    assert abs(audio.duration - 2.0) < 0.01
    assert audio.peak > 0

    second = LocalProvider(job_store=JobStore(tmp_path / "local-jobs-2.json"))
    paths2 = second.wait_and_download(second.generate(request), tmp_path / "out2")
    assert paths2[0].read_bytes() == paths[0].read_bytes()

    other = LocalProvider(job_store=JobStore(tmp_path / "local-jobs-3.json"))
    other_path = other.download(
        other.generate(MusicRequest(prompt="short test", bpm=120, bars=1, key="F")),
        tmp_path / "custom" / "chord.wav",
    )
    assert other_path.read_bytes() != paths[0].read_bytes()
    assert provider.get_status(job.id).outputs == [str(paths[0])]

    with pytest.raises(ProviderError):
        provider.wait_and_download(job, tmp_path / "out3", fmt="mp3")
