"""`tk` application entry point and top-level commands."""

from __future__ import annotations

import importlib
import importlib.util
import os
import shutil
import sys
from dataclasses import dataclass
from typing import Any

import typer
from typer.main import get_group as _get_typer_group

from .. import __version__
from .errors import ExitCode
from .options import JsonFlag, NoInputFlag, OutputFormat, QuietFlag, VerboseFlag


@dataclass(frozen=True)
class _LazyCommand:
    module: str
    attr: str
    help: str
    hidden: bool = False
    factory: bool = False


# Domains load on first dispatch so --help and light commands skip the audio stack.
_LAZY_COMMANDS: dict[str, _LazyCommand] = {
    "audio": _LazyCommand(
        ".commands.audio",
        "audio_app",
        "Audio inspection, analysis, editing and spectrogram rendering.",
    ),
    "dsp": _LazyCommand(
        ".commands.dsp",
        "dsp_app",
        "DSP effects, chains, filters, dynamics and spectral rendering.",
    ),
    "vocal": _LazyCommand(".commands.vocal", "vocal_app", "Vocal analysis and region detection."),
    "audioshake": _LazyCommand(
        ".commands.audioshake",
        "audioshake_app",
        "AudioShake models on files, folders or URLs; models, tasks and auth.",
    ),
    "harmony": _LazyCommand(
        ".commands.harmony", "harmony_app", "Harmony, chords, progressions and basslines."
    ),
    "rhythm": _LazyCommand(".commands.rhythm", "rhythm_app", "Rhythm, drum patterns and presets."),
    "midi": _LazyCommand(".commands.midi", "midi_app", "MIDI inspection, validation and creation."),
    "sample": _LazyCommand(
        ".commands.sample",
        "sample_app",
        "Sample library registry, analysis, chopping and AI generation.",
    ),
    "pack": _LazyCommand(
        ".commands.pack",
        "pack_app",
        "TK Pack manifests, registry and builds.",
    ),
    "catalog": _LazyCommand(
        ".commands.catalog",
        "catalog_app",
        "Compiled SQLite pack catalog.",
    ),
    "schema": _LazyCommand(
        ".commands.schema",
        "schema_app",
        "TK Pack v1 JSON schemas.",
    ),
    "slip-sound": _LazyCommand(
        ".commands.slip_sound",
        "slip_sound_app",
        "Slip Sound sample library via MCP and OpenCode MCP install.",
    ),
    "synth": _LazyCommand(
        ".commands.synth", "synth_app", "Synthesis: oscillators, drums and patterns."
    ),
    "arrangement": _LazyCommand(
        ".commands.arrangement", "arrangement_app", "Arrangement inspection and editing."
    ),
    "mix": _LazyCommand(
        ".commands.mix", "mix_app", "Mixing: gain staging, automation, renders and sidechain."
    ),
    "master": _LazyCommand(
        ".commands.master",
        "master_app",
        "Mastering: loudness, limiting, peak control and analysis.",
    ),
    "daw": _LazyCommand(".commands.daw", "daw_app", "DAW adapters."),
    "pipeline": _LazyCommand(
        ".commands.pipeline", "pipeline_app", "Pipeline validation, planning and execution."
    ),
    "web": _LazyCommand(
        ".commands.web",
        "web_app",
        "Beautiful static audio showcase sites and here.now publishing.",
    ),
    "skill": _LazyCommand(".commands.skill", "skill_app", "Agent skills bundled with toikhoi-kit."),
    "arrange": _LazyCommand(
        ".aliases",
        "get_alias_app",
        "Deprecated alias for `tk arrangement`.",
        hidden=True,
        factory=True,
    ),
    "qc": _LazyCommand(
        ".aliases",
        "get_alias_app",
        "Deprecated aliases for quality-control commands.",
        hidden=True,
        factory=True,
    ),
    "generate": _LazyCommand(
        ".aliases",
        "get_alias_app",
        "Deprecated alias for `tk sample generate`.",
        hidden=True,
        factory=True,
    ),
    "skills": _LazyCommand(
        ".aliases",
        "get_alias_app",
        "Deprecated alias for `tk skill`.",
        hidden=True,
        factory=True,
    ),
}


def _load_lazy_app(name: str) -> Any:
    spec = _LAZY_COMMANDS[name]
    module = importlib.import_module(spec.module, __package__)
    target = getattr(module, spec.attr)
    return target(name) if spec.factory else target


class _LazyGroup(typer.core.TyperGroup):
    """Top-level Typer group that imports domain command modules on demand."""

    def list_commands(self, ctx: Any) -> list[str]:
        names = super().list_commands(ctx)
        names.extend(
            name
            for name, spec in _LAZY_COMMANDS.items()
            if not spec.hidden and name not in self.commands
        )
        return names

    def get_command(self, ctx: Any, cmd_name: str) -> Any:
        command = self.commands.get(cmd_name)
        if command is not None:
            return command
        spec = _LAZY_COMMANDS.get(cmd_name)
        if spec is None:
            return None
        command = _get_typer_group(_load_lazy_app(cmd_name))
        command.name = cmd_name
        command.hidden = spec.hidden
        self.commands[cmd_name] = command
        return command

    def format_commands(self, ctx: Any, formatter: Any) -> None:
        entries: list[tuple[str, Any]] = []
        for name in self.list_commands(ctx):
            command = self.commands.get(name)
            if command is not None:
                if command.hidden:
                    continue
                entries.append((name, command))
            else:
                entries.append((name, None))
        if not entries:
            return
        limit = formatter.width - 6 - max(len(name) for name, _ in entries)
        rows = [
            (
                name,
                command.get_short_help_str(limit)
                if command is not None
                else _LAZY_COMMANDS[name].help,
            )
            for name, command in entries
        ]
        with formatter.section("Commands"):
            formatter.write_dl(rows)


app = typer.Typer(
    no_args_is_help=True,
    add_completion=False,
    cls=_LazyGroup,
    rich_markup_mode=None,
    help="toikhoi-kit — Music Production SDK CLI.",
)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"toikhoi-kit {__version__}")
        raise typer.Exit()


def _skills_callback(value: bool) -> None:
    if value:
        from ..skills import skills_text
        from .output import fail, resolve_mode

        try:
            typer.echo(skills_text())
        except ValueError as exc:
            try:
                mode = resolve_mode()
            except ValueError:
                mode = "json"
            fail("skills", str(exc), ExitCode.ERROR, mode=mode)
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(
        None, "--version", callback=_version_callback, is_eager=True, help="Show SDK version."
    ),
    skills: bool = typer.Option(
        None,
        "--skills",
        callback=_skills_callback,
        is_eager=True,
        help="Print the bundled agent skills as Markdown and exit.",
    ),
    verbose: VerboseFlag = False,
    quiet: QuietFlag = False,
    no_input: NoInputFlag = False,
) -> None:
    """toikhoi-kit — programmable music production toolkit."""
    # Accepted globally for scripts/agents; no command currently prompts for input.
    del verbose, quiet, no_input, version, skills


@app.command("version")
def version_command(
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Show the SDK version (JSON envelope in machine mode)."""
    from .context import run_command
    from .output import CommandResult

    run_command(
        "version",
        lambda: CommandResult(
            data={"name": "toikhoi-kit", "version": __version__},
            human=f"toikhoi-kit {__version__}",
        ),
        fmt=fmt,
        as_json=as_json,
    )


def _check_module(name: str) -> bool:
    try:
        importlib.import_module(name)
        return True
    except Exception:  # noqa: BLE001
        return False


def _check_spec(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def doctor_impl() -> Any:
    from .output import CommandResult

    checks: list[dict[str, Any]] = []

    def add(name: str, ok: bool, *, required: bool, detail: str) -> None:
        checks.append({"name": name, "ok": bool(ok), "required": required, "detail": detail})

    py_ok = sys.version_info >= (3, 12)
    add(
        "python>=3.12",
        py_ok,
        required=True,
        detail=f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
    )
    for module in (
        "numpy",
        "scipy",
        "soundfile",
        "soxr",
        "librosa",
        "pyloudnorm",
        "pedalboard",
        "music21",
        "pretty_midi",
        "mido",
        "typer",
        "rich",
        "pydantic",
        "yaml",
        "httpx",
    ):
        add(f"python:{module}", _check_module(module), required=True, detail="importable")
    for tool in ("ffmpeg", "ardour9-export"):
        path = shutil.which(tool)
        add(f"tool:{tool}", bool(path), required=False, detail=path or "not found on PATH")
    for module in ("torch", "torchcrepe", "demucs"):
        add(f"optional:{module}", _check_spec(module), required=False, detail="optional AI extra")
    api_key = bool(os.environ.get("MOZART_API_KEY"))
    add(
        "provider:mozart",
        api_key,
        required=False,
        detail="MOZART_API_KEY set" if api_key else "MOZART_API_KEY not set",
    )
    required_ok = all(item["ok"] for item in checks if item["required"])
    warnings = [
        f"{item['name']}: {item['detail']}"
        for item in checks
        if not item["ok"] and not item["required"]
    ]
    human = [
        f"[{'ok' if item['ok'] else 'missing'}] {item['name']} ({item['detail']})"
        for item in checks
    ]
    return CommandResult(
        data={"ok": required_ok, "checks": checks},
        human=human,
        warnings=warnings,
        status="ok" if required_ok else "failed",
        exit_code=0 if required_ok else int(ExitCode.DEPENDENCY),
    )


@app.command("doctor")
def doctor(
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Check Python, core dependencies, optional tools and provider configuration."""
    from .context import run_command

    run_command("doctor", doctor_impl, fmt=fmt, as_json=as_json)


if __name__ == "__main__":  # pragma: no cover
    app()
