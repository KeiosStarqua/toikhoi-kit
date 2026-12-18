"""Local lyrics transcription provider backed by ACE-Step Transcriber."""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ...infrastructure.database import default_storage_dir
from ..errors import LyricsProviderError
from .base import LyricsProvider, ProviderTaskState

DEFAULT_MODEL = "acestep-transcriber"
TASK_PROMPT = "*Task* Transcribe this audio in detail"
_MODEL_ALIASES = {
    "acestep-transcriber": "ACE-Music/acestep-transcriber",
    "acestep/transcriber": "ACE-Music/acestep-transcriber",
}

InferFn = Callable[..., dict[str, Any]]


def resolve_model_id(model: str | None) -> str:
    """Map Kit model ids/aliases to a Hugging Face repo id."""
    name = (model or "").strip() or DEFAULT_MODEL
    return _MODEL_ALIASES.get(name, name)


def parse_transcript(text: str) -> tuple[str | None, list[str]]:
    """Extract language code and lyric lines from ACE-Step Markdown output."""
    language: str | None = None
    lines: list[str] = []
    section: str | None = None
    saw_heading = False
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#"):
            saw_heading = True
            heading = line.lstrip("#").strip().lower()
            if heading.startswith("language"):
                section = "language"
            elif heading.startswith("lyric"):
                section = "lyrics"
            else:
                section = None
            continue
        if section == "language":
            if language is None:
                language = line.strip("`*_ ").lower() or None
        elif section == "lyrics" or not saw_heading:
            lines.append(line)
    if not lines:
        lines = [
            line.strip()
            for line in text.splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
    return language, lines


def build_raw_result(
    transcript: str,
    *,
    model_id: str,
    duration_ms: int | None,
    requested_language: str | None = None,
) -> dict[str, Any]:
    """Build the provider raw JSON payload consumed by ``normalize_raw``."""
    detected, lines = parse_transcript(transcript)
    requested = (requested_language or "").strip().lower()
    language = detected or (requested if requested and requested != "auto" else "auto")
    return {
        "provider": "local",
        "model": model_id,
        "language": language,
        "duration_ms": duration_ms,
        "raw_output": transcript,
        "lines": [{"text": line} for line in lines],
    }


def _resolve_device(torch: Any, device: str | None) -> str:
    value = (device or "auto").strip().lower()
    if value == "auto":
        return "cuda" if torch.cuda.is_available() else "cpu"
    if value.startswith("cuda") and not torch.cuda.is_available():
        raise LyricsProviderError("CUDA device requested but torch.cuda.is_available() is False")
    return value


def _resolve_dtype(torch: Any, compute_type: str | None) -> Any:
    value = (compute_type or "bfloat16").strip().lower()
    if value == "auto":
        value = "bfloat16"
    mapping = {
        "bfloat16": torch.bfloat16,
        "float16": torch.float16,
        "float32": torch.float32,
    }
    if value not in mapping:
        raise LyricsProviderError(
            f"unsupported compute type {compute_type!r} (use auto, bfloat16, float16 or float32)"
        )
    return mapping[value]


def run_acestep_transcriber(
    audio_path: Path,
    *,
    model_id: str,
    language: str | None = None,
    device: str | None = None,
    compute_type: str | None = None,
) -> dict[str, Any]:
    """Run ACE-Step Transcriber locally (loads torch/transformers lazily)."""
    try:
        import torch
        import transformers
        from transformers import AutoProcessor
    except ImportError as exc:
        raise LyricsProviderError(
            "ACE-Step Transcriber requires optional dependencies torch and transformers "
            "(install e.g. `pip install 'transformers>=4.53' torch`); "
            f"missing: {exc}"
        ) from exc
    try:
        from transformers import AutoModelForMultimodalLM
    except ImportError:  # older transformers releases used the concrete class
        from transformers import Qwen2_5OmniForConditionalGeneration as AutoModelForMultimodalLM

    from ...core import AudioBuffer

    buffer = AudioBuffer.load(str(audio_path), sr=16000).to_mono()
    audio = buffer.data[0]
    duration_ms = round(buffer.duration * 1000)
    target_device = _resolve_device(torch, device)
    dtype = _resolve_dtype(torch, compute_type)

    processor = AutoProcessor.from_pretrained(model_id)
    model = AutoModelForMultimodalLM.from_pretrained(model_id, torch_dtype=dtype)
    model = model.to(target_device).eval()
    conversation = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": TASK_PROMPT},
                {"type": "audio", "audio": audio},
            ],
        }
    ]
    text = processor.apply_chat_template(conversation, add_generation_prompt=True, tokenize=False)
    inputs = processor(text=text, audio=[audio], return_tensors="pt")
    inputs = inputs.to(target_device).to(dtype)
    if hasattr(torch, "inference_mode"):
        context = torch.inference_mode()
    else:  # pragma: no cover - old torch fallback
        context = torch.no_grad()
    with context:
        generation: dict[str, Any] = {
            "use_audio_in_video": False,
            "thinker_max_new_tokens": 2048,
        }
        try:
            transformers_major = int(str(transformers.__version__).split(".")[0])
        except ValueError:
            transformers_major = 0
        if transformers_major >= 5:
            generation["generation_mode"] = "text"
        else:
            generation["return_audio"] = False
        output_ids = model.generate(**inputs, **generation)
    prompt_length = inputs.input_ids.shape[1]
    generated_ids = output_ids[:, prompt_length:]
    transcript = processor.batch_decode(
        generated_ids,
        skip_special_tokens=True,
        clean_up_tokenization_spaces=False,
    )[0].strip()
    return build_raw_result(
        transcript,
        model_id=model_id,
        duration_ms=duration_ms,
        requested_language=language,
    )


class LocalProvider(LyricsProvider):
    """In-process ACE-Step Transcriber provider (synchronous local inference)."""

    name = "local"

    def __init__(
        self,
        *,
        device: str | None = None,
        compute_type: str | None = None,
        infer: InferFn | None = None,
        tasks_dir: str | Path | None = None,
    ) -> None:
        self.device = device or "auto"
        self.compute_type = compute_type or "bfloat16"
        self._infer = infer or run_acestep_transcriber
        self._tasks_dir = (
            Path(tasks_dir).expanduser()
            if tasks_dir is not None
            else default_storage_dir() / ".local-tasks"
        )

    def _task_path(self, task_id: str) -> Path:
        return self._tasks_dir / f"{task_id}.json"

    def upload(self, path: Path) -> str:
        return str(Path(path).resolve())

    def create_task(self, asset_id: str, *, model: str, language: str | None) -> ProviderTaskState:
        task_id = f"local_{uuid.uuid4().hex[:12]}"
        model_id = resolve_model_id(model)
        try:
            raw = self._infer(
                Path(asset_id),
                model_id=model_id,
                language=language,
                device=self.device,
                compute_type=self.compute_type,
            )
        except LyricsProviderError:
            raise
        except Exception as exc:
            message = str(exc) or type(exc).__name__
            raise LyricsProviderError(f"local ACE-Step transcription failed: {message}") from exc
        if not isinstance(raw, dict):
            raise LyricsProviderError("local ACE-Step transcription returned no raw payload")
        task_path = self._task_path(task_id)
        task_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = task_path.with_name(task_path.name + ".tmp")
        tmp.write_text(json.dumps(raw, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, task_path)
        duration = raw.get("duration_ms")
        return ProviderTaskState(
            id=task_id,
            status="completed",
            asset_id=asset_id,
            cost=0.0,
            duration_ms=duration if isinstance(duration, int) else None,
        )

    def get_task(self, task_id: str) -> ProviderTaskState:
        task_path = self._task_path(task_id)
        if not task_path.is_file():
            return ProviderTaskState(
                id=task_id,
                status="failed",
                error=f"local task result not found: {task_id}",
            )
        raw = json.loads(task_path.read_text(encoding="utf-8"))
        duration = raw.get("duration_ms") if isinstance(raw, dict) else None
        return ProviderTaskState(
            id=task_id,
            status="completed",
            cost=0.0,
            duration_ms=duration if isinstance(duration, int) else None,
        )

    def wait_task(
        self,
        task_id: str,
        *,
        timeout: float,
        poll_interval: float,
        on_poll: Callable[[ProviderTaskState], object] | None = None,
    ) -> ProviderTaskState:
        del timeout, poll_interval
        state = self.get_task(task_id)
        if on_poll is not None:
            on_poll(state)
        return state

    def download_raw(self, task_id: str, output_dir: Path) -> Path:
        del output_dir
        task_path = self._task_path(task_id)
        if not task_path.is_file():
            raise LyricsProviderError(f"local task result not found: {task_id}")
        return task_path
