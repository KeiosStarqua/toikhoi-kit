"""Shared Typer option/argument annotations for the `tk` CLI."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

OutputFormat = Annotated[
    str | None,
    typer.Option("--format", help="Report format: text or json."),
]
JsonFlag = Annotated[
    bool,
    typer.Option("--json", help="Force JSON output (same as --format json)."),
]
OutputOption = Annotated[
    Path,
    typer.Option("--output", "-o", "--out", help="Output path."),
]
OptionalOutput = Annotated[
    Path | None,
    typer.Option("--output", "-o", "--out", help="Output path."),
]
OutputDir = Annotated[
    Path,
    typer.Option("--output-dir", help="Output directory."),
]
ConfigOption = Annotated[
    Path,
    typer.Option("--config", help="YAML/JSON configuration file."),
]
BpmOption = Annotated[
    float | None,
    typer.Option("--bpm", help="Tempo in BPM."),
]
KeyOption = Annotated[
    str | None,
    typer.Option("--key", help='Musical key, e.g. "Db major".'),
]
BarsOption = Annotated[
    int | None,
    typer.Option("--bars", min=1, help="Number of bars."),
]
SampleRateOption = Annotated[
    int | None,
    typer.Option("--sample-rate", min=1, help="Sample rate in Hz."),
]
StartSecOption = Annotated[
    float,
    typer.Option("--start-sec", "--start", help="Start time in seconds."),
]
EndSecOption = Annotated[
    float | None,
    typer.Option("--end-sec", "--end", help="End time in seconds."),
]
DurationSecOption = Annotated[
    float,
    typer.Option("--duration-sec", help="Duration in seconds."),
]
SeedOption = Annotated[
    int,
    typer.Option("--seed", min=0, help="Deterministic seed."),
]
DryRunOption = Annotated[
    bool,
    typer.Option("--dry-run", help="Show the planned action without executing it."),
]
ForceOption = Annotated[
    bool,
    typer.Option("--force", help="Allow overwriting an existing or input path."),
]
VerboseFlag = Annotated[
    bool,
    typer.Option("--verbose", "-v", help="Verbose diagnostics (stderr)."),
]
QuietFlag = Annotated[
    bool,
    typer.Option("--quiet", "-q", help="Suppress non-essential diagnostics."),
]
NoInputFlag = Annotated[
    bool,
    typer.Option("--no-input", help="Never prompt for interactive input."),
]
ProviderOption = Annotated[
    str,
    typer.Option("--provider", help="Music generation provider (mozart or local)."),
]
ModelOption = Annotated[
    str | None,
    typer.Option("--model", help="Provider model id."),
]
DeviceOption = Annotated[
    str | None,
    typer.Option("--device", help="Local inference device: auto, cpu, cuda or cuda:0."),
]
ComputeTypeOption = Annotated[
    str | None,
    typer.Option(
        "--compute-type", help="Local inference precision: auto, bfloat16, float16 or float32."
    ),
]
WaitFlag = Annotated[
    bool,
    typer.Option("--wait/--no-wait", help="Wait for asynchronous job completion."),
]
InputFile = Annotated[
    Path,
    typer.Argument(help="Input file."),
]
