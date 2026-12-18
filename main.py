# main.py
"""
Parto - A fast, modern, and lightweight desktop image editor.
Author & Maintainer: Ali Kamrani (علی کامرانی)
"""

import sys
import os
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QIcon

from parto import __version__
from parto.ui.main_window import MainWindow
from parto.resources.icons import get_parto_icon
from parto.themes.manager import get_theme_manager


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


def _write_text_safe(message: str, output_path: str | None = None) -> None:
    """Write output to a file (if given) and stdout when attached (safe for windowed Windows builds)."""
    if output_path:
        parent = os.path.dirname(os.path.abspath(output_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as fh:
            fh.write(message)
            if not message.endswith("\n"):
                fh.write("\n")
    if sys.stdout is not None:
        try:
            sys.stdout.write(message)
            if not message.endswith("\n"):
                sys.stdout.write("\n")
            sys.stdout.flush()
        except OSError:
            pass


def _parse_cli_flags(argv: list[str]) -> tuple[dict[str, object], list[str]]:
    """Extract Parto-specific CLI flags while leaving Qt flags untouched for QApplication."""
    flags: dict[str, object] = {
        "version": False,
        "version_output": None,
        "smoke_test": os.environ.get("PARTO_SMOKE_TEST", "").strip() == "1",
        "smoke_test_output": os.environ.get("PARTO_SMOKE_TEST_OUTPUT") or None,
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
        else:
            remaining.append(arg)
        idx += 1
    return flags, remaining


def _run_smoke_test(app: QApplication, output_path: str | None) -> int:
    """
    Execute a non-interactive initialization check verifying version reporting,
    resources, SVG theme assets, localization, Qt plugins, and runtime codecs.
    """
    import json
    from PySide6.QtCore import QCoreApplication, qVersion
    from PySide6.QtGui import QImageReader
    from parto.localization import get_localization_manager
    from parto.themes.palettes import THEME_PALETTES, get_dock_chrome_icons, get_spinbox_arrow_icons

    errors: list[str] = []

    logo_file = resource_path("logo.png")
    logo_exists = os.path.isfile(logo_file)
    if not logo_exists:
        errors.append(f"Missing logo.png at {logo_file}")

    # Verify SVG theme assets across all 5 palettes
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

    # Verify localization catalog discovery (EN + FA)
    lm = get_localization_manager()
    locales = sorted(lm.get_available_locales())
    for required_locale in ("en", "fa"):
        if required_locale not in locales:
            errors.append(f"Missing required localization catalog: {required_locale}")

    # Verify Qt image formats and plugin discovery
    qt_formats = sorted({bytes(fmt).decode("ascii", errors="ignore").lower() for fmt in QImageReader.supportedImageFormats()})
    svg_supported = "svg" in qt_formats
    if not svg_supported:
        errors.append("Qt imageformats SVG plugin (qsvg) is not loaded")

    qt_lib_paths = list(QCoreApplication.libraryPaths())
    if not qt_lib_paths:
        errors.append("Qt QCoreApplication.libraryPaths() is empty")

    # Verify core runtime dependencies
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

    # Verify MainWindow initializes cleanly without entering the GUI event loop
    main_window_ok = False
    try:
        window = MainWindow()
        app.processEvents()
        main_window_ok = window is not None and bool(window.windowTitle())
        window.close()
        app.processEvents()
    except Exception as exc:
        errors.append(f"MainWindow initialization failed: {exc}")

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
        "qt_platform": app.platformName(),
        "qt_library_paths": qt_lib_paths,
        "qt_image_formats": qt_formats,
        "svg_image_format": svg_supported,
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
        "errors": errors,
    }
    _write_text_safe(json.dumps(report, indent=2, ensure_ascii=False), output_path)
    return 0 if not errors else 1


def main():
    flags, qt_argv = _parse_cli_flags(sys.argv)

    if flags["version"]:
        _write_text_safe(f"Parto {__version__}", flags["version_output"])  # type: ignore[arg-type]
        sys.exit(0)

    if flags["smoke_test"] and sys.platform.startswith("linux"):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    # Ensure Windows 10/11 taskbar uses Parto's application icon and grouping
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MRThugh.Parto.ImageEditor")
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

    if flags["smoke_test"]:
        sys.exit(_run_smoke_test(app, flags["smoke_test_output"]))  # type: ignore[arg-type]

    window = MainWindow()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
