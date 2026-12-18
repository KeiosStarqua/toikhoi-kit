"""Deprecated aliases kept for backward compatibility during migration."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from .commands.arrangement import (
    arrangement_build_impl,
    arrangement_diff_impl,
    arrangement_inspect_impl,
    arrangement_validate_impl,
)
from .commands.audio import (
    audio_spectrogram_impl,
    legacy_qc_waveform_impl,
)
from .commands.daw import daw_session_check_impl
from .commands.dsp import dsp_app
from .commands.master import master_analyze_impl
from .commands.sample import sample_generate_impl
from .commands.skill import (
    _run_install,
    _run_show,
    skill_list_impl,
)
from .context import run_command
from .options import BpmOption, JsonFlag, OutputFormat, SeedOption


def register_aliases(app: typer.Typer) -> None:
    """Register hidden legacy command groups and in-place deprecated aliases."""

    # tk dsp spectrogram -> tk audio spectrogram
    @dsp_app.command("spectrogram", hidden=True)
    def dsp_spectrogram_legacy(
        path: Annotated[Path, typer.Argument(help="Audio file.")],
        out: Annotated[Path, typer.Option("--out", "-o", help="Output PNG/SVG path.")],
        n_fft: Annotated[int, typer.Option("--n-fft")] = 2048,
        hop: Annotated[int, typer.Option("--hop")] = 512,
        fmt: OutputFormat = None,
        as_json: JsonFlag = False,
    ) -> None:
        """Deprecated alias for `tk audio spectrogram`."""

        def impl():
            result = audio_spectrogram_impl(path, out, n_fft=n_fft, hop_length=hop)
            result.legacy_data = {"out": str(out)}
            return result

        run_command(
            "dsp spectrogram",
            impl,
            fmt=fmt,
            as_json=as_json,
            legacy=True,
        )

    # tk arrange ... -> tk arrangement ...
    arrange_app = typer.Typer(
        no_args_is_help=True, hidden=True, help="Deprecated alias for `tk arrangement`."
    )

    @arrange_app.command("inspect", hidden=True)
    def arrange_inspect_legacy(
        path: Annotated[Path, typer.Argument(help="Arrangement YAML.")],
        fmt: OutputFormat = None,
        as_json: JsonFlag = False,
    ) -> None:
        """Deprecated alias for `tk arrangement inspect`."""
        run_command(
            "arrange inspect",
            lambda: arrangement_inspect_impl(path),
            fmt=fmt,
            as_json=as_json,
            legacy=True,
        )

    @arrange_app.command("validate", hidden=True)
    def arrange_validate_legacy(
        path: Annotated[Path, typer.Argument(help="Arrangement YAML.")],
        fmt: OutputFormat = None,
        as_json: JsonFlag = False,
    ) -> None:
        """Deprecated alias for `tk arrangement validate`."""
        run_command(
            "arrange validate",
            lambda: arrangement_validate_impl(path),
            fmt=fmt,
            as_json=as_json,
            legacy=True,
        )

    @arrange_app.command("diff", hidden=True)
    def arrange_diff_legacy(
        a: Annotated[Path, typer.Argument(help="Old arrangement YAML.")],
        b: Annotated[Path, typer.Argument(help="New arrangement YAML.")],
        fmt: OutputFormat = None,
        as_json: JsonFlag = False,
    ) -> None:
        """Deprecated alias for `tk arrangement diff`."""
        run_command(
            "arrange diff",
            lambda: arrangement_diff_impl(a, b),
            fmt=fmt,
            as_json=as_json,
            legacy=True,
        )

    @arrange_app.command("build", hidden=True)
    def arrange_build_legacy(
        path: Annotated[Path, typer.Argument(help="Arrangement YAML.")],
        out: Annotated[Path | None, typer.Option("--out", "-o")] = None,
        fmt: OutputFormat = None,
        as_json: JsonFlag = False,
    ) -> None:
        """Deprecated alias for `tk arrangement build`."""
        run_command(
            "arrange build",
            lambda: arrangement_build_impl(path, out),
            fmt=fmt,
            as_json=as_json,
            legacy=True,
        )

    app.add_typer(arrange_app, name="arrange", hidden=True)

    # tk qc ... -> tk master analyze / audio check / arrangement validate / daw ardour session check
    qc_app = typer.Typer(
        no_args_is_help=True, hidden=True, help="Deprecated aliases for quality-control commands."
    )

    @qc_app.command("audio", hidden=True)
    def qc_audio_legacy(
        path: Annotated[Path, typer.Argument(help="Audio file.")],
        fmt: OutputFormat = None,
        as_json: JsonFlag = False,
    ) -> None:
        """Deprecated alias for `tk master analyze` (exits 1 when clipping)."""
        run_command(
            "qc audio",
            lambda: master_analyze_impl(path, check_clipping=True),
            fmt=fmt,
            as_json=as_json,
            legacy=True,
        )

    @qc_app.command("waveform", hidden=True)
    def qc_waveform_legacy(
        paths: Annotated[list[Path], typer.Argument(help="Audio files and/or directories.")],
        start_limit: Annotated[float, typer.Option("--start-limit")] = 0.005,
        start8_limit: Annotated[float, typer.Option("--start8-limit")] = 0.020,
        end_limit: Annotated[float, typer.Option("--end-limit")] = 0.005,
        end8_limit: Annotated[float, typer.Option("--end8-limit")] = 0.020,
        dc_limit: Annotated[float, typer.Option("--dc-limit")] = 0.001,
        fmt: OutputFormat = None,
        as_json: JsonFlag = False,
    ) -> None:
        """Deprecated alias for `tk audio check`."""
        run_command(
            "qc waveform",
            lambda: legacy_qc_waveform_impl(
                paths,
                start_limit=start_limit,
                start8_limit=start8_limit,
                end_limit=end_limit,
                end8_limit=end8_limit,
                dc_limit=dc_limit,
            ),
            fmt=fmt,
            as_json=as_json,
            legacy=True,
        )

    @qc_app.command("arrangement", hidden=True)
    def qc_arrangement_legacy(
        path: Annotated[Path, typer.Argument(help="Arrangement YAML.")],
        fmt: OutputFormat = None,
        as_json: JsonFlag = False,
    ) -> None:
        """Deprecated alias for `tk arrangement validate`."""
        run_command(
            "qc arrangement",
            lambda: arrangement_validate_impl(path),
            fmt=fmt,
            as_json=as_json,
            legacy=True,
        )

    @qc_app.command("session", hidden=True)
    def qc_session_legacy(
        path: Annotated[Path, typer.Argument(help="Ardour session directory or .ardour.")],
        fmt: OutputFormat = None,
        as_json: JsonFlag = False,
    ) -> None:
        """Deprecated alias for `tk daw ardour session check`."""
        run_command(
            "qc session",
            lambda: daw_session_check_impl(path),
            fmt=fmt,
            as_json=as_json,
            legacy=True,
        )

    app.add_typer(qc_app, name="qc", hidden=True)

    # tk generate sample -> tk sample generate
    generate_app = typer.Typer(
        no_args_is_help=True, hidden=True, help="Deprecated alias for `tk sample generate`."
    )

    @generate_app.command("sample", hidden=True)
    def generate_sample_legacy(
        prompt: Annotated[str, typer.Option("--prompt")],
        provider_name: Annotated[str, typer.Option("--provider")] = "mozart",
        instrument: Annotated[str | None, typer.Option("--instrument")] = None,
        bpm: BpmOption = None,
        key: Annotated[str | None, typer.Option("--key")] = None,
        bars: Annotated[int | None, typer.Option("--bars", min=1)] = None,
        style: Annotated[str | None, typer.Option("--style")] = None,
        out_dir: Annotated[Path, typer.Option("--out-dir")] = Path("generated"),
        audio_format: Annotated[str, typer.Option("--format")] = "wav",
        dry_run: Annotated[bool, typer.Option("--dry-run")] = False,
        as_json: JsonFlag = False,
    ) -> None:
        """Deprecated alias for `tk sample generate`."""
        run_command(
            "generate sample",
            lambda: sample_generate_impl(
                prompt=prompt,
                provider_name=provider_name,
                instrument=instrument,
                bpm=bpm,
                key=key,
                bars=bars,
                style=style,
                out_dir=out_dir,
                audio_format=audio_format,
                dry_run=dry_run,
            ),
            as_json=as_json,
            legacy=True,
        )

    app.add_typer(generate_app, name="generate", hidden=True)

    # tk skills ... -> tk skill ...
    skills_app = typer.Typer(
        no_args_is_help=True, hidden=True, help="Deprecated alias for `tk skill`."
    )

    @skills_app.command("list", hidden=True)
    def skills_list_legacy(
        fmt: OutputFormat = None,
        as_json: JsonFlag = False,
    ) -> None:
        """Deprecated alias for `tk skill list`."""
        run_command("skills list", skill_list_impl, fmt=fmt, as_json=as_json, legacy=True)

    @skills_app.command("show", hidden=True)
    def skills_show_legacy(
        name: Annotated[str, typer.Argument(help="Skill name, e.g. toikhoi-kit.")],
    ) -> None:
        """Deprecated alias for `tk skill show`."""
        _run_show(name, legacy=True)

    @skills_app.command("install", hidden=True)
    def skills_install_legacy(
        runtime: Annotated[str, typer.Option("--runtime")] = "auto",
        skill: Annotated[str, typer.Option("--skill")] = "*",
        agent: Annotated[str | None, typer.Option("--agent")] = None,
        force: Annotated[bool, typer.Option("--force")] = False,
        cwd: Annotated[Path | None, typer.Option("--cwd")] = None,
        dry_run: Annotated[bool, typer.Option("--dry-run")] = False,
        as_json: Annotated[bool, typer.Option("--json")] = False,
    ) -> None:
        """Deprecated alias for `tk skill install`."""
        _run_install(
            runtime=runtime,
            skill=skill,
            agent=agent,
            force=force,
            cwd=cwd,
            dry_run=dry_run,
            json_output=as_json,
            legacy=True,
        )

    app.add_typer(skills_app, name="skills", hidden=True)


# Keep SeedOption available for alias commands that need deterministic seeds.
_ = SeedOption
