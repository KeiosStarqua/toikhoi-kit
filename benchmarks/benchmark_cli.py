"""Benchmark `tk` CLI startup latency and peak RSS against the v0.2 targets."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path

TARGETS: dict[str, dict[str, float | None]] = {
    "version": {"ms": 50.0, "rss_mb": 35.0},
    "help": {"ms": 100.0, "rss_mb": 35.0},
    "version-json": {"ms": None, "rss_mb": 35.0},
    "rhythm-preset-list": {"ms": None, "rss_mb": 35.0},
}

CASES = (
    ("version", ["--version"]),
    ("help", ["--help"]),
    ("version-json", ["version", "--json"]),
    ("rhythm-preset-list", ["rhythm", "preset", "list", "--json"]),
)


def _tk_command() -> list[str]:
    sibling = Path(sys.executable).with_name("tk")
    if sibling.exists():
        return [str(sibling)]
    found = shutil.which("tk")
    if found:
        return [found]
    return [sys.executable, "-c", "from toikhoi_kit.cli import main; main()"]


def _measure(prefix: list[str], args: list[str]) -> tuple[float, float]:
    start = time.perf_counter()
    proc = subprocess.Popen(
        [*prefix, *args],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    _, status, usage = os.wait4(proc.pid, 0)
    elapsed_ms = (time.perf_counter() - start) * 1000.0
    proc.returncode = os.waitstatus_to_exitcode(status)
    return elapsed_ms, usage.ru_maxrss / 1024.0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=5, help="Runs per case (median reported).")
    parser.add_argument("--check", action="store_true", help="Fail when a target is exceeded.")
    parser.add_argument("--json", action="store_true", help="Print machine-readable results.")
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be >= 1")

    prefix = _tk_command()
    results: dict[str, dict[str, float | bool | None]] = {}
    failed = False
    for name, command in CASES:
        samples = [_measure(prefix, command) for _ in range(args.runs)]
        ms = statistics.median(item[0] for item in samples)
        rss_mb = statistics.median(item[1] for item in samples)
        limits = TARGETS.get(name, {})
        ok = True
        if limits.get("ms") is not None and ms > limits["ms"]:  # type: ignore[operator]
            ok = False
        if limits.get("rss_mb") is not None and rss_mb > limits["rss_mb"]:  # type: ignore[operator]
            ok = False
        failed = failed or not ok
        results[name] = {
            "median_ms": round(ms, 1),
            "peak_rss_mb": round(rss_mb, 1),
            "target_ms": limits.get("ms"),
            "target_rss_mb": limits.get("rss_mb"),
            "ok": ok,
        }
        if not args.json:
            marker = "OK" if ok else "FAIL"
            print(
                f"{name:<22} {ms:7.1f} ms  {rss_mb:5.1f} MB  "
                f"[{marker}] target: {limits.get('ms') or '-'} ms, "
                f"{limits.get('rss_mb') or '-'} MB"
            )
    if args.json:
        print(json.dumps(results, indent=2))
    if args.check and failed:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
