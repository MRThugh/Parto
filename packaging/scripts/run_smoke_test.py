#!/usr/bin/env python3
"""
Run a non-interactive runtime smoke test against a frozen or installed Parto executable.

Executes Parto with ``--version`` and ``--smoke-test --smoke-test-output <file>``
(plus ``--smoke-test-trace <file>`` for flushed phase-level diagnostics) using an
isolated temporary ``HOME`` / ``USERPROFILE`` and Qt offscreen mode on Linux.

Key reliability guarantees:
- Redirects child stdout/stderr to real files instead of anonymous pipes to avoid
  pipe-buffer deadlocks and inherited-handle EOF hangs on Windows.
- Catches ``subprocess.TimeoutExpired``, terminates the entire child process tree
  (``taskkill /F /T`` on Windows, process-group signals on POSIX), and always writes
  a machine-readable JSON report to ``--report-out`` (including on failure/timeout).
- Preserves raw stdout/stderr/trace/report artifacts into ``--diagnostics-dir`` when
  requested, and never fails on narrow-encoding (e.g. ``cp1252``) host consoles.
"""

from __future__ import annotations

import argparse
import json
import ntpath
import os
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from validate_version import default_repo_root, read_init_version

DEFAULT_TIMEOUT_SECONDS = 60
MAX_EMBEDDED_LOG_BYTES = 65536
MAX_UNPARSED_TRACE_LINES = 100
MAX_QT_MESSAGES = 200


def _configure_stdio_utf8() -> None:
    """Prefer UTF-8 with replacement on runner stdio so Unicode reports never crash on cp1252."""
    for stream in (sys.stdout, sys.stderr):
        if stream is None:
            continue
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError, AttributeError):
                pass


def _safe_print(message: str, stream: Any = None) -> None:
    """Write a line without raising on None, closed, or narrow-encoding streams."""
    target = sys.stdout if stream is None else stream
    if target is None:
        return
    text = message if message.endswith("\n") else f"{message}\n"
    try:
        target.write(text)
        target.flush()
    except UnicodeEncodeError:
        encoding = getattr(target, "encoding", None) or "ascii"
        try:
            safe_text = text.encode(encoding, errors="replace").decode(encoding, errors="replace")
        except LookupError:
            safe_text = text.encode("ascii", errors="replace").decode("ascii")
        try:
            target.write(safe_text)
            target.flush()
        except (OSError, ValueError, UnicodeEncodeError, AttributeError):
            pass
    except (OSError, ValueError, AttributeError):
        pass


def _write_json_atomic(path: Path, payload: Mapping[str, Any]) -> None:
    """Write UTF-8 JSON atomically via temp file + fsync + replace."""
    abs_path = path.resolve()
    abs_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = abs_path.with_name(f".{abs_path.name}.{os.getpid()}.tmp")
    encoded = json.dumps(payload, indent=2, ensure_ascii=False, default=str) + "\n"
    try:
        with open(tmp_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(encoded)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        os.replace(tmp_path, abs_path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _read_log_tail(path: Path, max_bytes: int = MAX_EMBEDDED_LOG_BYTES) -> Tuple[str, bool, int]:
    """Read up to ``max_bytes`` from the tail of a log file using UTF-8 replacement decoding."""
    if not path.is_file():
        return "", False, 0
    try:
        total_bytes = path.stat().st_size
        truncated = total_bytes > max_bytes
        with open(path, "rb") as fh:
            if truncated:
                fh.seek(-max_bytes, os.SEEK_END)
            raw = fh.read()
        return raw.decode("utf-8", errors="replace"), truncated, total_bytes
    except OSError as exc:
        return f"<unable to read log {path}: {exc}>", False, 0


def _load_optional_json(path: Path) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Load a JSON object from disk if present; return (data, error_message)."""
    if not path.is_file():
        return None, None
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
        parsed = json.loads(raw)
    except (OSError, json.JSONDecodeError) as exc:
        return None, f"{type(exc).__name__}: {exc}"
    if not isinstance(parsed, dict):
        return None, f"Expected JSON object, got {type(parsed).__name__}"
    return parsed, None


def _parse_trace_file(trace_path: Path) -> Dict[str, Any]:
    """Parse a JSONL phase trace written by ``main.py --smoke-test-trace``."""
    summary: Dict[str, Any] = {
        "exists": False,
        "event_count": 0,
        "events": [],
        "completed_phases": [],
        "active_phase": None,
        "last_phase": None,
        "error_phase": None,
        "error_message": None,
        "qt_messages": [],
        "unparsed_lines": [],
    }
    if not trace_path.is_file():
        return summary

    summary["exists"] = True
    try:
        raw_lines = trace_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        summary["unparsed_lines"].append(f"<unable to read trace: {exc}>")
        return summary

    for line in raw_lines:
        stripped = line.strip()
        if not stripped:
            continue
        try:
            event = json.loads(stripped)
        except json.JSONDecodeError:
            if len(summary["unparsed_lines"]) < MAX_UNPARSED_TRACE_LINES:
                summary["unparsed_lines"].append(stripped)
            continue
        if not isinstance(event, dict):
            if len(summary["unparsed_lines"]) < MAX_UNPARSED_TRACE_LINES:
                summary["unparsed_lines"].append(stripped)
            continue

        summary["event_count"] += 1
        kind = event.get("kind")
        if kind == "phase":
            phase = event.get("phase")
            status = event.get("status")
            summary["events"].append(event)
            if isinstance(phase, str) and phase:
                if status == "start":
                    summary["active_phase"] = phase
                    summary["last_phase"] = phase
                elif status == "done":
                    if phase not in summary["completed_phases"]:
                        summary["completed_phases"].append(phase)
                    if summary["active_phase"] == phase:
                        summary["active_phase"] = None
                    summary["last_phase"] = phase
                elif status == "error":
                    summary["error_phase"] = phase
                    summary["error_message"] = event.get("error")
                    summary["active_phase"] = phase
                    summary["last_phase"] = phase
        elif kind == "qt":
            if len(summary["qt_messages"]) < MAX_QT_MESSAGES:
                summary["qt_messages"].append(event)
        else:
            summary["events"].append(event)

    return summary


def _build_smoke_env(
    tmp_path: Path,
    base_env: Optional[Mapping[str, str]] = None,
    platform_name: Optional[str] = None,
) -> Dict[str, str]:
    """
    Build an isolated environment dictionary and create all referenced temp directories.

    Sets ``QT_QPA_PLATFORM=offscreen`` on Linux only; leaves the native Windows
    platform plugin (``qwindows.dll``) intact on Windows.
    """
    plat = platform_name if platform_name is not None else sys.platform
    env = dict(os.environ if base_env is None else base_env)

    dirs = {
        "home": tmp_path / "home",
        "appdata": tmp_path / "appdata",
        "localappdata": tmp_path / "localappdata",
        "config": tmp_path / "config",
        "data": tmp_path / "data",
        "cache": tmp_path / "cache",
        "temp": tmp_path / "temp",
    }
    for directory in dirs.values():
        directory.mkdir(parents=True, exist_ok=True)

    home_str = str(dirs["home"])
    temp_str = str(dirs["temp"])

    env["HOME"] = home_str
    env["USERPROFILE"] = home_str
    env["APPDATA"] = str(dirs["appdata"])
    env["LOCALAPPDATA"] = str(dirs["localappdata"])
    env["XDG_CONFIG_HOME"] = str(dirs["config"])
    env["XDG_DATA_HOME"] = str(dirs["data"])
    env["XDG_CACHE_HOME"] = str(dirs["cache"])
    env["TEMP"] = temp_str
    env["TMP"] = temp_str
    env["TMPDIR"] = temp_str

    # Ensure UTF-8 stdio encoding even on redirected pipes on Windows.
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8:replace"
    env["PARTO_REDUCED_MOTION"] = "1"

    if plat == "win32":
        drive, tail = ntpath.splitdrive(home_str)
        if drive:
            env["HOMEDRIVE"] = drive
            env["HOMEPATH"] = tail or "\\"
        env.setdefault("QT_LOGGING_RULES", "qt.qpa.plugin.warning=true;qt.qpa.windows.warning=true")
    elif plat.startswith("linux"):
        env.setdefault("QT_QPA_PLATFORM", "offscreen")

    return env


def _terminate_process_tree(
    proc: subprocess.Popen[Any],
    grace_seconds: float = 2.0,
    platform_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Terminate a child process and all descendants without leaving orphaned processes."""
    info: Dict[str, Any] = {
        "pid": getattr(proc, "pid", None),
        "attempted": False,
        "method": None,
        "terminated": False,
        "returncode": proc.poll(),
        "errors": [],
    }
    if info["returncode"] is not None:
        info["terminated"] = True
        return info

    info["attempted"] = True
    plat = platform_name if platform_name is not None else sys.platform

    if plat == "win32":
        taskkill = shutil.which("taskkill")
        if taskkill and proc.pid is not None:
            info["method"] = "taskkill"
            try:
                res = subprocess.run(
                    [taskkill, "/F", "/T", "/PID", str(proc.pid)],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=10,
                    check=False,
                )
                info["taskkill_returncode"] = res.returncode
                if res.returncode != 0 and res.stderr.strip():
                    info["errors"].append(f"taskkill stderr: {res.stderr.strip()}")
            except (OSError, subprocess.SubprocessError) as exc:
                info["errors"].append(f"taskkill failed: {exc}")
        try:
            proc.wait(timeout=grace_seconds)
        except subprocess.TimeoutExpired:
            pass
        if proc.poll() is None:
            info["method"] = f"{info['method']}+kill" if info["method"] else "proc.kill"
            try:
                proc.kill()
            except OSError as exc:
                info["errors"].append(f"proc.kill failed: {exc}")
    else:
        pgid: Optional[int] = None
        if proc.pid is not None and hasattr(os, "getpgid") and hasattr(os, "killpg"):
            try:
                candidate_pgid = os.getpgid(proc.pid)
                if candidate_pgid != os.getpgrp():
                    pgid = candidate_pgid
            except OSError:
                pgid = None

        if pgid is not None:
            info["method"] = "killpg_sigterm"
            try:
                os.killpg(pgid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            except OSError as exc:
                info["errors"].append(f"killpg SIGTERM failed: {exc}")

            try:
                proc.wait(timeout=grace_seconds)
            except subprocess.TimeoutExpired:
                info["method"] = "killpg_sigkill"

            # Always follow up with SIGKILL on the dedicated process group to clear any
            # descendant that trapped or ignored SIGTERM after the leader exited.
            try:
                os.killpg(pgid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except OSError as exc:
                info["errors"].append(f"killpg SIGKILL failed: {exc}")
        else:
            info["method"] = "proc.terminate"
            try:
                proc.terminate()
            except OSError as exc:
                info["errors"].append(f"proc.terminate failed: {exc}")
            try:
                proc.wait(timeout=grace_seconds)
            except subprocess.TimeoutExpired:
                info["method"] = "proc.kill"
                try:
                    proc.kill()
                except OSError as exc:
                    info["errors"].append(f"proc.kill failed: {exc}")

    if proc.poll() is None:
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired as exc:
            info["errors"].append(f"process did not reap within 5s: {exc}")

    info["returncode"] = proc.poll()
    info["terminated"] = info["returncode"] is not None
    return info


def _run_command_with_timeout(
    cmd: Sequence[str],
    env: Mapping[str, str],
    timeout: float,
    stdout_path: Path,
    stderr_path: Path,
    cwd: Optional[Path] = None,
) -> Dict[str, Any]:
    """Execute ``cmd`` with file-backed stdout/stderr and deterministic process-tree cleanup."""
    stdout_path.parent.mkdir(parents=True, exist_ok=True)
    stderr_path.parent.mkdir(parents=True, exist_ok=True)

    start = time.monotonic()
    timed_out = False
    returncode: Optional[int] = None
    pid: Optional[int] = None
    cleanup: Optional[Dict[str, Any]] = None
    spawn_error: Optional[str] = None

    with open(stdout_path, "wb") as out_fh, open(stderr_path, "wb") as err_fh:
        popen_kwargs: Dict[str, Any] = {
            "stdin": subprocess.DEVNULL,
            "stdout": out_fh,
            "stderr": err_fh,
            "env": dict(env),
            "close_fds": True,
            "cwd": str(cwd) if cwd is not None else None,
        }
        if sys.platform == "win32":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        else:
            popen_kwargs["start_new_session"] = True

        proc: Optional[subprocess.Popen[bytes]] = None
        try:
            proc = subprocess.Popen(list(cmd), **popen_kwargs)
            pid = proc.pid
            returncode = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            if proc is not None:
                cleanup = _terminate_process_tree(proc)
                returncode = cleanup.get("returncode")
        except OSError as exc:
            spawn_error = f"{type(exc).__name__}: {exc}"
        except BaseException:
            if proc is not None and proc.poll() is None:
                _terminate_process_tree(proc)
            raise

    duration = round(time.monotonic() - start, 3)
    stdout_text, stdout_trunc, stdout_bytes = _read_log_tail(stdout_path)
    stderr_text, stderr_trunc, stderr_bytes = _read_log_tail(stderr_path)

    return {
        "command": list(cmd),
        "pid": pid,
        "returncode": returncode,
        "timed_out": timed_out,
        "duration_seconds": duration,
        "stdout": stdout_text,
        "stdout_truncated": stdout_trunc,
        "stdout_bytes": stdout_bytes,
        "stderr": stderr_text,
        "stderr_truncated": stderr_trunc,
        "stderr_bytes": stderr_bytes,
        "cleanup": cleanup,
        "spawn_error": spawn_error,
    }


def _copy_diagnostics(diagnostics_dir: Optional[Path], files: Mapping[str, Path]) -> Dict[str, str]:
    """Copy existing raw diagnostic log files into ``diagnostics_dir``."""
    if diagnostics_dir is None:
        return {}
    copied: Dict[str, str] = {}
    try:
        dest_root = diagnostics_dir.resolve()
        dest_root.mkdir(parents=True, exist_ok=True)
    except OSError:
        return copied

    for label, src in files.items():
        if src.is_file():
            dest = dest_root / src.name
            try:
                shutil.copy2(src, dest)
                copied[label] = str(dest)
            except OSError:
                pass
    return copied


def _platform_info() -> Dict[str, str]:
    return {
        "sys_platform": sys.platform,
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python_version": sys.version.split()[0],
    }


def _build_failure_report(
    *,
    status: str,
    failure_kind: str,
    stage: str,
    failed_phase: str,
    executable: Path,
    command: Sequence[str],
    timeout_seconds: float,
    errors: Sequence[str],
    run_result: Optional[Mapping[str, Any]] = None,
    trace: Optional[Mapping[str, Any]] = None,
    app_report: Optional[Mapping[str, Any]] = None,
    app_report_parse_error: Optional[str] = None,
    expected_version: Optional[str] = None,
    copied_diagnostics: Optional[Mapping[str, str]] = None,
) -> Dict[str, Any]:
    return {
        "status": status,
        "failure_kind": failure_kind,
        "stage": stage,
        "failed_phase": failed_phase,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "executable": str(executable),
        "command": list(command),
        "expected_version": expected_version,
        "timeout_seconds": timeout_seconds,
        "duration_seconds": run_result["duration_seconds"] if run_result else 0.0,
        "platform": _platform_info(),
        "returncode": run_result["returncode"] if run_result else None,
        "timed_out": bool(run_result["timed_out"]) if run_result else False,
        "stdout": run_result["stdout"] if run_result else "",
        "stdout_truncated": bool(run_result["stdout_truncated"]) if run_result else False,
        "stdout_bytes": int(run_result["stdout_bytes"]) if run_result else 0,
        "stderr": run_result["stderr"] if run_result else "",
        "stderr_truncated": bool(run_result["stderr_truncated"]) if run_result else False,
        "stderr_bytes": int(run_result["stderr_bytes"]) if run_result else 0,
        "cleanup": run_result["cleanup"] if run_result else None,
        "trace": dict(trace) if trace is not None else None,
        "app_report": dict(app_report) if app_report is not None else None,
        "app_report_parse_error": app_report_parse_error,
        "diagnostics_files": dict(copied_diagnostics or {}),
        "errors": list(errors),
    }


def _emit_failure_summary(report: Mapping[str, Any], report_out: Optional[Path]) -> None:
    stage = report.get("stage", "unknown")
    phase = report.get("failed_phase", "unknown")
    status = report.get("status", "failed")
    timed_out = report.get("timed_out", False)
    rc = report.get("returncode")
    errors = list(report.get("errors") or [])

    _safe_print(
        f"ERROR: Parto smoke test {status} | stage={stage} | phase={phase} | "
        f"timed_out={timed_out} | returncode={rc} | timeout={report.get('timeout_seconds')}s",
        sys.stderr,
    )
    _safe_print(f"ERROR: Executable: {report.get('executable')}", sys.stderr)
    if report.get("command"):
        _safe_print(f"ERROR: Command: {report.get('command')}", sys.stderr)
    for err in errors:
        _safe_print(f"ERROR: {err}", sys.stderr)

    trace = report.get("trace")
    if isinstance(trace, Mapping):
        _safe_print(
            f"ERROR: Trace exists={trace.get('exists')} events={trace.get('event_count')} "
            f"last_phase={trace.get('last_phase')} active_phase={trace.get('active_phase')} "
            f"completed_phases={trace.get('completed_phases')}",
            sys.stderr,
        )
        qt_msgs = list(trace.get("qt_messages") or [])
        if qt_msgs:
            _safe_print(f"ERROR: Qt messages ({len(qt_msgs)} captured, showing last 20):", sys.stderr)
            for msg in qt_msgs[-20:]:
                _safe_print(
                    f"  [Qt {msg.get('level')} @ {msg.get('phase')}] {msg.get('message')}",
                    sys.stderr,
                )
        unparsed = list(trace.get("unparsed_lines") or [])
        if unparsed:
            _safe_print(f"ERROR: Unparsed trace lines ({len(unparsed)}, showing last 20):", sys.stderr)
            for line in unparsed[-20:]:
                _safe_print(f"  {line}", sys.stderr)

    cleanup = report.get("cleanup")
    if isinstance(cleanup, Mapping) and cleanup.get("attempted"):
        _safe_print(
            f"ERROR: Cleanup method={cleanup.get('method')} terminated={cleanup.get('terminated')} "
            f"errors={cleanup.get('errors')}",
            sys.stderr,
        )

    stdout_text = str(report.get("stdout") or "").strip()
    stderr_text = str(report.get("stderr") or "").strip()
    if stdout_text:
        _safe_print(f"ERROR: STDOUT ({report.get('stdout_bytes')} bytes):\n{stdout_text[-4000:]}", sys.stderr)
    if stderr_text:
        _safe_print(f"ERROR: STDERR ({report.get('stderr_bytes')} bytes):\n{stderr_text[-4000:]}", sys.stderr)
    if report_out is not None:
        _safe_print(f"ERROR: Diagnostic report written to: {report_out.resolve()}", sys.stderr)

    if os.environ.get("GITHUB_ACTIONS") == "true":
        first_err = (errors[0] if errors else "smoke test failed").replace("\r", " ").replace("\n", " ")
        _safe_print(
            f"::error::Parto smoke test failed in stage '{stage}' phase '{phase}' ({status}): {first_err}",
            sys.stderr,
        )


def _infer_failed_phase(trace: Mapping[str, Any], app_report: Optional[Mapping[str, Any]]) -> str:
    if isinstance(app_report, Mapping):
        explicit = app_report.get("failed_phase")
        if isinstance(explicit, str) and explicit:
            return explicit
    for key in ("active_phase", "error_phase", "last_phase"):
        val = trace.get(key)
        if isinstance(val, str) and val:
            return val
    return "startup_before_first_trace"


def main(argv: Optional[List[str]] = None) -> int:
    _configure_stdio_utf8()

    parser = argparse.ArgumentParser(description="Run headless smoke test on a Parto binary.")
    parser.add_argument("--executable", type=Path, required=True, help="Path to Parto executable.")
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=default_repo_root(),
        help="Repository root used to read authoritative version when --expected-version is omitted.",
    )
    parser.add_argument("--expected-version", default=None, help="Expected version string.")
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_SECONDS,
        help="Subprocess timeout in seconds.",
    )
    parser.add_argument(
        "--report-out",
        type=Path,
        default=None,
        help="Optional path to write the generated JSON smoke-test report (written on both success and failure).",
    )
    parser.add_argument(
        "--diagnostics-dir",
        type=Path,
        default=None,
        help="Optional directory to preserve raw stdout, stderr, phase trace, and app report logs.",
    )
    args = parser.parse_args(argv)

    exe = args.executable.resolve()
    if args.timeout <= 0:
        failure = _build_failure_report(
            status="failed",
            failure_kind="invalid_argument",
            stage="preflight",
            failed_phase="preflight",
            executable=exe,
            command=[],
            timeout_seconds=args.timeout,
            errors=[f"--timeout must be positive, got {args.timeout}"],
            expected_version=args.expected_version,
        )
        if args.report_out is not None:
            _write_json_atomic(args.report_out, failure)
        _emit_failure_summary(failure, args.report_out)
        return 1

    expected_version = args.expected_version
    if not expected_version:
        expected_version, _ = read_init_version(args.repo_root.resolve())

    if not exe.is_file():
        failure = _build_failure_report(
            status="failed",
            failure_kind="missing_executable",
            stage="preflight",
            failed_phase="preflight",
            executable=exe,
            command=[str(exe)],
            timeout_seconds=args.timeout,
            errors=[f"Executable not found: {exe}"],
            expected_version=expected_version,
        )
        if args.report_out is not None:
            _write_json_atomic(args.report_out, failure)
        _emit_failure_summary(failure, args.report_out)
        return 1

    with tempfile.TemporaryDirectory(prefix="parto_smoke_", ignore_cleanup_errors=True) as tmp:
        tmp_path = Path(tmp)
        env = _build_smoke_env(tmp_path)

        version_file = tmp_path / "version.txt"
        version_stdout = tmp_path / "version_stdout.log"
        version_stderr = tmp_path / "version_stderr.log"

        report_file = tmp_path / "smoke_report.json"
        trace_file = tmp_path / "smoke_trace.jsonl"
        smoke_stdout = tmp_path / "smoke_stdout.log"
        smoke_stderr = tmp_path / "smoke_stderr.log"

        diag_files = {
            "version_output": version_file,
            "version_stdout": version_stdout,
            "version_stderr": version_stderr,
            "smoke_report": report_file,
            "smoke_trace": trace_file,
            "smoke_stdout": smoke_stdout,
            "smoke_stderr": smoke_stderr,
        }

        def _finalize_failure(failure_kwargs: Dict[str, Any]) -> int:
            copied = _copy_diagnostics(args.diagnostics_dir, diag_files)
            failure = _build_failure_report(copied_diagnostics=copied, **failure_kwargs)
            if args.report_out is not None:
                _write_json_atomic(args.report_out, failure)
            _emit_failure_summary(failure, args.report_out)
            return 1

        try:
            # 1. Verify --version reporting
            ver_cmd = [str(exe), "--version", "--version-output", str(version_file)]
            ver_res = _run_command_with_timeout(ver_cmd, env, args.timeout, version_stdout, version_stderr)
            if ver_res["spawn_error"]:
                return _finalize_failure(
                    dict(
                        status="failed",
                        failure_kind="spawn_error",
                        stage="version_check",
                        failed_phase="version_check",
                        executable=exe,
                        command=ver_cmd,
                        timeout_seconds=args.timeout,
                        expected_version=expected_version,
                        run_result=ver_res,
                        errors=[f"Failed to launch executable for --version: {ver_res['spawn_error']}"],
                    )
                )
            if ver_res["timed_out"]:
                return _finalize_failure(
                    dict(
                        status="timeout",
                        failure_kind="timeout",
                        stage="version_check",
                        failed_phase="version_check",
                        executable=exe,
                        command=ver_cmd,
                        timeout_seconds=args.timeout,
                        expected_version=expected_version,
                        run_result=ver_res,
                        errors=[f"--version timed out after {args.timeout}s"],
                    )
                )
            if ver_res["returncode"] != 0:
                return _finalize_failure(
                    dict(
                        status="failed",
                        failure_kind="nonzero_exit",
                        stage="version_check",
                        failed_phase="version_check",
                        executable=exe,
                        command=ver_cmd,
                        timeout_seconds=args.timeout,
                        expected_version=expected_version,
                        run_result=ver_res,
                        errors=[f"--version exited with code {ver_res['returncode']}"],
                    )
                )

            reported_version = (
                version_file.read_text(encoding="utf-8", errors="replace").strip()
                if version_file.is_file()
                else ver_res["stdout"].strip()
            )
            expected_banner = f"Parto {expected_version}"
            if reported_version != expected_banner:
                return _finalize_failure(
                    dict(
                        status="failed",
                        failure_kind="version_mismatch",
                        stage="version_check",
                        failed_phase="version_check",
                        executable=exe,
                        command=ver_cmd,
                        timeout_seconds=args.timeout,
                        expected_version=expected_version,
                        run_result=ver_res,
                        errors=[f"--version mismatch: expected '{expected_banner}', got '{reported_version}'"],
                    )
                )
            _safe_print(f"OK: --version reported '{reported_version}'")

            # 2. Verify full non-interactive initialization via --smoke-test
            smoke_env = dict(env)
            smoke_env["PARTO_SMOKE_TEST"] = "1"
            smoke_env["PARTO_SMOKE_TEST_OUTPUT"] = str(report_file)
            smoke_env["PARTO_SMOKE_TEST_TRACE"] = str(trace_file)

            smoke_cmd = [
                str(exe),
                "--smoke-test",
                "--smoke-test-output",
                str(report_file),
                "--smoke-test-trace",
                str(trace_file),
            ]
            smoke_res = _run_command_with_timeout(
                smoke_cmd, smoke_env, args.timeout, smoke_stdout, smoke_stderr
            )
            trace_summary = _parse_trace_file(trace_file)
            app_report, parse_error = _load_optional_json(report_file)

            if smoke_res["spawn_error"]:
                return _finalize_failure(
                    dict(
                        status="failed",
                        failure_kind="spawn_error",
                        stage="smoke_test",
                        failed_phase="spawn",
                        executable=exe,
                        command=smoke_cmd,
                        timeout_seconds=args.timeout,
                        expected_version=expected_version,
                        run_result=smoke_res,
                        trace=trace_summary,
                        app_report=app_report,
                        app_report_parse_error=parse_error,
                        errors=[f"Failed to launch executable for --smoke-test: {smoke_res['spawn_error']}"],
                    )
                )

            if smoke_res["timed_out"]:
                failed_phase = _infer_failed_phase(trace_summary, None)
                return _finalize_failure(
                    dict(
                        status="timeout",
                        failure_kind="timeout",
                        stage="smoke_test",
                        failed_phase=failed_phase,
                        executable=exe,
                        command=smoke_cmd,
                        timeout_seconds=args.timeout,
                        expected_version=expected_version,
                        run_result=smoke_res,
                        trace=trace_summary,
                        app_report=app_report,
                        app_report_parse_error=parse_error,
                        errors=[f"--smoke-test timed out after {args.timeout}s during phase '{failed_phase}'"],
                    )
                )

            if parse_error is not None:
                failed_phase = _infer_failed_phase(trace_summary, None)
                return _finalize_failure(
                    dict(
                        status="failed",
                        failure_kind="invalid_report",
                        stage="smoke_test",
                        failed_phase=failed_phase,
                        executable=exe,
                        command=smoke_cmd,
                        timeout_seconds=args.timeout,
                        expected_version=expected_version,
                        run_result=smoke_res,
                        trace=trace_summary,
                        app_report=None,
                        app_report_parse_error=parse_error,
                        errors=[
                            f"--smoke-test wrote invalid JSON report (exit {smoke_res['returncode']}): {parse_error}"
                        ],
                    )
                )

            if app_report is None:
                failed_phase = _infer_failed_phase(trace_summary, None)
                return _finalize_failure(
                    dict(
                        status="failed",
                        failure_kind="missing_report",
                        stage="smoke_test",
                        failed_phase=failed_phase,
                        executable=exe,
                        command=smoke_cmd,
                        timeout_seconds=args.timeout,
                        expected_version=expected_version,
                        run_result=smoke_res,
                        trace=trace_summary,
                        app_report=None,
                        errors=[f"--smoke-test did not write report (exit {smoke_res['returncode']})"],
                    )
                )

            failures: List[str] = [str(item) for item in (app_report.get("errors") or [])]
            if smoke_res["returncode"] != 0:
                failures.append(f"Process exited with code {smoke_res['returncode']}")
            if app_report.get("status") != "ok":
                failures.append(f"Report status is {app_report.get('status')!r}")
            if app_report.get("version") != expected_version:
                failures.append(
                    f"Report version {app_report.get('version')!r} != expected {expected_version!r}"
                )
            if not app_report.get("main_window_initialized"):
                failures.append("MainWindow did not initialize")
            if not app_report.get("svg_image_format"):
                failures.append("Qt SVG imageformat plugin was not loaded")
            if "qt_platform" in app_report and not app_report.get("qt_platform"):
                failures.append("Qt platform plugin name (qt_platform) is empty")
            if app_report.get("frozen") and isinstance(app_report.get("qt_plugins_on_disk"), Mapping):
                missing_plugins = list(app_report["qt_plugins_on_disk"].get("missing") or [])
                if missing_plugins:
                    failures.append(f"Missing required bundled Qt plugins: {missing_plugins}")
            resources = app_report.get("resources")
            locales = set((resources.get("locales") if isinstance(resources, Mapping) else None) or [])
            if not {"en", "fa"}.issubset(locales):
                failures.append(f"Missing required locales in report: {sorted(locales)}")

            if failures:
                failed_phase = _infer_failed_phase(trace_summary, app_report)
                return _finalize_failure(
                    dict(
                        status="failed",
                        failure_kind="assertion_failed",
                        stage="smoke_test",
                        failed_phase=failed_phase,
                        executable=exe,
                        command=smoke_cmd,
                        timeout_seconds=args.timeout,
                        expected_version=expected_version,
                        run_result=smoke_res,
                        trace=trace_summary,
                        app_report=app_report,
                        errors=failures,
                    )
                )

            copied = _copy_diagnostics(args.diagnostics_dir, diag_files)
            output_report = dict(app_report)
            output_report["runner"] = {
                "executable": str(exe),
                "platform": _platform_info(),
                "timeout_seconds": args.timeout,
                "version_duration_seconds": ver_res["duration_seconds"],
                "duration_seconds": smoke_res["duration_seconds"],
                "completed_phases": list(trace_summary["completed_phases"]),
                "trace_event_count": trace_summary["event_count"],
                "qt_message_count": len(trace_summary["qt_messages"]),
                "diagnostics_files": copied,
            }
            if args.report_out is not None:
                _write_json_atomic(args.report_out, output_report)

            _safe_print(json.dumps(output_report, indent=2, ensure_ascii=False, default=str))
        finally:
            # Ensure diagnostic logs are preserved even if an unexpected exception occurs.
            if args.diagnostics_dir is not None:
                _copy_diagnostics(args.diagnostics_dir, diag_files)

    _safe_print(f"OK: Smoke test passed for {exe}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
