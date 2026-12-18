#!/usr/bin/env python3
"""
Run a non-interactive runtime smoke test against a frozen or installed Parto executable.

Executes Parto with ``--version`` and ``--smoke-test --smoke-test-output <file>``
using an isolated temporary ``HOME`` / ``USERPROFILE`` and Qt offscreen mode on Linux,
so host user data is never touched and windowed Windows binaries (``console=False``)
report structured JSON results reliably without an attached console.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import List, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from validate_version import default_repo_root, read_init_version


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run headless smoke test on a Parto binary.")
    parser.add_argument("--executable", type=Path, required=True, help="Path to Parto executable.")
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=default_repo_root(),
        help="Repository root used to read authoritative version when --expected-version is omitted.",
    )
    parser.add_argument("--expected-version", default=None, help="Expected version string.")
    parser.add_argument("--timeout", type=int, default=60, help="Subprocess timeout in seconds.")
    parser.add_argument(
        "--report-out",
        type=Path,
        default=None,
        help="Optional path to copy the generated JSON smoke-test report.",
    )
    args = parser.parse_args(argv)

    exe = args.executable.resolve()
    if not exe.is_file():
        print(f"ERROR: Executable not found: {exe}", file=sys.stderr)
        return 1

    expected_version = args.expected_version
    if not expected_version:
        expected_version, _ = read_init_version(args.repo_root.resolve())

    with tempfile.TemporaryDirectory(prefix="parto_smoke_") as tmp:
        tmp_path = Path(tmp)
        fake_home = tmp_path / "home"
        fake_home.mkdir()
        version_file = tmp_path / "version.txt"
        report_file = tmp_path / "smoke_report.json"

        env = os.environ.copy()
        env["HOME"] = str(fake_home)
        env["USERPROFILE"] = str(fake_home)
        env["APPDATA"] = str(tmp_path / "appdata")
        env["LOCALAPPDATA"] = str(tmp_path / "localappdata")
        env["XDG_CONFIG_HOME"] = str(tmp_path / "config")
        env["XDG_DATA_HOME"] = str(tmp_path / "data")
        env["XDG_CACHE_HOME"] = str(tmp_path / "cache")
        if sys.platform.startswith("linux"):
            env.setdefault("QT_QPA_PLATFORM", "offscreen")

        # 1. Verify --version reporting
        ver_proc = subprocess.run(
            [str(exe), "--version", "--version-output", str(version_file)],
            env=env,
            capture_output=True,
            text=True,
            timeout=args.timeout,
            check=False,
        )
        if ver_proc.returncode != 0:
            print(f"ERROR: --version exited with {ver_proc.returncode}: {ver_proc.stderr}", file=sys.stderr)
            return 1
        reported_version = version_file.read_text(encoding="utf-8").strip() if version_file.is_file() else ver_proc.stdout.strip()
        expected_banner = f"Parto {expected_version}"
        if reported_version != expected_banner:
            print(
                f"ERROR: --version mismatch: expected '{expected_banner}', got '{reported_version}'",
                file=sys.stderr,
            )
            return 1
        print(f"OK: --version reported '{reported_version}'")

        # 2. Verify full non-interactive initialization via --smoke-test
        smoke_proc = subprocess.run(
            [str(exe), "--smoke-test", "--smoke-test-output", str(report_file)],
            env=env,
            capture_output=True,
            text=True,
            timeout=args.timeout,
            check=False,
        )
        if not report_file.is_file():
            print(
                f"ERROR: --smoke-test did not write report (exit {smoke_proc.returncode}).\n"
                f"STDOUT: {smoke_proc.stdout}\nSTDERR: {smoke_proc.stderr}",
                file=sys.stderr,
            )
            return 1

        raw_report = report_file.read_text(encoding="utf-8")
        if args.report_out is not None:
            args.report_out.parent.mkdir(parents=True, exist_ok=True)
            args.report_out.write_text(raw_report, encoding="utf-8")

        report = json.loads(raw_report)
        print(json.dumps(report, indent=2, ensure_ascii=False))

        failures: List[str] = list(report.get("errors") or [])
        if smoke_proc.returncode != 0:
            failures.append(f"Process exited with code {smoke_proc.returncode}")
        if report.get("status") != "ok":
            failures.append(f"Report status is {report.get('status')!r}")
        if report.get("version") != expected_version:
            failures.append(
                f"Report version {report.get('version')!r} != expected {expected_version!r}"
            )
        if not report.get("main_window_initialized"):
            failures.append("MainWindow did not initialize")
        if not report.get("svg_image_format"):
            failures.append("Qt SVG imageformat plugin was not loaded")
        locales = set(report.get("resources", {}).get("locales") or [])
        if not {"en", "fa"}.issubset(locales):
            failures.append(f"Missing required locales in report: {sorted(locales)}")

        if failures:
            for item in failures:
                print(f"ERROR: {item}", file=sys.stderr)
            return 1

    print(f"OK: Smoke test passed for {exe}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
