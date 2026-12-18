"""`tk vocal lyrics` commands: cached lyrics transcription and query API."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Annotated, Any

import typer

from ..context import run_command
from ..errors import CLIError, ExitCode
from ..options import ComputeTypeOption, DeviceOption, ForceOption, JsonFlag, OutputFormat, WaitFlag
from ..output import CommandResult

lyrics_app = typer.Typer(
    no_args_is_help=True,
    help="Lyrics transcription (AudioShake or local ACE-Step), cached SQLite artifacts and context.",
)
auth_app = typer.Typer(
    no_args_is_help=True,
    help="AudioShake authentication: login, set API key, whoami and logout.",
)
lyrics_app.add_typer(auth_app, name="auth")

AudioArg = Annotated[Path, typer.Argument(help="Vocal audio file.")]
DbOption = Annotated[
    Path | None,
    typer.Option("--db", help="Lyrics SQLite cache path (default: XDG data dir)."),
]
BpmOption = Annotated[
    float | None,
    typer.Option("--bpm", help="Tempo in BPM (required for --bars/context position)."),
]
TimeSignatureOption = Annotated[
    str,
    typer.Option("--time-signature", help="Time signature, e.g. 4/4."),
]
FromOption = Annotated[
    str | None,
    typer.Option("--from", help="Start time, e.g. 30s or 500ms."),
]
ToOption = Annotated[
    str | None,
    typer.Option("--to", help="End time, e.g. 60s."),
]
BarsOption = Annotated[
    str | None,
    typer.Option("--bars", help="1-based inclusive bar range A:B, e.g. 8:16."),
]


def _translate(fn: Any) -> Any:
    from ...lyrics.errors import (
        LyricsNotFoundError,
        LyricsProviderError,
        LyricsValidationError,
    )

    try:
        return fn()
    except CLIError:
        raise
    except LyricsNotFoundError as exc:
        raise CLIError(str(exc), ExitCode.NOT_FOUND) from exc
    except LyricsValidationError as exc:
        raise CLIError(str(exc), ExitCode.USAGE) from exc
    except LyricsProviderError as exc:
        raise CLIError(str(exc), ExitCode.PROVIDER) from exc
    except ValueError as exc:
        raise CLIError(str(exc), ExitCode.USAGE) from exc


def _fmt_ms(ms: int | None) -> str:
    if ms is None:
        return "?"
    total = max(0, int(ms))
    minutes, rem = divmod(total, 60000)
    seconds, millis = divmod(rem, 1000)
    return f"{minutes:02d}:{seconds:02d}.{millis:03d}"


def _window(
    from_value: str | None,
    to_value: str | None,
    bars: str | None,
    bpm: float | None,
    time_signature: str,
) -> tuple[int | None, int | None]:
    from ...lyrics.analysis import window_from_options

    return window_from_options(
        from_value=from_value,
        to_value=to_value,
        bars=bars,
        bpm=bpm,
        time_signature=time_signature,
    )


def vocal_lyrics_transcribe_impl(
    path: Path,
    *,
    provider: str = "audioshake",
    model: str | None = None,
    language: str = "auto",
    wait: bool = True,
    force: bool = False,
    output: Path | None = None,
    timeout: float = 600.0,
    poll_interval: float = 5.0,
    device: str | None = None,
    compute_type: str | None = None,
    db: Path | None = None,
) -> CommandResult:
    from ...lyrics.service import transcribe_audio

    data = _translate(
        lambda: transcribe_audio(
            path,
            provider_name=provider,
            model=model,
            language=language,
            wait=wait,
            force=force,
            output_dir=output,
            timeout=timeout,
            poll_interval=poll_interval,
            device=device,
            compute_type=compute_type,
            db_path=db,
        )
    )
    if data["status"] == "completed":
        human = [
            (
                f"status: completed  artifact_id: {data['artifact_id']}  "
                f"language: {data['language']}  duration_ms: {data['duration_ms']}"
            ),
            (
                f"words: {data['word_count']}  lines: {data['line_count']}  "
                f"cached: {data['cached']}  resumed: {data.get('resumed', False)}"
            ),
        ]
        if data.get("result_dir"):
            human.append(f"artifacts: {data['result_dir']}")
    else:
        human = [
            (
                f"status: {data['status']}  job_id: {data['artifact_id']}  "
                f"task_id: {data.get('task_id')}"
            ),
            "run transcribe again (without --no-wait) to resume and download the result",
        ]
    return CommandResult(
        data=data,
        human=human,
        artifacts=list(data.get("artifacts") or []),
    )


def vocal_lyrics_show_impl(
    path: Path,
    *,
    from_value: str | None = None,
    to_value: str | None = None,
    bars: str | None = None,
    bpm: float | None = None,
    time_signature: str = "4/4",
    db: Path | None = None,
) -> CommandResult:
    from ...lyrics.service import show_lyrics

    start_ms, end_ms = _translate(lambda: _window(from_value, to_value, bars, bpm, time_signature))
    data = _translate(lambda: show_lyrics(path, start_ms=start_ms, end_ms=end_ms, db_path=db))
    lines = data.get("lines") or []
    human = (
        [
            f"[{_fmt_ms(line['start_ms'])}] {line['text']}"
            if line["start_ms"] is not None
            else line["text"]
            for line in lines
        ]
        if lines
        else [data.get("text") or "(no lyrics)"]
    )
    return CommandResult(data=data, human=human)


def vocal_lyrics_words_impl(
    path: Path,
    *,
    from_value: str | None = None,
    to_value: str | None = None,
    bars: str | None = None,
    bpm: float | None = None,
    time_signature: str = "4/4",
    db: Path | None = None,
) -> CommandResult:
    from ...lyrics.service import words_for_audio

    start_ms, end_ms = _translate(lambda: _window(from_value, to_value, bars, bpm, time_signature))
    data = _translate(lambda: words_for_audio(path, start_ms=start_ms, end_ms=end_ms, db_path=db))
    words = data.get("words") or []
    human = (
        [
            f"{w['start_ms']}-{w['end_ms']}ms  {w['text']}"
            if w["start_ms"] is not None
            else w["text"]
            for w in words
        ]
        if words
        else ["No timed words in this range."]
    )
    return CommandResult(data=data, human=human)


def vocal_lyrics_lines_impl(
    path: Path,
    *,
    from_value: str | None = None,
    to_value: str | None = None,
    bars: str | None = None,
    bpm: float | None = None,
    time_signature: str = "4/4",
    db: Path | None = None,
) -> CommandResult:
    from ...lyrics.service import lines_for_audio

    start_ms, end_ms = _translate(lambda: _window(from_value, to_value, bars, bpm, time_signature))
    data = _translate(lambda: lines_for_audio(path, start_ms=start_ms, end_ms=end_ms, db_path=db))
    lines = data.get("lines") or []
    human = (
        [
            f"{line['id']:02d}  [{_fmt_ms(line['start_ms'])} - {_fmt_ms(line['end_ms'])}]  "
            f"{line['text']}"
            for line in lines
        ]
        if lines
        else ["No lyric lines in this range."]
    )
    return CommandResult(data=data, human=human)


def vocal_lyrics_context_impl(
    path: Path,
    *,
    bpm: float | None = None,
    time_signature: str = "4/4",
    from_value: str | None = None,
    to_value: str | None = None,
    bars: str | None = None,
    profile: str = "full",
    include: str | None = None,
    pause_threshold: str = "300ms",
    db: Path | None = None,
) -> CommandResult:
    from ...lyrics.analysis import parse_duration_ms
    from ...lyrics.service import context_for_audio

    start_ms, end_ms = _translate(lambda: _window(from_value, to_value, bars, bpm, time_signature))
    pause_ms = _translate(lambda: parse_duration_ms(pause_threshold))
    data = _translate(
        lambda: context_for_audio(
            path,
            bpm=bpm,
            profile=profile,
            include=include,
            pause_threshold_ms=pause_ms,
            start_ms=start_ms,
            end_ms=end_ms,
            db_path=db,
        )
    )
    stats = data.get("statistics") or {}
    human = [
        (
            f"language={data.get('language')}  bpm={data.get('bpm')}  "
            f"duration_ms={data.get('duration_ms')}"
        )
    ]
    if stats:
        human.append(
            f"lines={stats.get('line_count')}  words={stats.get('word_count')}  "
            f"phrases={stats.get('phrase_count')}  gaps={stats.get('gap_count')}  "
            f"coverage={stats.get('lyric_coverage_ratio')}"
        )
    if isinstance(data.get("lyrics"), str) and data["lyrics"]:
        human.append(data["lyrics"])
    return CommandResult(data=data, human=human)


def vocal_lyrics_auth_set_key_impl(api_key: str | None = None) -> CommandResult:
    from ...lyrics.auth import set_api_key

    if api_key is None:
        if sys.stdin.isatty():
            api_key = typer.prompt("AudioShake API key", hide_input=True)
        else:
            api_key = sys.stdin.read().strip()
    if not api_key or not api_key.strip():
        raise CLIError("AudioShake API key must not be empty", ExitCode.USAGE)
    data = _translate(lambda: set_api_key(api_key))
    return CommandResult(
        data=data,
        human=f"Stored AudioShake API key in {data['path']} (owner-only permissions)",
    )


def vocal_lyrics_auth_login_impl(
    *,
    open_browser: bool = True,
    timeout: float = 300.0,
) -> CommandResult:
    from ...lyrics.auth import login

    def on_url(url: str) -> None:
        if not open_browser:
            typer.echo("Open this URL in a browser to sign in:", err=True)
            typer.echo(url, err=True)

    data = _translate(lambda: login(open_browser=open_browser, timeout=timeout, on_url=on_url))
    return CommandResult(
        data=data,
        human=f"Signed in to AudioShake as {data['signed_in_as']}",
    )


def vocal_lyrics_auth_whoami_impl() -> CommandResult:
    from ...lyrics.auth import whoami

    data = _translate(whoami)
    human: list[str] = []
    if data.get("api_key_source"):
        human.append(
            f"Using API key from {data['api_key_source']} (takes precedence over login session)"
        )
    if data.get("signed_in_as"):
        human.append(f"Signed in to AudioShake as {data['signed_in_as']}")
    if data.get("session_error"):
        human.append(f"Session warning: {data['session_error']}")
    if not human:
        human = [
            (
                "No AudioShake credentials configured. Run "
                "`tk vocal lyrics auth set-key` or `tk vocal lyrics auth login`."
            )
        ]
    warnings = [f"session: {data['session_error']}"] if data.get("session_error") else []
    return CommandResult(data=data, human=human, warnings=warnings)


def vocal_lyrics_auth_logout_impl(*, everything: bool = False) -> CommandResult:
    from ...lyrics.auth import logout

    data = _translate(lambda: logout(everything=everything))
    human = ["Signed out of AudioShake session"]
    if data.get("cleared_api_key"):
        human.append(f"Removed stored API key from {data['credentials_path']}")
    return CommandResult(data=data, human=human)


# ---------------------------------------------------------------------------
# Typer commands
# ---------------------------------------------------------------------------
@auth_app.command("set-key")
def vocal_lyrics_auth_set_key(
    api_key: Annotated[
        str | None,
        typer.Argument(help="API key. Omit to read from stdin or a hidden prompt."),
    ] = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Store an AudioShake API key in the owner-only credentials file."""
    run_command(
        "vocal lyrics auth set-key",
        lambda: vocal_lyrics_auth_set_key_impl(api_key),
        fmt=fmt,
        as_json=as_json,
    )


@auth_app.command("login")
def vocal_lyrics_auth_login(
    no_browser: Annotated[
        bool, typer.Option("--no-browser", help="Print the sign-in URL instead of opening it.")
    ] = False,
    timeout: Annotated[
        float, typer.Option("--timeout", help="Seconds to wait for browser sign-in.")
    ] = 300.0,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Sign in through AudioShake's browser flow and cache the session."""
    run_command(
        "vocal lyrics auth login",
        lambda: vocal_lyrics_auth_login_impl(open_browser=not no_browser, timeout=timeout),
        fmt=fmt,
        as_json=as_json,
    )


@auth_app.command("whoami")
def vocal_lyrics_auth_whoami(
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Show which AudioShake credential would be used (never prints secrets)."""
    run_command(
        "vocal lyrics auth whoami",
        vocal_lyrics_auth_whoami_impl,
        fmt=fmt,
        as_json=as_json,
    )


@auth_app.command("logout")
def vocal_lyrics_auth_logout(
    everything: Annotated[
        bool, typer.Option("--all", help="Forget cached sessions for every API host.")
    ] = False,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Sign out, forget the cached session and remove a stored API key."""
    run_command(
        "vocal lyrics auth logout",
        lambda: vocal_lyrics_auth_logout_impl(everything=everything),
        fmt=fmt,
        as_json=as_json,
    )


@lyrics_app.command("transcribe")
def vocal_lyrics_transcribe(
    path: AudioArg,
    provider: Annotated[
        str, typer.Option("--provider", help="Transcription provider: audioshake or local.")
    ] = "audioshake",
    model: Annotated[
        str | None,
        typer.Option(
            "--model",
            help="Provider model (AudioShake: alignment|transcription; "
            "local: default acestep-transcriber).",
        ),
    ] = None,
    language: Annotated[str, typer.Option("--language", help="ISO 639-1 code, or auto.")] = "auto",
    wait: WaitFlag = True,
    force: ForceOption = False,
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Output directory (default: managed storage)."),
    ] = None,
    timeout: Annotated[float, typer.Option("--timeout", help="Max wait time in seconds.")] = 600.0,
    poll_interval: Annotated[
        float, typer.Option("--poll-interval", help="Seconds between status checks.")
    ] = 5.0,
    device: DeviceOption = None,
    compute_type: ComputeTypeOption = None,
    db: DbOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Transcribe/align a vocal via AudioShake or local ACE-Step; cached by audio SHA-256."""
    run_command(
        "vocal lyrics transcribe",
        lambda: vocal_lyrics_transcribe_impl(
            path,
            provider=provider,
            model=model,
            language=language,
            wait=wait,
            force=force,
            output=output,
            timeout=timeout,
            poll_interval=poll_interval,
            device=device,
            compute_type=compute_type,
            db=db,
        ),
        fmt=fmt,
        as_json=as_json,
    )


@lyrics_app.command("show")
def vocal_lyrics_show(
    path: AudioArg,
    from_value: FromOption = None,
    to_value: ToOption = None,
    bars: BarsOption = None,
    bpm: BpmOption = None,
    time_signature: TimeSignatureOption = "4/4",
    db: DbOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Show cached lyrics text (optionally filtered by time or bars)."""
    run_command(
        "vocal lyrics show",
        lambda: vocal_lyrics_show_impl(
            path,
            from_value=from_value,
            to_value=to_value,
            bars=bars,
            bpm=bpm,
            time_signature=time_signature,
            db=db,
        ),
        fmt=fmt,
        as_json=as_json,
    )


@lyrics_app.command("words")
def vocal_lyrics_words(
    path: AudioArg,
    from_value: FromOption = None,
    to_value: ToOption = None,
    bars: BarsOption = None,
    bpm: BpmOption = None,
    time_signature: TimeSignatureOption = "4/4",
    db: DbOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """List cached word timestamps (optionally filtered by time or bars)."""
    run_command(
        "vocal lyrics words",
        lambda: vocal_lyrics_words_impl(
            path,
            from_value=from_value,
            to_value=to_value,
            bars=bars,
            bpm=bpm,
            time_signature=time_signature,
            db=db,
        ),
        fmt=fmt,
        as_json=as_json,
    )


@lyrics_app.command("lines")
def vocal_lyrics_lines(
    path: AudioArg,
    from_value: FromOption = None,
    to_value: ToOption = None,
    bars: BarsOption = None,
    bpm: BpmOption = None,
    time_signature: TimeSignatureOption = "4/4",
    db: DbOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """List cached lyric lines with timestamps and word counts."""
    run_command(
        "vocal lyrics lines",
        lambda: vocal_lyrics_lines_impl(
            path,
            from_value=from_value,
            to_value=to_value,
            bars=bars,
            bpm=bpm,
            time_signature=time_signature,
            db=db,
        ),
        fmt=fmt,
        as_json=as_json,
    )


@lyrics_app.command("context")
def vocal_lyrics_context(
    path: AudioArg,
    bpm: BpmOption = None,
    time_signature: TimeSignatureOption = "4/4",
    from_value: FromOption = None,
    to_value: ToOption = None,
    bars: BarsOption = None,
    profile: Annotated[
        str,
        typer.Option("--profile", help="text, arrangement, alignment or full."),
    ] = "full",
    include: Annotated[
        str | None,
        typer.Option(
            "--include",
            help="Comma list: lyrics,lines,words,phrases,gaps,sections,statistics.",
        ),
    ] = None,
    pause_threshold: Annotated[
        str,
        typer.Option("--pause-threshold", help="Phrase pause threshold, e.g. 300ms."),
    ] = "300ms",
    db: DbOption = None,
    fmt: OutputFormat = None,
    as_json: JsonFlag = False,
) -> None:
    """Assemble cached lyrics, lines, words, phrases, gaps and sections for agents."""
    run_command(
        "vocal lyrics context",
        lambda: vocal_lyrics_context_impl(
            path,
            bpm=bpm,
            time_signature=time_signature,
            from_value=from_value,
            to_value=to_value,
            bars=bars,
            profile=profile,
            include=include,
            pause_threshold=pause_threshold,
            db=db,
        ),
        fmt=fmt,
        as_json=as_json,
    )
