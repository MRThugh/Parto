# main.py
"""
Parto - A fast, modern, and lightweight desktop image editor.
Author & Maintainer: Ali Kamrani (علی کامرانی)
"""

import os
import sys


def resource_path(relative_path: str) -> str:
    """
    Get absolute path to a bundled resource, compatible with:
    - PyInstaller frozen one-file and one-folder (v6+ ``_internal``) bundles (``sys._MEIPASS``)
    - Frozen executables with adjacent assets (``sys.executable`` directory)
    - Standard Python source execution on Windows and Linux
    """
    candidates = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(os.path.abspath(meipass))
    if getattr(sys, "frozen", False):
        candidates.append(os.path.dirname(os.path.abspath(sys.executable)))
    candidates.append(os.path.abspath(os.path.dirname(__file__)))

    for base_path in candidates:
        candidate = os.path.join(base_path, relative_path)
        if os.path.exists(candidate):
            return candidate

    return os.path.join(candidates[0], relative_path)


def _write_stream_safe(stream: object, message: str) -> None:
    """Write text to stdout/stderr without failing on None, closed, or narrow-encoding (e.g. cp1252) streams."""
    if stream is None:
        return
    text = message if message.endswith("\n") else f"{message}\n"
    try:
        stream.write(text)  # type: ignore[attr-defined]
        stream.flush()  # type: ignore[attr-defined]
    except UnicodeEncodeError:
        encoding = getattr(stream, "encoding", None) or "ascii"
        try:
            safe_text = text.encode(encoding, errors="replace").decode(encoding, errors="replace")
        except LookupError:
            safe_text = text.encode("ascii", errors="replace").decode("ascii")
        try:
            stream.write(safe_text)  # type: ignore[attr-defined]
            stream.flush()  # type: ignore[attr-defined]
        except (OSError, ValueError, UnicodeEncodeError, AttributeError):
            pass
    except (OSError, ValueError, AttributeError):
        pass


def _write_stderr_safe(message: str) -> None:
    """Write text to stderr without failing on None, closed, or narrow-encoding streams."""
    _write_stream_safe(sys.stderr, message)


def _write_text_safe(message: str, output_path: str | None = None) -> None:
    """Write output atomically to a UTF-8 file (if given) and safely to stdout when attached."""
    text = message if message.endswith("\n") else f"{message}\n"
    if output_path:
        abs_path = os.path.abspath(output_path)
        parent = os.path.dirname(abs_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        tmp_path = f"{abs_path}.{os.getpid()}.tmp"
        try:
            with open(tmp_path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
                fh.flush()
                try:
                    os.fsync(fh.fileno())
                except OSError:
                    pass
            os.replace(tmp_path, abs_path)
        finally:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
    stream = sys.stdout
    if stream is not None:
        try:
            stream.write(text)
            stream.flush()
        except UnicodeEncodeError:
            encoding = getattr(stream, "encoding", None) or "ascii"
            try:
                safe_text = text.encode(encoding, errors="replace").decode(encoding, errors="replace")
            except LookupError:
                safe_text = text.encode("ascii", errors="replace").decode("ascii")
            try:
                stream.write(safe_text)
                stream.flush()
            except (OSError, ValueError, UnicodeEncodeError, AttributeError):
                pass
        except (OSError, ValueError, AttributeError):
            pass


def _parse_cli_flags(argv: list[str]) -> tuple[dict[str, object], list[str]]:
    """Extract Parto-specific CLI flags while leaving Qt flags untouched for QApplication."""
    flags: dict[str, object] = {
        "version": False,
        "version_output": None,
        "smoke_test": os.environ.get("PARTO_SMOKE_TEST", "").strip() == "1",
        "smoke_test_output": os.environ.get("PARTO_SMOKE_TEST_OUTPUT") or None,
        "smoke_test_trace": os.environ.get("PARTO_SMOKE_TEST_TRACE") or None,
    }
    remaining = [argv[0]] if argv else ["parto"]
    idx = 1
    while idx < len(argv):
        arg = argv[idx]
        if arg in ("--version", "-V"):
            flags["version"] = True
        elif arg == "--version-output" and idx + 1 < len(argv):
            idx += 1
            flags["version_output"] = argv[idx]
        elif arg.startswith("--version-output="):
            flags["version_output"] = arg.split("=", 1)[1]
        elif arg == "--smoke-test":
            flags["smoke_test"] = True
        elif arg == "--smoke-test-output" and idx + 1 < len(argv):
            idx += 1
            flags["smoke_test_output"] = argv[idx]
        elif arg.startswith("--smoke-test-output="):
            flags["smoke_test_output"] = arg.split("=", 1)[1]
        elif arg == "--smoke-test-trace" and idx + 1 < len(argv):
            idx += 1
            flags["smoke_test_trace"] = argv[idx]
        elif arg.startswith("--smoke-test-trace="):
            flags["smoke_test_trace"] = arg.split("=", 1)[1]
        else:
            remaining.append(arg)
        idx += 1
    return flags, remaining


def _enable_windows_non_interactive_mode() -> dict[str, object]:
    """Suppress blocking Win32/CRT/WER modal error dialogs during non-interactive smoke tests."""
    info: dict[str, object] = {"applicable": sys.platform == "win32"}
    if sys.platform != "win32":
        return info
    try:
        import ctypes

        sem_failcriticalerrors = 0x0001
        sem_nogpfaulterrorbox = 0x0002
        sem_noopenfileerrorbox = 0x8000
        mode = sem_failcriticalerrors | sem_nogpfaulterrorbox | sem_noopenfileerrorbox
        ctypes.windll.kernel32.SetErrorMode(mode)  # type: ignore[attr-defined]
        info["set_error_mode"] = mode
    except Exception as exc:
        info["set_error_mode_error"] = str(exc)

    try:
        import ctypes

        for crt_name in ("ucrtbase", "msvcrt"):
            try:
                crt = ctypes.CDLL(crt_name)
                if hasattr(crt, "_set_abort_behavior"):
                    # Clear _WRITE_ABORT_MSG (0x1) and _CALL_REPORTFAULT (0x2)
                    crt._set_abort_behavior(0, 0x1 | 0x2)
                    info["abort_behavior_suppressed"] = crt_name
                    break
            except OSError:
                continue
    except Exception as exc:
        info["abort_behavior_error"] = str(exc)

    return info


class _SmokeTracer:
    """Lightweight flushed JSONL phase recorder used strictly during ``--smoke-test`` runs."""

    _MAX_QT_MESSAGES = 200

    def __init__(self, trace_path: str | None) -> None:
        import threading
        import time

        self._lock = threading.Lock()
        self._monotonic = time.monotonic
        self._start = time.monotonic()
        self.trace_path = os.path.abspath(trace_path) if trace_path else None
        self.current_phase: str | None = None
        self.last_phase: str | None = None
        self.completed_phases: list[str] = []
        self.events: list[dict[str, object]] = []
        self.qt_messages: list[dict[str, object]] = []
        self._fh = None
        if self.trace_path:
            try:
                parent = os.path.dirname(self.trace_path)
                if parent:
                    os.makedirs(parent, exist_ok=True)
                self._fh = open(self.trace_path, "w", encoding="utf-8", newline="\n")
            except OSError:
                self._fh = None

    def _elapsed_ms(self) -> float:
        return round((self._monotonic() - self._start) * 1000.0, 2)

    def _write_line(self, payload: dict[str, object]) -> None:
        import json

        with self._lock:
            if self._fh is None:
                return
            try:
                self._fh.write(json.dumps(payload, ensure_ascii=True, default=str) + "\n")
                self._fh.flush()
                try:
                    os.fsync(self._fh.fileno())
                except OSError:
                    pass
            except (OSError, ValueError):
                pass

    def start(self, phase: str, **detail: object) -> None:
        from datetime import datetime, timezone

        self.current_phase = phase
        self.last_phase = phase
        event: dict[str, object] = {
            "kind": "phase",
            "phase": phase,
            "status": "start",
            "elapsed_ms": self._elapsed_ms(),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        if detail:
            event["detail"] = detail
        self.events.append(event)
        self._write_line(event)

    def done(self, phase: str, **detail: object) -> None:
        from datetime import datetime, timezone

        if phase not in self.completed_phases:
            self.completed_phases.append(phase)
        if self.current_phase == phase:
            self.current_phase = None
        self.last_phase = phase
        event: dict[str, object] = {
            "kind": "phase",
            "phase": phase,
            "status": "done",
            "elapsed_ms": self._elapsed_ms(),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        if detail:
            event["detail"] = detail
        self.events.append(event)
        self._write_line(event)

    def error(self, phase: str, message: str, traceback_text: str | None = None) -> None:
        from datetime import datetime, timezone

        self.current_phase = phase
        self.last_phase = phase
        event: dict[str, object] = {
            "kind": "phase",
            "phase": phase,
            "status": "error",
            "elapsed_ms": self._elapsed_ms(),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "error": message,
        }
        if traceback_text:
            event["traceback"] = traceback_text
        self.events.append(event)
        self._write_line(event)

    def qt_message(self, level: str, text: str) -> None:
        entry: dict[str, object] = {
            "kind": "qt",
            "level": level,
            "phase": self.current_phase or self.last_phase,
            "elapsed_ms": self._elapsed_ms(),
            "message": text,
        }
        with self._lock:
            if len(self.qt_messages) < self._MAX_QT_MESSAGES:
                self.qt_messages.append(entry)
        self._write_line(entry)

    def close(self) -> None:
        with self._lock:
            if self._fh is not None:
                try:
                    self._fh.flush()
                    try:
                        os.fsync(self._fh.fileno())
                    except OSError:
                        pass
                    self._fh.close()
                except (OSError, ValueError):
                    pass
                self._fh = None


def _active_thread_snapshot() -> list[dict[str, object]]:
    import threading

    main_thread = threading.main_thread()
    return [
        {
            "name": th.name,
            "daemon": bool(th.daemon),
            "alive": bool(th.is_alive()),
            "is_main": th is main_thread,
        }
        for th in threading.enumerate()
    ]


def _check_qt_plugins_on_disk(library_paths: list[str]) -> dict[str, object]:
    if sys.platform == "win32":
        required = (
            os.path.join("platforms", "qwindows.dll"),
            os.path.join("imageformats", "qsvg.dll"),
            os.path.join("iconengines", "qsvgicon.dll"),
        )
    else:
        required = (
            os.path.join("platforms", "libqxcb.so"),
            os.path.join("platforms", "libqoffscreen.so"),
            os.path.join("imageformats", "libqsvg.so"),
            os.path.join("iconengines", "libqsvgicon.so"),
        )

    search_roots = list(library_paths)
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        for rel in (
            ("PySide6", "plugins"),
            ("PySide6", "Qt", "plugins"),
            ("PySide6", "Qt6", "plugins"),
        ):
            cand = os.path.join(meipass, *rel)
            if os.path.isdir(cand) and cand not in search_roots:
                search_roots.append(cand)

    found: dict[str, str | None] = {}
    for rel_plugin in required:
        key = rel_plugin.replace("\\", "/")
        matched: str | None = None
        for root in search_roots:
            candidate = os.path.join(root, rel_plugin)
            if os.path.isfile(candidate):
                matched = candidate
                break
        found[key] = matched

    return {
        "search_roots": search_roots,
        "required": found,
        "missing": [k for k, v in found.items() if v is None],
    }


def _pump_events_bounded(app: object, max_ms: int = 200) -> None:
    """Process pending Qt events with a strict time bound so smoke testing cannot spin."""
    from PySide6.QtCore import QEventLoop

    try:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, max_ms)  # type: ignore[attr-defined]
    except TypeError:
        app.processEvents()  # type: ignore[attr-defined]


def _write_smoke_failure_report(
    output_path: str | None,
    tracer: _SmokeTracer | None,
    phase: str,
    exc: BaseException,
    tb_text: str,
    app_version: str,
    win_error_mode: dict[str, object] | None = None,
) -> None:
    import json

    report = {
        "status": "failed",
        "failure_kind": "unhandled_exception",
        "failed_phase": phase,
        "app": "Parto",
        "display_name": "Parto — پرتو",
        "version": app_version,
        "frozen": bool(getattr(sys, "frozen", False)),
        "meipass": getattr(sys, "_MEIPASS", None),
        "executable": os.path.abspath(sys.executable),
        "platform": sys.platform,
        "python_version": sys.version.split()[0],
        "qt_env": {
            "QT_QPA_PLATFORM": os.environ.get("QT_QPA_PLATFORM"),
            "QT_PLUGIN_PATH": os.environ.get("QT_PLUGIN_PATH"),
            "QT_QPA_PLATFORM_PLUGIN_PATH": os.environ.get("QT_QPA_PLATFORM_PLUGIN_PATH"),
        },
        "windows_error_mode": win_error_mode or {},
        "last_phase": tracer.last_phase if tracer else phase,
        "completed_phases": list(tracer.completed_phases) if tracer else [],
        "phases": list(tracer.events) if tracer else [],
        "qt_messages": list(tracer.qt_messages) if tracer else [],
        "threads": _active_thread_snapshot(),
        "main_window_initialized": False,
        "svg_image_format": False,
        "errors": [f"Unhandled {type(exc).__name__} during phase '{phase}': {exc}"],
        "traceback": tb_text,
    }
    _write_text_safe(json.dumps(report, indent=2, ensure_ascii=False, default=str), output_path)
    _write_stderr_safe(f"ERROR: Parto smoke test failed in phase '{phase}': {type(exc).__name__}: {exc}")


# Guard early startup imports when running --smoke-test so a Windows console=False
# PyInstaller executable never blocks on a modal Win32 MessageBoxW traceback dialog.
_EARLY_FLAGS, _ = _parse_cli_flags(sys.argv)
_EARLY_SMOKE = bool(_EARLY_FLAGS["smoke_test"]) and not bool(_EARLY_FLAGS["version"])
_EARLY_IMPORT_ERROR: tuple[BaseException, str] | None = None

if _EARLY_SMOKE:
    _EARLY_WIN_MODE = _enable_windows_non_interactive_mode()
    try:
        from PySide6.QtWidgets import QApplication
        from PySide6.QtGui import QIcon

        from parto import __version__
        from parto.ui.main_window import MainWindow
        from parto.resources.icons import get_parto_icon, clear_icon_cache
        from parto.themes.manager import get_theme_manager
    except BaseException as _exc:  # noqa: BLE001
        if isinstance(_exc, (SystemExit, KeyboardInterrupt)):
            raise
        import traceback as _tb

        _EARLY_IMPORT_ERROR = (_exc, _tb.format_exc())
        __version__ = "unknown"  # type: ignore[assignment]
else:
    _EARLY_WIN_MODE = {}
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QIcon

    from parto import __version__
    from parto.ui.main_window import MainWindow
    from parto.resources.icons import get_parto_icon, clear_icon_cache
    from parto.themes.manager import get_theme_manager


def _run_smoke_test(
    app: "QApplication",
    output_path: str | None,
    tracer: _SmokeTracer,
    win_error_mode: dict[str, object],
    prev_qt_handler: object = None,
) -> int:
    """
    Execute a non-interactive initialization check verifying version reporting,
    resources, SVG theme assets, localization, Qt plugins, dependencies, and
    real MainWindow construction. Writes the JSON report safely before closing
    the window and tearing down Qt resources.
    """
    import json
    from PySide6.QtCore import QCoreApplication, QEvent, QThreadPool, qInstallMessageHandler, qVersion
    from PySide6.QtGui import QImageReader
    from parto.localization import get_localization_manager
    from parto.themes.palettes import THEME_PALETTES, get_dock_chrome_icons, get_spinbox_arrow_icons

    errors: list[str] = []

    tracer.start("resources_check")
    logo_file = resource_path("logo.png")
    logo_exists = os.path.isfile(logo_file)
    if not logo_exists:
        errors.append(f"Missing logo.png at {logo_file}")

    svg_paths: list[str] = []
    missing_svgs: list[str] = []
    for theme_key, palette in THEME_PALETTES.items():
        for icon_path in list(get_spinbox_arrow_icons(theme_key, palette).values()) + list(
            get_dock_chrome_icons(theme_key, palette).values()
        ):
            svg_paths.append(icon_path)
            if not os.path.isfile(icon_path):
                missing_svgs.append(icon_path)
    if missing_svgs:
        errors.append(f"Missing theme SVG assets: {missing_svgs[:5]}")
    tracer.done("resources_check", logo_exists=logo_exists, svg_count=len(svg_paths), missing_svg_count=len(missing_svgs))

    tracer.start("locales_check")
    lm = get_localization_manager()
    locales = sorted(lm.get_available_locales())
    for required_locale in ("en", "fa"):
        if required_locale not in locales:
            errors.append(f"Missing required localization catalog: {required_locale}")
    tracer.done("locales_check", locales=locales)

    tracer.start("qt_plugins_check")
    qt_formats = sorted({bytes(fmt).decode("ascii", errors="ignore").lower() for fmt in QImageReader.supportedImageFormats()})
    svg_supported = "svg" in qt_formats
    if not svg_supported:
        errors.append("Qt imageformats SVG plugin (qsvg) is not loaded")

    qt_lib_paths = list(QCoreApplication.libraryPaths())
    if not qt_lib_paths:
        errors.append("Qt QCoreApplication.libraryPaths() is empty")

    qt_platform = app.platformName()
    if not qt_platform:
        errors.append("Qt platform plugin name (QApplication.platformName()) is empty")

    plugins_on_disk = _check_qt_plugins_on_disk(qt_lib_paths)
    tracer.done(
        "qt_plugins_check",
        qt_platform=qt_platform,
        svg_supported=svg_supported,
        library_path_count=len(qt_lib_paths),
        missing_on_disk=plugins_on_disk["missing"],
    )

    tracer.start("dependencies_check")
    deps: dict[str, bool] = {}
    pil_formats: dict[str, bool] = {}
    babel_check: dict[str, str] = {}

    for mod_name in ("PySide6", "PIL", "numpy", "pillow_heif", "babel"):
        try:
            __import__(mod_name)
            deps[mod_name] = True
        except Exception as exc:
            deps[mod_name] = False
            errors.append(f"Failed to import {mod_name}: {exc}")

    if deps.get("PIL"):
        try:
            from PIL import Image

            if deps.get("pillow_heif"):
                import pillow_heif

                pillow_heif.register_heif_opener()
            Image.init()
            for fmt in ("PNG", "JPEG", "WEBP", "BMP", "TIFF", "HEIF"):
                supported = fmt in Image.OPEN or fmt in Image.ID
                pil_formats[fmt] = supported
                if fmt in ("PNG", "JPEG", "WEBP") and not supported:
                    errors.append(f"Pillow format plugin missing: {fmt}")
            if deps.get("pillow_heif") and not pil_formats.get("HEIF"):
                errors.append("pillow_heif failed to register HEIF opener with Pillow")
        except Exception as exc:
            errors.append(f"Pillow/HEIF check failed: {exc}")

    if deps.get("babel"):
        try:
            from babel import Locale as BabelLocale

            babel_check["en_1"] = BabelLocale.parse("en").plural_form(1)
            babel_check["en_2"] = BabelLocale.parse("en").plural_form(2)
            babel_check["fa_1"] = BabelLocale.parse("fa").plural_form(1)
            babel_check["fa_2"] = BabelLocale.parse("fa").plural_form(2)
        except Exception as exc:
            errors.append(f"Babel CLDR locale-data check failed: {exc}")
    tracer.done("dependencies_check", deps=deps, pil_formats=pil_formats)

    # Verify MainWindow initializes cleanly without entering the interactive event loop
    tracer.start("main_window_init")
    window = None
    main_window_ok = False
    try:
        window = MainWindow()
        _pump_events_bounded(app, 200)
        main_window_ok = window is not None and bool(window.windowTitle())
        tracer.done("main_window_init", initialized=main_window_ok)
    except Exception as exc:
        import traceback

        tb_text = traceback.format_exc()
        errors.append(f"MainWindow initialization failed: {exc}")
        tracer.error("main_window_init", str(exc), tb_text)

    # Write the JSON report safely BEFORE closing the window and releasing Qt resources
    tracer.start("report_write")
    report = {
        "status": "ok" if not errors else "failed",
        "app": app.applicationName(),
        "display_name": app.applicationDisplayName(),
        "version": app.applicationVersion(),
        "frozen": bool(getattr(sys, "frozen", False)),
        "meipass": getattr(sys, "_MEIPASS", None),
        "executable": os.path.abspath(sys.executable),
        "platform": sys.platform,
        "python_version": sys.version.split()[0],
        "qt_version": qVersion(),
        "qt_platform": qt_platform,
        "qt_library_paths": qt_lib_paths,
        "qt_image_formats": qt_formats,
        "svg_image_format": svg_supported,
        "qt_env": {
            "QT_QPA_PLATFORM": os.environ.get("QT_QPA_PLATFORM"),
            "QT_PLUGIN_PATH": os.environ.get("QT_PLUGIN_PATH"),
            "QT_QPA_PLATFORM_PLUGIN_PATH": os.environ.get("QT_QPA_PLATFORM_PLUGIN_PATH"),
        },
        "qt_plugins_on_disk": plugins_on_disk,
        "windows_error_mode": win_error_mode,
        "resources": {
            "logo_png": {"path": logo_file, "exists": logo_exists},
            "svg_count": len(svg_paths),
            "missing_svg_count": len(missing_svgs),
            "locales": locales,
        },
        "dependencies": deps,
        "pil_formats": pil_formats,
        "babel_plural_check": babel_check,
        "themes": sorted(THEME_PALETTES.keys()),
        "main_window_initialized": main_window_ok,
        "threads": _active_thread_snapshot(),
        "qt_messages": list(tracer.qt_messages),
        "completed_phases": list(tracer.completed_phases),
        "phases": list(tracer.events),
        "errors": errors,
    }
    _write_text_safe(json.dumps(report, indent=2, ensure_ascii=False), output_path)
    tracer.done("report_write", status=report["status"], error_count=len(errors))

    # Close MainWindow and flush deferred deletes cleanly
    tracer.start("window_close")
    try:
        if window is not None:
            if hasattr(window, "document") and hasattr(window.document, "set_modified"):
                window.document.set_modified(False)
            window.close()
            _pump_events_bounded(app, 200)
            window.deleteLater()
            window = None
        try:
            from parto.actions.context import get_context_manager

            get_context_manager().set_environment(None, None)
        except Exception:
            pass
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        _pump_events_bounded(app, 200)
        tracer.done("window_close")
    except Exception as exc:
        tracer.error("window_close", str(exc))

    # Release cached Qt resources and ensure clean exit
    tracer.start("qt_teardown")
    try:
        clear_icon_cache()
        app.closeAllWindows()
        app.setStyleSheet("")
        QThreadPool.globalInstance().waitForDone(2000)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        _pump_events_bounded(app, 200)
        if prev_qt_handler is not None:
            qInstallMessageHandler(prev_qt_handler)  # type: ignore[arg-type]
        else:
            qInstallMessageHandler(None)
        app.quit()
        _pump_events_bounded(app, 100)
        lingering = [th["name"] for th in _active_thread_snapshot() if th["alive"] and not th["is_main"] and not th["daemon"]]
        tracer.done("qt_teardown", lingering_non_daemon_threads=lingering)
    except Exception as exc:
        tracer.error("qt_teardown", str(exc))

    return 0 if not errors else 1


def _install_smoke_qt_message_handler(tracer: _SmokeTracer) -> object:
    from PySide6.QtCore import QtMsgType, qInstallMessageHandler

    include_debug = (
        os.environ.get("QT_DEBUG_PLUGINS", "").strip() == "1"
        or os.environ.get("PARTO_SMOKE_DEBUG", "").strip() == "1"
    )
    level_names = {
        QtMsgType.QtDebugMsg: "debug",
        QtMsgType.QtInfoMsg: "info",
        QtMsgType.QtWarningMsg: "warning",
        QtMsgType.QtCriticalMsg: "critical",
        QtMsgType.QtFatalMsg: "fatal",
    }

    def _handler(msg_type: object, context: object, message: str) -> None:
        level = level_names.get(msg_type, "unknown")  # type: ignore[arg-type]
        if level in ("debug", "info") and not include_debug:
            return
        tracer.qt_message(level, str(message))
        if level in ("critical", "fatal"):
            _write_stderr_safe(f"[Qt {level}] {message}")

    return qInstallMessageHandler(_handler)


def main():
    flags, qt_argv = _parse_cli_flags(sys.argv)

    if flags["version"]:
        _write_text_safe(f"Parto {__version__}", flags["version_output"])  # type: ignore[arg-type]
        sys.exit(0)

    is_smoke = bool(flags["smoke_test"])
    smoke_output = flags["smoke_test_output"] if isinstance(flags["smoke_test_output"], str) else None
    smoke_trace = flags["smoke_test_trace"] if isinstance(flags["smoke_test_trace"], str) else None

    if is_smoke:
        win_error_mode = _EARLY_WIN_MODE or _enable_windows_non_interactive_mode()
        tracer = _SmokeTracer(smoke_trace)
        tracer.start("bootstrap", frozen=bool(getattr(sys, "frozen", False)), platform=sys.platform)

        # Enable faulthandler on a real file descriptor when available (safe for console=False)
        try:
            import faulthandler

            if tracer._fh is not None:
                faulthandler.enable(file=tracer._fh, all_threads=True)
            elif sys.stderr is not None and hasattr(sys.stderr, "fileno"):
                faulthandler.enable(file=sys.stderr, all_threads=True)
        except Exception:
            pass

        if _EARLY_IMPORT_ERROR is not None:
            exc, tb_text = _EARLY_IMPORT_ERROR
            tracer.error("imports", str(exc), tb_text)
            _write_smoke_failure_report(smoke_output, tracer, "imports", exc, tb_text, str(__version__), win_error_mode)
            tracer.close()
            sys.exit(1)

        os.environ.setdefault("PARTO_REDUCED_MOTION", "1")
        # Default to offscreen QPA on Linux only; keep native 'windows' platform plugin on Windows.
        if sys.platform.startswith("linux"):
            os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

        tracer.done(
            "bootstrap",
            qt_qpa_platform=os.environ.get("QT_QPA_PLATFORM"),
            qt_plugin_path=os.environ.get("QT_PLUGIN_PATH"),
        )

        prev_qt_handler: object = None
        exit_code = 1
        try:
            if sys.platform == "win32":
                try:
                    import ctypes

                    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MRThugh.Parto.ImageEditor")  # type: ignore[attr-defined]
                except Exception:
                    pass

            os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "1"
            os.environ["QT_USE_PHYSICAL_DPI"] = "1"

            tracer.start("qapplication_init")
            from PySide6.QtCore import QStandardPaths

            # On Windows, QStandardPaths uses SHGetKnownFolderPath and ignores APPDATA/LOCALAPPDATA env vars.
            QStandardPaths.setTestModeEnabled(True)
            prev_qt_handler = _install_smoke_qt_message_handler(tracer)

            app = QApplication(qt_argv)
            app.setApplicationName("Parto")
            app.setApplicationDisplayName("Parto — پرتو")
            app.setApplicationVersion(__version__)
            app.setOrganizationName("Parto")
            if hasattr(app, "setDesktopFileName"):
                app.setDesktopFileName("parto")

            app_font = app.font()
            if app_font.pointSize() <= 0:
                app_font.setPointSize(10)
                app.setFont(app_font)
            tracer.done("qapplication_init", qt_platform=app.platformName())

            tracer.start("theme_init")
            get_theme_manager().apply_to_application()
            tracer.done("theme_init")

            tracer.start("localization_init")
            from parto.localization import get_localization_manager

            lm = get_localization_manager()
            if lm.is_rtl:
                from PySide6.QtCore import Qt

                app.setLayoutDirection(Qt.RightToLeft)
            tracer.done("localization_init", locale=lm.current_locale, is_rtl=bool(lm.is_rtl))

            tracer.start("window_icon_init")
            logo_path = resource_path("logo.png")
            if os.path.exists(logo_path):
                app.setWindowIcon(QIcon(logo_path))
            else:
                app.setWindowIcon(get_parto_icon("logo", "#0284c7", 64))
            tracer.done("window_icon_init")

            exit_code = _run_smoke_test(app, smoke_output, tracer, win_error_mode, prev_qt_handler)
            tracer.start("exit", returncode=exit_code)
            tracer.done("exit", returncode=exit_code)
        except BaseException as exc:  # noqa: BLE001
            if isinstance(exc, SystemExit):
                code = exc.code
                exit_code = code if isinstance(code, int) else (0 if code is None else 1)
            else:
                import traceback

                phase = tracer.current_phase or tracer.last_phase or "smoke_test"
                tb_text = traceback.format_exc()
                tracer.error(phase, str(exc), tb_text)
                _write_smoke_failure_report(smoke_output, tracer, phase, exc, tb_text, str(__version__), win_error_mode)
                exit_code = 1
        finally:
            try:
                import faulthandler

                faulthandler.disable()
            except Exception:
                pass
            tracer.close()
            for stream in (sys.stdout, sys.stderr):
                if stream is not None:
                    try:
                        stream.flush()
                    except (OSError, ValueError, AttributeError):
                        pass

        sys.exit(exit_code)

    # Normal interactive desktop startup
    # Ensure Windows 10/11 taskbar uses Parto's application icon and grouping
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MRThugh.Parto.ImageEditor")  # type: ignore[attr-defined]
        except Exception:
            pass

    # High-DPI support and modern scaling
    os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "1"
    os.environ["QT_USE_PHYSICAL_DPI"] = "1"

    app = QApplication(qt_argv)
    app.setApplicationName("Parto")
    app.setApplicationDisplayName("Parto — پرتو")
    app.setApplicationVersion(__version__)
    app.setOrganizationName("Parto")
    if hasattr(app, "setDesktopFileName"):
        app.setDesktopFileName("parto")

    # Ensure application font has a valid point size
    app_font = app.font()
    if app_font.pointSize() <= 0:
        app_font.setPointSize(10)
        app.setFont(app_font)

    # Initialize theme subsystem
    get_theme_manager().apply_to_application()

    # Initialize localization subsystem
    from parto.localization import get_localization_manager

    lm = get_localization_manager()
    if lm.is_rtl:
        from PySide6.QtCore import Qt

        app.setLayoutDirection(Qt.RightToLeft)

    # Set crisp application vector icon
    logo_path = resource_path("logo.png")
    if os.path.exists(logo_path):
        app.setWindowIcon(QIcon(logo_path))
    else:
        app.setWindowIcon(get_parto_icon("logo", "#0284c7", 64))

    window = MainWindow()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
