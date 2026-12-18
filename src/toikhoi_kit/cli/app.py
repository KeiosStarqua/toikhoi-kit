"""`tk` application entry point and top-level commands."""

from __future__ import annotations

import importlib
import importlib.util
import os
import shutil
import sys
from typing import Any

import typer

from .. import __version__
from ..skills import skills_text
from .aliases import register_aliases
from .commands.arrangement import arrangement_app
from .commands.audio import audio_app
from .commands.daw import daw_app
from .commands.dsp import dsp_app
from .commands.harmony import harmony_app
from .commands.master import master_app
from .commands.midi import midi_app
from .commands.mix import mix_app
from .commands.pipeline import pipeline_app
from .commands.rhythm import rhythm_app
from .commands.sample import sample_app
from .commands.skill import skill_app
from .commands.synth import synth_app
from .commands.vocal import vocal_app
from .context import run_command
from .errors import ExitCode
from .options import JsonFlag, NoInputFlag, OutputFormat, QuietFlag, VerboseFlag
from .output import CommandResult, fail, resolve_mode

app = typer.Typer(
    no_args_is_help=True,
    add_completion=False,
    help="toikhoi-kit — Music Production SDK CLI.",
)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"toikhoi-kit {__version__}")
        raise typer.Exit()


def _skills_callback(value: bool) -> None:
    if value:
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


def doctor_impl() -> CommandResult:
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
    run_command("doctor", doctor_impl, fmt=fmt, as_json=as_json)


app.add_typer(audio_app, name="audio")
app.add_typer(dsp_app, name="dsp")
app.add_typer(vocal_app, name="vocal")
app.add_typer(harmony_app, name="harmony")
app.add_typer(rhythm_app, name="rhythm")
app.add_typer(midi_app, name="midi")
app.add_typer(sample_app, name="sample")
app.add_typer(synth_app, name="synth")
app.add_typer(arrangement_app, name="arrangement")
app.add_typer(mix_app, name="mix")
app.add_typer(master_app, name="master")
app.add_typer(daw_app, name="daw")
app.add_typer(pipeline_app, name="pipeline")
app.add_typer(skill_app, name="skill")

register_aliases(app)


if __name__ == "__main__":  # pragma: no cover
    app()
