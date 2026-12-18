"""Mozart REST music-generation provider.

Protocol follows the Mozart API used by the reference script: submit a song
job on ``POST {base}/songs`` (with ``Idempotency-Key``), poll via
``POST {base}/jobs/wait``, request download links on
``POST {base}/songs/{song_id}/download`` and fetch the returned URL.
"""

from __future__ import annotations

import os
import time
import uuid
from pathlib import Path
from typing import Any

import httpx

from toikhoi_kit.core import GenerationJob, MusicRequest

from ..base import JobStore, ProviderError

DEFAULT_BASE_URL = "https://api.mozartai.com/v1"
FORMATS = ("mp3", "wav", "flac", "m4a")
_TERMINAL = ("succeeded", "failed", "cancelled")
_RETRYABLE_ERROR_TYPES = (
    "rate_limited",
    "limit_reached",
    "internal",
    "provider_unavailable",
    "service_unavailable",
)


def _read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            continue
        key, value = (part.strip() for part in line.split("=", 1))
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key:
            values[key] = value
    return values


def _error_from_response(response: httpx.Response | None) -> dict[str, Any]:
    if response is None:
        return {}
    try:
        payload = response.json()
    except ValueError:
        payload = None
    err = payload.get("error") if isinstance(payload, dict) else None
    if not isinstance(err, dict):
        err = {"message": (response.text or "")[:300]}
    return err


def _describe_error(err: dict[str, Any]) -> str:
    code = err.get("code")
    message = err.get("message") or "unknown error"
    text = f"{code}: {message}" if code else str(message)
    if err.get("next_step"):
        text += f" ({err['next_step']})"
    return text


def _retry_delay(
    response: httpx.Response | None, err: dict[str, Any], fallback: float
) -> float:
    values: list[Any] = []
    if response is not None:
        values.append(response.headers.get("Retry-After"))
    values.append(err.get("retry_after_seconds"))
    for value in values:
        try:
            seconds = float(value)
        except (TypeError, ValueError):
            continue
        if seconds >= 0:
            return seconds
    return fallback


def _is_retryable(status: int | None, err: dict[str, Any]) -> bool:
    if status is None:
        return True
    if status in (429, 500, 503):
        return True
    return err.get("type") in _RETRYABLE_ERROR_TYPES


def _update_job(job: GenerationJob, **fields: Any) -> GenerationJob:
    data = job.model_dump()
    data.update(fields)
    return GenerationJob.model_validate(data)


class MozartProvider:
    """Asynchronous song generation through the Mozart REST API."""

    name = "mozart"

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str = DEFAULT_BASE_URL,
        http_client: httpx.Client | None = None,
        job_store: JobStore | None = None,
        sleep: Any = time.sleep,
    ) -> None:
        if not api_key:
            raise ProviderError("Mozart API key is required (set MOZART_API_KEY).")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self._client = http_client if http_client is not None else httpx.Client(timeout=120.0)
        self._owns_client = http_client is None
        self.job_store = job_store if job_store is not None else JobStore()
        self.sleep = sleep

    def close(self) -> None:
        """Close the HTTP client if this provider created it."""
        if self._owns_client:
            self._client.close()

    @classmethod
    def from_env(cls, env_file: str | Path | None = None) -> MozartProvider:
        """Build from ``MOZART_API_KEY`` in the environment or a ``.env`` file.

        Environment variables take precedence over the file (default
        ``./.env``). The key is never logged or included in errors.
        """
        dotenv_path = Path(env_file) if env_file is not None else Path.cwd() / ".env"
        file_values = _read_env_file(dotenv_path)
        api_key = os.environ.get("MOZART_API_KEY") or file_values.get("MOZART_API_KEY")
        if not api_key:
            raise ProviderError(
                "MOZART_API_KEY is not set in the environment or .env file."
            )
        base_url = (
            os.environ.get("MOZART_API_BASE_URL")
            or file_values.get("MOZART_API_BASE_URL")
            or DEFAULT_BASE_URL
        )
        return cls(api_key=api_key, base_url=base_url)

    def capabilities(self) -> dict[str, Any]:
        return {
            "name": "mozart",
            "song_generation": True,
            "formats": list(FORMATS),
            "dry_run": True,
            "resumable": True,
            "idempotent_submission": True,
        }

    # ---- request building ------------------------------------------------
    def _auth_headers(self, idempotency_key: str | None = None) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json",
        }
        if idempotency_key is not None:
            headers["idempotency-key"] = idempotency_key
        return headers

    @staticmethod
    def _build_prompt(request: MusicRequest) -> str:
        prompt = (request.prompt or "").strip()
        if not prompt:
            raise ProviderError("MusicRequest.prompt must not be empty.")
        lower = prompt.lower()
        context: list[str] = []
        if request.instrument and str(request.instrument).lower() not in lower:
            context.append(f"instrument: {request.instrument}")
        if request.style and str(request.style).lower() not in lower:
            context.append(f"style: {request.style}")
        if request.bpm is not None:
            bpm_text = f"{request.bpm:g} bpm"
            if bpm_text not in lower:
                context.append(f"bpm: {request.bpm:g}")
        if request.key and str(request.key).lower() not in lower:
            context.append(f"key: {request.key}")
        if request.bars is not None:
            bars_text = f"{request.bars} bars"
            if bars_text not in lower:
                context.append(f"bars: {request.bars}")
        if context:
            return f"{prompt} ({'; '.join(context)})"
        return prompt

    def _song_body(self, request: MusicRequest, *, dry_run: bool = False) -> dict[str, Any]:
        extra = request.model_extra or {}
        body: dict[str, Any] = {"prompt": self._build_prompt(request)}
        lyrics = extra.get("lyrics")
        if lyrics:
            body["lyrics"] = str(lyrics)
        if extra.get("instrumental"):
            if body.get("lyrics"):
                raise ProviderError("instrumental and lyrics cannot be used together.")
            body["instrumental"] = True
        title = extra.get("title")
        if title:
            body["title"] = str(title)
        duration = (
            request.duration_seconds
            if request.duration_seconds is not None
            else extra.get("duration_seconds")
        )
        if duration is not None:
            body["duration_seconds"] = int(duration)
        if dry_run:
            body["dry_run"] = True
        return body

    # ---- HTTP with retries ----------------------------------------------
    def _post(
        self,
        url: str,
        *,
        json: dict[str, Any] | None,
        headers: dict[str, str],
        deadline: float,
        accept_statuses: tuple[int, ...],
        job_id: str | None = None,
        timeout: float | None = None,
        idempotency_key: str | None = None,
    ) -> httpx.Response:
        retry_wait = 1.0
        while True:
            if time.monotonic() >= deadline:
                raise ProviderError(
                    "Mozart request timed out.",
                    retryable=True,
                    job_id=job_id,
                )
            response: httpx.Response | None = None
            status: int | None = None
            err: dict[str, Any] = {}
            try:
                kwargs: dict[str, Any] = {"json": json, "headers": headers}
                if timeout is not None:
                    kwargs["timeout"] = timeout
                response = self._client.post(url, **kwargs)
            except httpx.HTTPError as exc:
                err = {"message": str(exc)}
            else:
                if response.status_code in accept_statuses:
                    return response
                status = response.status_code
                err = _error_from_response(response)
                if not _is_retryable(status, err):
                    raise ProviderError(
                        f"Mozart request failed (HTTP {status}): {_describe_error(err)}",
                        status=status,
                        retryable=False,
                        job_id=job_id,
                        details={"error": err},
                    )

            delay = _retry_delay(response, err, retry_wait)
            if time.monotonic() + delay >= deadline:
                suffix = (
                    " Retry with the same idempotency key and inputs."
                    if idempotency_key is not None
                    else ""
                )
                raise ProviderError(
                    f"Mozart request timed out after retryable failure: "
                    f"{_describe_error(err)}.{suffix}".rstrip("."),
                    status=status,
                    retryable=True,
                    job_id=job_id,
                    details={"error": err},
                )
            self.sleep(delay)
            retry_wait = min(retry_wait * 2, 60.0)

    # ---- generation ------------------------------------------------------
    def estimate(self, request: MusicRequest, *, timeout: float = 60.0) -> dict[str, Any]:
        """Ask Mozart for a dry-run credit estimate without starting a job."""
        body = self._song_body(request, dry_run=True)
        response = self._post(
            f"{self.base_url}/songs",
            json=body,
            headers=self._auth_headers(str(uuid.uuid4())),
            deadline=time.monotonic() + timeout,
            accept_statuses=(200, 202),
            timeout=timeout,
        )
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError("Mozart dry run returned invalid JSON.") from exc
        if not isinstance(payload, dict):
            raise ProviderError("Mozart dry run returned an unexpected payload.")
        estimate = payload.get("estimate")
        return dict(estimate) if isinstance(estimate, dict) else {}

    def generate(
        self,
        request: MusicRequest,
        *,
        dry_run: bool = False,
        idempotency_key: str | None = None,
        timeout: float = 120.0,
    ) -> GenerationJob:
        """Submit a song job (or resume/estimate when requested).

        ``dry_run=True`` returns a terminal ``GenerationJob`` with
        ``dry_run=True`` and ``estimate={...}`` and submits no job.
        Set ``resume_job_id`` in request extras or ``MOZART_JOB_ID`` in the
        environment to poll an existing job without resubmitting.
        """
        if dry_run:
            estimate = self.estimate(request, timeout=timeout)
            return GenerationJob(
                id=f"dry-run-{uuid.uuid4()}",
                provider=self.name,
                status="succeeded",
                request=request,
                outputs=[],
                dry_run=True,
                estimate=estimate,
            )

        extra = request.model_extra or {}
        resume_id = extra.get("resume_job_id") or os.environ.get("MOZART_JOB_ID")
        if resume_id:
            existing = self.job_store.get(str(resume_id))
            if existing is not None:
                return existing
            job = GenerationJob(
                id=str(resume_id),
                provider=self.name,
                status="queued",
                request=request,
                outputs=[],
            )
            self.job_store.put(job)
            return job

        key = (
            idempotency_key
            or os.environ.get("MOZART_IDEMPOTENCY_KEY")
            or str(uuid.uuid4())
        )
        body = self._song_body(request)
        response = self._post(
            f"{self.base_url}/songs",
            json=body,
            headers=self._auth_headers(key),
            deadline=time.monotonic() + timeout,
            accept_statuses=(200, 202),
            timeout=timeout,
            idempotency_key=key,
        )
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError("Mozart submission returned invalid JSON.") from exc
        job_payload = payload.get("job") if isinstance(payload, dict) else None
        job_id = job_payload.get("id") if isinstance(job_payload, dict) else None
        if not job_id:
            raise ProviderError(
                "Mozart song request returned no job id.",
                status=response.status_code,
                details=payload if isinstance(payload, dict) else None,
            )
        job = GenerationJob(
            id=str(job_id),
            provider=self.name,
            status="queued",
            request=request,
            outputs=[],
        )
        self.job_store.put(job)
        return job

    # ---- status / waiting ------------------------------------------------
    def _apply_job_payload(
        self, job: GenerationJob, data: dict[str, Any]
    ) -> GenerationJob:
        status = data.get("status")
        fields: dict[str, Any] = {}
        if status == "succeeded":
            fields["status"] = "succeeded"
            fields["song_ids"] = list(data.get("song_ids") or [])
            if data.get("credits_charged") is not None:
                fields["credits_charged"] = data["credits_charged"]
            fields["error"] = None
        elif status in ("failed", "cancelled"):
            err = data.get("error") or {}
            if not isinstance(err, dict):
                err = {"message": str(err)}
            fields["status"] = status
            fields["error"] = _describe_error(err)
            fields["error_details"] = err
        elif status in ("running", "processing"):
            fields["status"] = "running"
        else:
            fields["status"] = "queued"
        return _update_job(job, **fields)

    def wait(
        self,
        job_id: str,
        *,
        request: MusicRequest | None = None,
        timeout: float = 900.0,
        poll_wait_seconds: float = 25.0,
    ) -> GenerationJob:
        """Poll ``/jobs/wait`` until the job reaches a terminal status.

        Returns the terminal job (including ``failed``/``cancelled`` with
        ``error`` set); raises ``ProviderError`` on timeout or API errors,
        preserving ``job_id``. Callers that need an exception on failure
        should use ``wait_and_download``.
        """
        stored = self.job_store.get(job_id)
        job = stored or GenerationJob(
            id=job_id,
            provider=self.name,
            status="queued",
            request=request or MusicRequest(prompt=""),
            outputs=[],
        )
        deadline = time.monotonic() + timeout
        retry_wait = 1.0
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ProviderError(
                    f"Timed out waiting for Mozart job {job_id}.",
                    retryable=True,
                    job_id=job_id,
                )
            wait_seconds = max(1, int(min(poll_wait_seconds, remaining)))
            body = {
                "job_ids": [job_id],
                "until": "complete",
                "wait_seconds": wait_seconds,
            }
            response: httpx.Response | None = None
            err: dict[str, Any] = {}
            status: int | None = None
            try:
                response = self._client.post(
                    f"{self.base_url}/jobs/wait",
                    headers=self._auth_headers(),
                    json=body,
                    timeout=wait_seconds + 30,
                )
            except httpx.HTTPError as exc:
                err = {"message": str(exc)}
            else:
                if response.status_code == 200:
                    try:
                        payload = response.json()
                    except ValueError:
                        payload = None
                    if not isinstance(payload, dict):
                        raise ProviderError(
                            f"Mozart job wait for {job_id} returned invalid JSON.",
                            status=200,
                            job_id=job_id,
                        )
                    jobs = payload.get("jobs") or []
                    data = jobs[0] if jobs and isinstance(jobs[0], dict) else None
                    if data is not None and data.get("status") in _TERMINAL:
                        job = self._apply_job_payload(job, data)
                        self.job_store.put(job)
                        return job
                    if payload.get("all_settled"):
                        raise ProviderError(
                            f"Mozart job {job_id} settled without a terminal status.",
                            status=200,
                            job_id=job_id,
                            details=payload,
                        )
                    if data is not None:
                        job = self._apply_job_payload(job, data)
                    retry_wait = 1.0
                    continue
                status = response.status_code
                err = _error_from_response(response)
                if not _is_retryable(status, err):
                    raise ProviderError(
                        f"Mozart job wait failed (HTTP {status}): {_describe_error(err)}",
                        status=status,
                        retryable=False,
                        job_id=job_id,
                        details={"error": err},
                    )

            delay = _retry_delay(response, err, retry_wait)
            if time.monotonic() + delay >= deadline:
                raise ProviderError(
                    f"Timed out waiting for Mozart job {job_id}: "
                    f"{_describe_error(err)}",
                    status=status,
                    retryable=True,
                    job_id=job_id,
                    details={"error": err},
                )
            self.sleep(delay)
            retry_wait = min(retry_wait * 2, 60.0)

    def get_status(self, job_id: str) -> GenerationJob:
        """Return the locally stored job if present, else probe ``/jobs/wait`` once.

        Mozart documents no GET job-status route. If the job is not in the
        local store this performs a single wait call with ``wait_seconds=1``
        and may return a non-terminal status; call ``wait`` to poll further.
        """
        cached = self.job_store.get(job_id)
        if cached is not None:
            return cached
        job = GenerationJob(
            id=job_id,
            provider=self.name,
            status="queued",
            request=MusicRequest(prompt=""),
            outputs=[],
        )
        response = self._post(
            f"{self.base_url}/jobs/wait",
            json={"job_ids": [job_id], "until": "complete", "wait_seconds": 1},
            headers=self._auth_headers(),
            deadline=time.monotonic() + 30.0,
            accept_statuses=(200,),
            job_id=job_id,
            timeout=31.0,
        )
        try:
            payload = response.json()
        except ValueError:
            payload = None
        jobs = payload.get("jobs") if isinstance(payload, dict) else None
        data = jobs[0] if jobs and isinstance(jobs[0], dict) else None
        if data is not None:
            job = self._apply_job_payload(job, data)
            self.job_store.put(job)
        return job

    # ---- downloads -------------------------------------------------------
    def _resolve_job(self, job: GenerationJob | str) -> GenerationJob:
        if isinstance(job, str):
            stored = self.job_store.get(job)
            if stored is None:
                raise ProviderError(f"Unknown Mozart job: {job}", job_id=job)
            return stored
        return job

    @staticmethod
    def _song_ids(job: GenerationJob) -> list[str]:
        value = (job.model_extra or {}).get("song_ids") or []
        return [str(item) for item in value]

    def download_song(self, song_id: str, fmt: str, out_path: str | Path) -> Path:
        """Request a download link for one song and save the audio bytes."""
        if fmt not in FORMATS:
            raise ProviderError(f"Unsupported Mozart format {fmt!r}; use one of {FORMATS}.")
        deadline = time.monotonic() + 60.0
        response = self._post(
            f"{self.base_url}/songs/{song_id}/download",
            json={"format": fmt},
            headers=self._auth_headers(str(uuid.uuid4())),
            deadline=deadline,
            accept_statuses=(200,),
            timeout=60.0,
        )
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError(
                f"Download link for song {song_id} returned invalid JSON."
            ) from exc
        url = payload.get("url") if isinstance(payload, dict) else None
        if not url:
            raise ProviderError(f"Download link for song {song_id} returned no url.")
        try:
            audio = self._client.get(str(url))
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"Downloading song {song_id} failed: {exc}", retryable=True
            ) from exc
        if audio.status_code != 200:
            raise ProviderError(
                f"Downloading song {song_id} failed (HTTP {audio.status_code}).",
                status=audio.status_code,
                retryable=audio.status_code in (429, 500, 503),
            )
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(out.name + ".part")
        tmp.write_bytes(audio.content)
        tmp.replace(out)
        return out

    def download(
        self, job: GenerationJob | str, out_path: str | Path, fmt: str = "wav"
    ) -> Path:
        """Download all songs for a job.

        With a single song ``out_path`` is the file path (unless it is a
        directory); with multiple songs they are written as
        ``<job_id>-<n>.<fmt>`` inside a directory.
        """
        resolved = self._resolve_job(job)
        if resolved.status == "failed" or resolved.status == "cancelled":
            raise ProviderError(
                f"Mozart job {resolved.id} {resolved.status}: "
                f"{resolved.error or 'no details'}",
                job_id=resolved.id,
                details=(resolved.model_extra or {}).get("error_details"),
            )
        song_ids = self._song_ids(resolved)
        if resolved.status != "succeeded" or not song_ids:
            resolved = self.wait(resolved.id, request=resolved.request)
            song_ids = self._song_ids(resolved)
        if resolved.status == "failed" or resolved.status == "cancelled":
            raise ProviderError(
                f"Mozart job {resolved.id} {resolved.status}: "
                f"{resolved.error or 'no details'}",
                job_id=resolved.id,
                details=(resolved.model_extra or {}).get("error_details"),
            )
        if not song_ids:
            raise ProviderError(
                f"Mozart job {resolved.id} has no song_ids.", job_id=resolved.id
            )
        out = Path(out_path)
        if len(song_ids) == 1 and not out.is_dir() and out.suffix:
            path = self.download_song(song_ids[0], fmt, out)
        elif out.is_dir() or not out.suffix:
            out.mkdir(parents=True, exist_ok=True)
            path = self.download_song(
                song_ids[0], fmt, out / f"{resolved.id}-1.{fmt}"
            )
            for index, song_id in enumerate(song_ids[1:], start=2):
                self.download_song(song_id, fmt, out / f"{resolved.id}-{index}.{fmt}")
        else:
            path = self.download_song(song_ids[0], fmt, out)
            for index, song_id in enumerate(song_ids[1:], start=2):
                self.download_song(
                    song_id, fmt, out.with_name(f"{out.stem}-{index}{out.suffix}")
                )
        outputs = list(resolved.outputs)
        if str(path) not in outputs:
            outputs.append(str(path))
        self.job_store.put(_update_job(resolved, outputs=outputs))
        return path

    def wait_and_download(
        self,
        job: GenerationJob | str,
        out_dir: str | Path,
        fmt: str = "wav",
        *,
        timeout: float = 900.0,
        poll_wait_seconds: float = 25.0,
    ) -> list[Path]:
        """Wait for completion, download every song into ``out_dir``.

        Files are named ``<job_id>-<n>.<fmt>``. Raises ``ProviderError`` with
        ``job_id`` on failed/cancelled jobs, timeout, or download errors.
        """
        if fmt not in FORMATS:
            raise ProviderError(f"Unsupported Mozart format {fmt!r}; use one of {FORMATS}.")
        resolved = self._resolve_job(job)
        if resolved.status not in _TERMINAL or (
            resolved.status == "succeeded" and not self._song_ids(resolved)
        ):
            resolved = self.wait(
                resolved.id,
                request=resolved.request,
                timeout=timeout,
                poll_wait_seconds=poll_wait_seconds,
            )
        if resolved.status == "failed" or resolved.status == "cancelled":
            raise ProviderError(
                f"Mozart job {resolved.id} {resolved.status}: "
                f"{resolved.error or 'no details'}",
                job_id=resolved.id,
                details=(resolved.model_extra or {}).get("error_details"),
            )
        if resolved.status != "succeeded":
            raise ProviderError(
                f"Mozart job {resolved.id} did not succeed (status {resolved.status}).",
                job_id=resolved.id,
            )
        song_ids = self._song_ids(resolved)
        if not song_ids:
            raise ProviderError(
                f"Mozart job {resolved.id} succeeded without song_ids.",
                job_id=resolved.id,
            )
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        paths: list[Path] = []
        for index, song_id in enumerate(song_ids, start=1):
            target = out_dir / f"{resolved.id}-{index}.{fmt}"
            try:
                self.download_song(song_id, fmt, target)
            except ProviderError as exc:
                raise ProviderError(
                    str(exc),
                    status=exc.status,
                    retryable=exc.retryable,
                    job_id=resolved.id,
                    details=exc.details,
                ) from exc
            paths.append(target)
        resolved = _update_job(resolved, outputs=[str(path) for path in paths])
        self.job_store.put(resolved)
        return paths


__all__ = ["MozartProvider"]
