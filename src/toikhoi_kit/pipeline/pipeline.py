"""Staged, cached production pipeline with an on-disk manifest."""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from ..arrangement import load_song
from ..core import AudioBuffer
from ..mastering import analyze_master
from ..rhythm import load_preset as load_drum_preset
from ..theory import HarmonyEngine
from ..vocal import VocalAnalyzer

StageFn = Callable[[dict[str, Any], Path], Any]


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=str, ensure_ascii=False)


def _jsonable(value: Any) -> Any:
    """Convert dataclasses / Paths / dicts into JSON-serializable values."""
    if hasattr(value, "to_dict") and callable(value.to_dict):
        return value.to_dict()
    if hasattr(value, "__dataclass_fields__"):
        from dataclasses import asdict

        return asdict(value)
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


@dataclass
class Stage:
    """One pipeline stage.

    ``config_keys`` limits cache invalidation to the relevant config subtree: a
    bass-pattern edit will not re-run vocal analysis.
    """

    name: str
    fn: StageFn
    depends_on: tuple[str, ...] = ()
    config_keys: tuple[str, ...] | None = None
    required: tuple[str, ...] = ()


@dataclass
class StageResult:
    name: str
    status: str  # "ran" | "cached" | "failed"
    key: str
    result: Any = None
    error: str | None = None


class Pipeline:
    """Execute stages in dependency order, caching results by input key."""

    def __init__(
        self,
        stages: Iterable[Stage],
        workdir: str | Path,
        config: dict[str, Any] | None = None,
        seed: int = 0,
    ):
        self.stages = list(stages)
        self.workdir = Path(workdir)
        self.config = dict(config or {})
        self.seed = seed
        self.manifest_path = self.workdir / ".toikhoi" / "manifest.json"
        names = [s.name for s in self.stages]
        if len(names) != len(set(names)):
            raise ValueError("stage names must be unique")
        known = set(names)
        for s in self.stages:
            for dep in s.depends_on:
                if dep not in known:
                    raise ValueError(f"stage {s.name!r} depends on unknown stage {dep!r}")
        self._manifest = self._load_manifest()

    # ---- manifest -----------------------------------------------------
    def _load_manifest(self) -> dict[str, Any]:
        if not self.manifest_path.is_file():
            return {"version": 1, "stages": {}}
        try:
            data = json.loads(self.manifest_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("stages"), dict):
                raise TypeError("invalid manifest layout")
            return data
        except (TypeError, ValueError, OSError) as exc:
            raise ValueError(f"corrupt pipeline manifest {self.manifest_path}: {exc}") from exc

    def _save_manifest(self) -> None:
        self.manifest_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.manifest_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self._manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(self.manifest_path)

    def _stage_input(self, stage: Stage) -> Any:
        if stage.config_keys is None:
            return self.config
        return {k: self.config.get(k) for k in stage.config_keys}

    def stage_key(self, stage: Stage, upstream_keys: dict[str, str]) -> str:
        payload = {
            "stage": stage.name,
            "seed": self.seed,
            "input": self._stage_input(stage),
            "upstream": {d: upstream_keys.get(d) for d in stage.depends_on},
        }
        return hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()[:16]

    # ---- execution ----------------------------------------------------
    def run(self, only: Iterable[str] | None = None, force: bool = False) -> list[StageResult]:
        wanted = set(only) if only is not None else None
        if wanted is not None:
            unknown = wanted - {s.name for s in self.stages}
            if unknown:
                raise ValueError(f"unknown stage(s): {', '.join(sorted(unknown))}")

        keys: dict[str, str] = {}
        ready: dict[str, bool] = {}
        results: list[StageResult] = []
        for stage in self.stages:
            for dep in stage.depends_on:
                if dep not in keys:
                    raise ValueError(f"stage {stage.name!r} must be declared after {dep!r}")
            key = self.stage_key(stage, keys)
            keys[stage.name] = key

            entry = self._manifest["stages"].get(stage.name)
            cached = bool(entry and entry.get("key") == key and entry.get("status") == "ok")

            if wanted is not None and stage.name not in wanted:
                ready[stage.name] = cached
                continue

            for dep in stage.depends_on:
                if not ready.get(dep, False):
                    raise ValueError(
                        f"stage {stage.name!r} needs {dep!r}, which has not been run"
                    )

            if not force and cached:
                results.append(StageResult(stage.name, "cached", key, entry.get("result")))
                ready[stage.name] = True
                continue

            try:
                raw = stage.fn(self.config, self.workdir)
                result = _jsonable(raw)
                json.dumps(result)  # enforce manifest-serializable results
            except Exception as exc:
                entry = {
                    "key": key,
                    "status": "failed",
                    "error": f"{type(exc).__name__}: {exc}",
                    "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                }
                self._manifest["stages"][stage.name] = entry
                self._save_manifest()
                results.append(StageResult(stage.name, "failed", key, None, entry["error"]))
                ready[stage.name] = False
                return results

            self._manifest["stages"][stage.name] = {
                "key": key,
                "status": "ok",
                "result": result,
                "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
            self._save_manifest()
            results.append(StageResult(stage.name, "ran", key, result))
            ready[stage.name] = True
        return results


# ---- built-in pipeline stages -----------------------------------------
def _vocal_analyze(config: dict[str, Any], workdir: Path) -> dict[str, Any]:
    path = Path(config["vocal"])
    if not path.is_absolute():
        path = Path.cwd() / path
    bpm = config.get("bpm")
    key = config.get("key")
    report = VocalAnalyzer.analyze(str(path), bpm=bpm, key=key)
    data = report.to_dict()
    out = workdir / "analysis" / "vocal.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return {
        "report": str(out),
        "phrases": len(data.get("phrases", [])),
        "high_intensity_regions": len(data.get("high_intensity_regions", [])),
    }


def _harmony_validate(config: dict[str, Any], workdir: Path) -> dict[str, Any]:
    chords = list(config.get("chords") or [])
    engine = HarmonyEngine(key=config.get("key", "C major"), bpm=float(config.get("bpm", 120)))
    report = engine.validate_progression(chords)
    data = _jsonable(report)
    out = workdir / "analysis" / "harmony.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return {"report": str(out), "ok": report.ok, "issues": list(report.issues)}


def _rhythm_render(config: dict[str, Any], workdir: Path) -> dict[str, Any]:
    drums = dict(config["drums"])
    preset = drums.get("preset", "bedroom_pop")
    bpm = drums.get("bpm", config.get("bpm"))
    pattern = load_drum_preset(preset, bpm=bpm, bars=drums.get("bars"))
    pattern = pattern.humanize(
        timing_ms=float(drums.get("humanize_ms", 6.0)),
        velocity_percent=float(drums.get("velocity_percent", 10.0)),
        seed=int(drums.get("seed", config.get("seed", 0))),
    )
    out = workdir / drums.get("out", f"renders/{preset}.wav")
    out.parent.mkdir(parents=True, exist_ok=True)
    buf = pattern.render()
    buf.save(out)
    return {"audio": str(out), "preset": preset, "bpm": pattern.bpm}


def _arrangement_validate(config: dict[str, Any], workdir: Path) -> dict[str, Any]:
    path = Path(config["arrangement"])
    if not path.is_absolute():
        path = Path.cwd() / path
    song = load_song(path)
    issues = song.validate()
    return {
        "ok": not issues,
        "issues": issues,
        "total_bars": song.total_bars,
        "tracks": song.tracks,
    }


def _mix_qc(config: dict[str, Any], workdir: Path) -> dict[str, Any]:
    path = Path(config["mix"])
    if not path.is_absolute():
        path = Path.cwd() / path
    return analyze_master(AudioBuffer.load(path))


def default_stages() -> list[Stage]:
    """Optional stages driven by pipeline YAML config keys."""
    return [
        Stage(
            "vocal.analyze",
            _vocal_analyze,
            config_keys=("vocal", "bpm", "key"),
            required=("vocal",),
        ),
        Stage(
            "harmony.validate",
            _harmony_validate,
            config_keys=("chords", "key", "bpm"),
            required=("chords",),
        ),
        Stage(
            "rhythm.render",
            _rhythm_render,
            depends_on=("vocal.analyze",),
            config_keys=("drums", "bpm", "seed"),
            required=("drums",),
        ),
        Stage(
            "arrangement.validate",
            _arrangement_validate,
            config_keys=("arrangement",),
            required=("arrangement",),
        ),
        Stage(
            "mix.qc",
            _mix_qc,
            config_keys=("mix",),
            required=("mix",),
        ),
    ]


def load_pipeline_config(path: str | Path) -> dict[str, Any]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise TypeError("pipeline config must be a YAML mapping")
    return data


def run_pipeline(
    config_path: str | Path,
    *,
    workdir: str | Path | None = None,
    force: bool = False,
    only: Iterable[str] | None = None,
) -> list[StageResult]:
    """Run only the config-driven stages whose inputs are present."""
    cfg = load_pipeline_config(config_path)
    base = Path(config_path).resolve().parent
    wd = Path(workdir) if workdir else base / cfg.get("workdir", "out")
    # Config files reference input paths relative to their own directory.
    for key in ("vocal", "arrangement", "mix"):
        value = cfg.get(key)
        if value and not Path(value).is_absolute():
            cfg[key] = str((base / value).resolve())
    stages: list[Stage] = []
    default = default_stages()
    included = {s.name for s in default if all(k in cfg for k in s.required)}
    for stage in default:
        if stage.name not in included:
            continue
        deps = tuple(d for d in stage.depends_on if d in included)
        stages.append(
            Stage(stage.name, stage.fn, deps, stage.config_keys, stage.required)
        )
    pipeline = Pipeline(stages, wd, cfg, seed=int(cfg.get("seed", 0)))
    return pipeline.run(only=only, force=force)


__all__ = [
    "Pipeline",
    "Stage",
    "StageResult",
    "default_stages",
    "load_pipeline_config",
    "run_pipeline",
]
