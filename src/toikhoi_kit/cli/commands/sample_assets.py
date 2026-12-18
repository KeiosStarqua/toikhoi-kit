"""Catalog-backed sample CLI commands: inspect, resolve, fetch, verify and QC."""

# ruff: noqa: BLE001, B008

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

import typer

from .._pack_support import (
    CliError,
    _emit,
    _fail_structured,
    _raise_for_exception,
)
from .sample import sample_app

if TYPE_CHECKING:
    from ...packs import Catalog
    from ...packs.search import SearchHit

_LARGE_LIMIT = 1_000_000


def _catalog() -> Catalog:
    from ...packs import Catalog, PackRegistry

    return Catalog(registry=PackRegistry())


def _unknown_uid(uid: str) -> CliError:
    return CliError("not_found", f"unknown asset uid: {uid}", exit_code=4)


@sample_app.command("info")
def sample_info(
    uid: str = typer.Argument(..., help="Fully qualified asset UID (pack-id:asset-id)."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Show full merged metadata, pack, collection, source and checksum fields."""
    try:
        catalog = _catalog()
        info = catalog.get_asset(uid)
        if info is None:
            raise _unknown_uid(uid)
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json)
    human = [
        f"{info['uid']}  {info.get('name')}  kind={info.get('kind')}",
        f"pack: {info['pack_id']}  collection: {info.get('collection_id')}",
        f"instrument: {info.get('instrument')}  bpm: {info.get('bpm')}  key: {info.get('key')}",
        f"tags: {', '.join(info.get('tags') or [])}",
        f"available: {info.get('available')}  path: {info.get('path')}",
        (
            f"source: {info.get('source_file')}#{info.get('source_pointer')} "
            f"(line {info.get('source_line')})"
        ),
        f"sha256: {info.get('sha256') or info.get('declared_sha256')}",
    ]
    _emit(info, human, as_json)


@sample_app.command("source")
def sample_source(
    uid: str = typer.Argument(..., help="Fully qualified asset UID."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Show source file, JSON pointer, line and resolved pack/source roots."""
    try:
        catalog = _catalog()
        source = catalog.source(uid)
        info = catalog.get_asset(uid)
        source_path = Path(source["source_path"])
        root = source_path
        for _ in Path(source["source_file"]).parts:
            root = root.parent
        asset_path = info.get("path") if info else None
        data = {
            "uid": uid,
            "source_root": str(root),
            **source,
            "asset_path": asset_path,
            "available": bool(asset_path and Path(asset_path).is_file()),
        }
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json)
    human = [
        f"source_root: {data['source_root']}",
        f"source_file: {data['source_file']}",
        f"source_pointer: {data['source_pointer']}",
        f"source_line: {data['source_line']}",
        f"source_path: {data['source_path']}",
        f"asset_path: {data['asset_path']} (available={data['available']})",
    ]
    _emit(data, human, as_json)


@sample_app.command("path")
def sample_path_cmd(
    uid: str = typer.Argument(..., help="Fully qualified asset UID."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Resolve an asset UID to its local audio path; fails if unavailable."""
    try:
        from ...packs import AssetResolver

        resolver = AssetResolver(_catalog())
        path = resolver.path(uid)
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json)
    _emit({"uid": uid, "path": str(path), "available": True}, str(path), as_json)


@sample_app.command("fetch")
def sample_fetch(
    uid: str = typer.Argument(..., help="Fully qualified asset UID."),
    out_dir: Path | None = typer.Option(None, "--out", "-o", help="Destination directory."),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Copy an available asset to --out, verifying its recorded SHA-256."""
    try:
        from ...packs import AssetResolver

        resolver = AssetResolver(_catalog())
        dest = resolver.fetch(uid, out_dir or Path("."))
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json)
    data = {"uid": uid, "out": str(dest), "path": str(dest)}
    _emit(data, f"Fetched {uid} to {dest}", as_json)


@sample_app.command("export")
def sample_export(
    uid: str = typer.Argument(..., help="Fully qualified asset UID."),
    output: Path | None = typer.Option(
        None, "--output", "-o", "--out", help="Output file or directory."
    ),
    fmt: str = typer.Option("json", "--format", help="json | yaml"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Export an asset metadata record as JSON or YAML (never credentials)."""
    try:
        import yaml

        if fmt not in ("json", "yaml", "yml"):
            raise CliError("usage_error", "export format must be json or yaml", exit_code=2)
        catalog = _catalog()
        info = catalog.get_asset(uid)
        if info is None:
            raise _unknown_uid(uid)
        export_format = "yaml" if fmt in ("yaml", "yml") else "json"
        record = {"schema_version": 1, **info}
        if output is None:
            _emit(
                record,
                [
                    f"{info['uid']}  {info.get('name')}",
                    f"metadata: {json.dumps(info.get('metadata', {}), ensure_ascii=False)}",
                ],
                as_json,
            )
            return
        out_path = output.expanduser()
        is_dir = out_path.is_dir() or out_path.suffix.lower() not in (".json", ".yaml", ".yml")
        target = (
            out_path / f"{info['asset_id']}.{'yaml' if export_format == 'yaml' else 'json'}"
            if is_dir
            else out_path
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        if export_format == "yaml":
            target.write_text(
                yaml.safe_dump(record, sort_keys=False, allow_unicode=True), encoding="utf-8"
            )
        else:
            target.write_text(
                json.dumps(record, indent=2, ensure_ascii=False, default=str) + "\n",
                encoding="utf-8",
            )
        data = {"uid": uid, "out": str(target), "format": export_format}
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json)
    _emit(data, f"Exported {uid} to {target}", as_json)


@sample_app.command("verify")
def sample_verify(
    uid: str | None = typer.Argument(None, help="Fully qualified asset UID."),
    all_assets: bool = typer.Option(False, "--all", help="Verify every catalog asset."),
    pack_id: list[str] | None = typer.Option(None, "--pack-id"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Check file presence and SHA-256 hashes against recorded values."""
    try:
        from ...packs import AssetResolver, SearchQuery

        if uid is not None and all_assets:
            raise CliError("usage_error", "pass either a UID or --all, not both", exit_code=2)
        if uid is None and not all_assets:
            raise CliError("usage_error", "pass an asset UID or --all", exit_code=2)
        catalog = _catalog()
        resolver = AssetResolver(catalog)
        if uid is not None:
            result = resolver.verify(uid)
            data: dict[str, Any] = result
            results = [result]
        else:
            query = SearchQuery(pack_ids=pack_id or [], limit=_LARGE_LIMIT, offset=0)
            hits = catalog.search(query).results
            results = [resolver.verify(hit.uid) for hit in hits]
            failed = sum(1 for item in results if not item["ok"])
            data = {
                "ok": failed == 0,
                "checked": len(results),
                "failed": failed,
                "results": results,
            }
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json)
    if uid is None or "results" in data:
        human = [
            f"{item['uid']}: {'OK' if item['ok'] else 'FAILED'} ({item['message']})"
            for item in results
        ]
        if not results:
            human = ["No assets to verify."]
    else:
        human = [f"{data['uid']}: {'OK' if data['ok'] else 'FAILED'} ({data['message']})"]
    _emit(data, human, as_json)
    if not all(item["ok"] for item in results):
        _fail_structured(
            "integrity_error",
            "one or more assets failed presence/hash verification",
            as_json=as_json,
            exit_code=7,
            suggestion="Run tk pack build or tk catalog rebuild and check the asset files.",
            details=data,
        )


@sample_app.command("play")
def sample_play(
    uid: str = typer.Argument(..., help="Fully qualified asset UID."),
    player: str | None = typer.Option(
        None, "--player", help="Player command (argv string; no shell is used)."
    ),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Play an available asset locally, or fail clearly when headless/unavailable."""
    try:
        from ...packs import AssetResolver

        path = AssetResolver(_catalog()).path(uid)
        if player:
            base = shlex.split(player)
            if not base:
                raise CliError("usage_error", "--player must not be empty", exit_code=2)
        else:
            env_player = os.environ.get("TK_SAMPLE_PLAYER") or os.environ.get("TK_PLAYER")
            if env_player:
                base = shlex.split(env_player)
            else:
                if sys.platform.startswith("linux") and not (
                    os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
                ):
                    raise CliError(
                        "playback_unavailable",
                        "no display available for local playback; pass --player '<command>'",
                        exit_code=1,
                        suggestion="Use tk sample path/fetch to retrieve the file instead.",
                    )
                base = []
                for candidate, extra_args in (
                    ("ffplay", ["-nodisp", "-autoexit", "-loglevel", "error"]),
                    ("mpv", ["--no-video"]),
                    ("afplay", []),
                ):
                    found = shutil.which(candidate)
                    if found:
                        base = [found, *extra_args]
                        break
                if not base:
                    raise CliError(
                        "playback_unavailable",
                        "no supported audio player found; pass --player '<command>'",
                        exit_code=1,
                        suggestion="Install ffplay/mpv/afplay or pass --player.",
                    )
        argv = [*base, str(path)]
        completed = subprocess.run(argv, check=False)
        if completed.returncode != 0:
            raise CliError(
                "error",
                f"player exited with code {completed.returncode}",
                exit_code=1,
                details={"argv": argv, "returncode": completed.returncode},
            )
        data = {"uid": uid, "path": str(path), "argv": argv, "returncode": completed.returncode}
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json)
    _emit(data, f"Played {uid} via {' '.join(argv)}", as_json)


def _qc_record(catalog: Catalog, uid: str) -> dict[str, Any]:
    info = catalog.get_asset(uid)
    if info is None:
        raise _unknown_uid(uid)
    issues: list[str] = []
    qc_flag = info.get("qc_passed")
    if qc_flag is not True:
        issues.append("QC not passed: qc_passed metadata is missing or false")
    if info.get("quality_status") == "rejected":
        issues.append("quality status is rejected")
    available = bool(info.get("available"))
    audio_issues: list[str] = []
    if not available:
        issues.append("asset file is unavailable")
    else:
        try:
            from ...samples import Sample

            audio_issues = Sample.ingest(Path(info["path"])).validate()
        except Exception as exc:
            audio_issues = [f"cannot analyze audio: {exc}"]
        issues.extend(audio_issues)
    return {
        "uid": uid,
        "ok": not issues,
        "qc_passed": qc_flag is True,
        "quality_status": info.get("quality_status"),
        "available": available,
        "path": info.get("path"),
        "issues": issues,
    }


@sample_app.command("qc")
def sample_qc(
    uid: str | None = typer.Argument(None, help="Fully qualified asset UID."),
    all_assets: bool = typer.Option(False, "--all", help="Check every catalog asset."),
    pack_id: list[str] | None = typer.Option(None, "--pack-id"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Run non-mutating quality checks; missing QC is never treated as passed."""
    try:
        from ...packs import SearchQuery

        if uid is not None and all_assets:
            raise CliError("usage_error", "pass either a UID or --all, not both", exit_code=2)
        if uid is None and not all_assets:
            raise CliError("usage_error", "pass an asset UID or --all", exit_code=2)
        catalog = _catalog()
        if uid is not None:
            record = _qc_record(catalog, uid)
            results = [record]
            data: dict[str, Any] = record
        else:
            query = SearchQuery(pack_ids=pack_id or [], limit=_LARGE_LIMIT, offset=0)
            hits = catalog.search(query).results
            results = [_qc_record(catalog, hit.uid) for hit in hits]
            failed = sum(1 for item in results if not item["ok"])
            data = {
                "ok": failed == 0,
                "checked": len(results),
                "failed": failed,
                "results": results,
            }
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json)
    human: list[str] = []
    for item in results:
        human.append(f"{item['uid']}: {'PASS' if item['ok'] else 'FAIL'}")
        human.extend(f"  - {issue}" for issue in item["issues"])
    if not results:
        human = ["No assets to QC."]
    _emit(data, human, as_json)
    if not all(item["ok"] for item in results):
        _fail_structured(
            "qc_failed",
            "one or more assets failed QC (missing QC is not passed)",
            as_json=as_json,
            exit_code=1,
            details=data,
        )


def _safe_key(value: str | None):
    if not value:
        return None
    try:
        from ...theory import parse_key

        return parse_key(value)
    except (ValueError, TypeError):
        return None


def _add_reason(reasons: list[str], reason: str) -> None:
    if reason not in reasons:
        reasons.append(reason)


def _score_recommendation(
    hit: SearchHit,
    *,
    target_bpm: float | None,
    bpm_tolerance: float,
    target_key: str | None,
    target_chord: str | None,
    target_tags: list[str],
    target_instrument: str | None,
) -> tuple[float, list[str]]:
    score = 0.0
    reasons: list[str] = []
    if target_bpm is not None and hit.bpm is not None and hit.bpm > 0:
        diff = abs(float(hit.bpm) - float(target_bpm))
        if diff <= 1e-6:
            score += 5
            _add_reason(reasons, "bpm:exact")
        elif bpm_tolerance > 0 and diff <= bpm_tolerance:
            score += 3
            _add_reason(reasons, "bpm:tolerance")
        elif bpm_tolerance > 0 and abs(float(hit.bpm) * 2 - target_bpm) <= bpm_tolerance:
            score += 2
            _add_reason(reasons, "bpm:half_time")
        elif bpm_tolerance > 0 and abs(float(hit.bpm) / 2 - target_bpm) <= bpm_tolerance:
            score += 2
            _add_reason(reasons, "bpm:double_time")
        elif bpm_tolerance > 0 and diff <= max(bpm_tolerance * 4, target_bpm * 0.15):
            score += 1
            _add_reason(reasons, "bpm:stretch_candidate")
    if target_key and hit.key:
        if hit.key.lower() == target_key.lower():
            score += 3
            _add_reason(reasons, "key:exact")
        else:
            cand_key = _safe_key(hit.key)
            wanted_key = _safe_key(target_key)
            if cand_key is not None and wanted_key is not None:
                if cand_key.tonic_pc == wanted_key.tonic_pc and cand_key.mode == wanted_key.mode:
                    score += 3
                    _add_reason(reasons, "key:enharmonic")
                elif (
                    wanted_key.mode == "major"
                    and cand_key.mode == "minor"
                    and cand_key.tonic_pc == (wanted_key.tonic_pc + 9) % 12
                ) or (
                    wanted_key.mode == "minor"
                    and cand_key.mode == "major"
                    and cand_key.tonic_pc == (wanted_key.tonic_pc + 3) % 12
                ):
                    score += 2
                    _add_reason(reasons, "key:relative")
    if target_chord and hit.chord and hit.chord.lower() == target_chord.lower():
        score += 2
        _add_reason(reasons, "chord:exact")
    if target_tags:
        hit_tags = {tag.lower() for tag in hit.tags}
        for tag in target_tags:
            if tag.lower() in hit_tags:
                score += 1
                _add_reason(reasons, f"tag:{tag}")
    if target_instrument and hit.instrument:
        wanted = target_instrument.lower()
        found = hit.instrument.lower()
        if wanted in found or found in wanted:
            score += 2
            _add_reason(reasons, f"instrument:{target_instrument}")
    return score, reasons


@sample_app.command("recommend")
def sample_recommend(
    uid: str | None = typer.Argument(None, help="Optional context asset UID."),
    instrument: str | None = typer.Option(None, "--instrument"),
    kind: str | None = typer.Option(None, "--kind"),
    bpm: float | None = typer.Option(None, "--bpm"),
    bpm_tolerance: float = typer.Option(4.0, "--bpm-tolerance"),
    key: str | None = typer.Option(None, "--key"),
    chord: str | None = typer.Option(None, "--chord"),
    tag: list[str] | None = typer.Option(None, "--tag", help="Repeatable tag."),
    pack_id: list[str] | None = typer.Option(None, "--pack-id"),
    collection: list[str] | None = typer.Option(None, "--collection", "--collection-id"),
    limit: int = typer.Option(10, "--limit"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Rank candidate assets by BPM/key/chord/tag context with match reasons."""
    try:
        from ...packs import SearchQuery, SearchResult

        if limit < 1:
            raise CliError("usage_error", "--limit must be >= 1", exit_code=2)
        if bpm is not None and bpm <= 0:
            raise CliError("usage_error", "--bpm must be > 0", exit_code=2)
        if bpm_tolerance < 0:
            raise CliError("usage_error", "--bpm-tolerance must be non-negative", exit_code=2)
        catalog = _catalog()
        target_bpm = bpm
        target_key = key
        target_chord = chord
        target_tags = list(tag or [])
        target_instrument = instrument
        query_filters: dict[str, Any] = {
            "pack_ids": pack_id or [],
            "collection_ids": collection or [],
            "kind": kind,
            "instrument": instrument,
            "limit": _LARGE_LIMIT,
            "offset": 0,
        }
        if uid is not None:
            context = catalog.get_asset(uid)
            if context is None:
                raise _unknown_uid(uid)
            if target_bpm is None:
                target_bpm = context.get("bpm")
            if target_key is None:
                target_key = context.get("key")
            if target_chord is None:
                target_chord = context.get("chord")
            if not target_tags:
                target_tags = list(context.get("tags") or [])
            if target_instrument is None:
                target_instrument = context.get("instrument")
        base = catalog.search(SearchQuery(**query_filters))
        scored: list[tuple[float, SearchHit, list[str]]] = []
        for hit in base.results:
            if uid is not None and hit.uid == uid:
                continue
            score, reasons = _score_recommendation(
                hit,
                target_bpm=target_bpm,
                bpm_tolerance=bpm_tolerance,
                target_key=target_key,
                target_chord=target_chord,
                target_tags=target_tags,
                target_instrument=target_instrument,
            )
            scored.append((score, hit, reasons))
        has_context = any(
            value not in (None, [], "")
            for value in (
                target_bpm,
                target_key,
                target_chord,
                target_tags,
                target_instrument,
            )
        )
        if has_context:
            scored = [item for item in scored if item[0] > 0]
        scored.sort(key=lambda item: (-item[0], item[1].uid))
        total = len(scored)
        selected = scored[:limit]
        hits = [
            hit.model_copy(update={"score": score, "match_reasons": reasons})
            for score, hit, reasons in selected
        ]
        query_info = {
            "uid": uid,
            "bpm": target_bpm,
            "bpm_tolerance": bpm_tolerance,
            "key": target_key,
            "chord": target_chord,
            "tags": target_tags,
            "instrument": target_instrument,
            "kind": kind,
            "pack_ids": pack_id or [],
            "collection_ids": collection or [],
            "limit": limit,
        }
        result = SearchResult(
            catalog_generation=base.catalog_generation,
            query=query_info,
            total=total,
            limit=limit,
            offset=0,
            results=hits,
        )
        data = result.model_dump(mode="json")
        data["recommendations_only"] = True
    except Exception as exc:
        _raise_for_exception(exc, as_json=as_json)
    if not data["results"]:
        human = ["No matching recommendations."]
    else:
        human = [
            f"{hit['uid']}  score={hit['score']} reasons={', '.join(hit['match_reasons'])}"
            for hit in data["results"]
        ]
    _emit(data, human, as_json)
