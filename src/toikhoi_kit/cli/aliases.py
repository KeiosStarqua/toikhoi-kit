"""Deprecated aliases kept for backward compatibility during migration."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from .context import run_command
from .options import BpmOption, JsonFlag, OutputFormat


def _build_arrange_app() -> typer.Typer:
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

        def impl():
            from .commands.arrangement import arrangement_inspect_impl

            return arrangement_inspect_impl(path)

        run_command("arrange inspect", impl, fmt=fmt, as_json=as_json, legacy=True)

    @arrange_app.command("validate", hidden=True)
    def arrange_validate_legacy(
        path: Annotated[Path, typer.Argument(help="Arrangement YAML.")],
        fmt: OutputFormat = None,
        as_json: JsonFlag = False,
    ) -> None:
        """Deprecated alias for `tk arrangement validate`."""

        def impl():
            from .commands.arrangement import arrangement_validate_impl

            return arrangement_validate_impl(path)

        run_command("arrange validate", impl, fmt=fmt, as_json=as_json, legacy=True)

    @arrange_app.command("diff", hidden=True)
    def arrange_diff_legacy(
        a: Annotated[Path, typer.Argument(help="Old arrangement YAML.")],
        b: Annotated[Path, typer.Argument(help="New arrangement YAML.")],
        fmt: OutputFormat = None,
        as_json: JsonFlag = False,
    ) -> None:
        """Deprecated alias for `tk arrangement diff`."""

        def impl():
            from .commands.arrangement import arrangement_diff_impl

            return arrangement_diff_impl(a, b)

        run_command("arrange diff", impl, fmt=fmt, as_json=as_json, legacy=True)

    @arrange_app.command("build", hidden=True)
    def arrange_build_legacy(
        path: Annotated[Path, typer.Argument(help="Arrangement YAML.")],
        out: Annotated[Path | None, typer.Option("--out", "-o")] = None,
        fmt: OutputFormat = None,
        as_json: JsonFlag = False,
    ) -> None:
        """Deprecated alias for `tk arrangement build`."""

        def impl():
            from .commands.arrangement import arrangement_build_impl

            return arrangement_build_impl(path, out)

        run_command("arrange build", impl, fmt=fmt, as_json=as_json, legacy=True)

    return arrange_app


def _build_qc_app() -> typer.Typer:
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

        def impl():
            from .commands.master import master_analyze_impl

            return master_analyze_impl(path, check_clipping=True)

        run_command("qc audio", impl, fmt=fmt, as_json=as_json, legacy=True)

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

        def impl():
            from .commands.audio import legacy_qc_waveform_impl

            return legacy_qc_waveform_impl(
                paths,
                start_limit=start_limit,
                start8_limit=start8_limit,
                end_limit=end_limit,
                end8_limit=end8_limit,
                dc_limit=dc_limit,
            )

        run_command("qc waveform", impl, fmt=fmt, as_json=as_json, legacy=True)

    @qc_app.command("arrangement", hidden=True)
    def qc_arrangement_legacy(
        path: Annotated[Path, typer.Argument(help="Arrangement YAML.")],
        fmt: OutputFormat = None,
        as_json: JsonFlag = False,
    ) -> None:
        """Deprecated alias for `tk arrangement validate`."""

        def impl():
            from .commands.arrangement import arrangement_validate_impl

            return arrangement_validate_impl(path)

        run_command("qc arrangement", impl, fmt=fmt, as_json=as_json, legacy=True)

    @qc_app.command("session", hidden=True)
    def qc_session_legacy(
        path: Annotated[Path, typer.Argument(help="Ardour session directory or .ardour.")],
        fmt: OutputFormat = None,
        as_json: JsonFlag = False,
    ) -> None:
        """Deprecated alias for `tk daw ardour session check`."""

        def impl():
            from .commands.daw import daw_session_check_impl

            return daw_session_check_impl(path)

        run_command("qc session", impl, fmt=fmt, as_json=as_json, legacy=True)

    return qc_app


def _build_generate_app() -> typer.Typer:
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

        def impl():
            from .commands.sample import sample_generate_impl

            return sample_generate_impl(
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
            )

        run_command("generate sample", impl, as_json=as_json, legacy=True)

    return generate_app


def _build_skills_app() -> typer.Typer:
    skills_app = typer.Typer(
        no_args_is_help=True, hidden=True, help="Deprecated alias for `tk skill`."
    )

    @skills_app.command("list", hidden=True)
    def skills_list_legacy(
        fmt: OutputFormat = None,
        as_json: JsonFlag = False,
    ) -> None:
        """Deprecated alias for `tk skill list`."""

        def impl():
            from .commands.skill import skill_list_impl

            return skill_list_impl()

        run_command("skills list", impl, fmt=fmt, as_json=as_json, legacy=True)

    @skills_app.command("show", hidden=True)
    def skills_show_legacy(
        name: Annotated[str, typer.Argument(help="Skill name, e.g. toikhoi-kit.")],
    ) -> None:
        """Deprecated alias for `tk skill show`."""
        from .commands.skill import _run_show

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
        from .commands.skill import _run_install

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

    return skills_app


def get_alias_app(name: str) -> typer.Typer:
    """Build one hidden legacy alias group on demand."""
    builders = {
        "arrange": _build_arrange_app,
        "qc": _build_qc_app,
        "generate": _build_generate_app,
        "skills": _build_skills_app,
    }
    return builders[name]()
