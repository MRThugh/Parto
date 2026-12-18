# -*- mode: python ; coding: utf-8 -*-
"""
Universal PyInstaller 6+ one-folder specification for Parto (Windows x64 & Linux x64).

Reads application metadata dynamically from ``parto/__init__.py`` (never hardcode
a release version here) and discovers all ``parto.*`` submodules and non-Python
files under ``parto/resources/`` automatically so future releases require no manual
spec edits unless new top-level resource trees or native libraries are added.

Usage:
    pyinstaller --noconfirm --clean --distpath dist --workpath build/pyinstaller \
        packaging/pyinstaller/parto.spec
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import List, Tuple

from PyInstaller.utils.hooks import (
    collect_all,
    collect_data_files,
    collect_submodules,
)

REPO_ROOT = Path(SPECPATH).resolve().parents[1]  # noqa: F821 (provided by PyInstaller)
IS_WINDOWS = sys.platform == "win32"
IS_LINUX = sys.platform.startswith("linux")

ENTRY_SCRIPT = REPO_ROOT / "main.py"
if not ENTRY_SCRIPT.is_file():
    raise FileNotFoundError(f"Parto entry point not found: {ENTRY_SCRIPT}")

# Allow importing shared validation helpers without importing GUI code
SCRIPTS_DIR = REPO_ROOT / "packaging" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from validate_version import validate_repository_version  # noqa: E402

version_report = validate_repository_version(REPO_ROOT, skip_changelog=True)
if not version_report["valid"]:
    raise RuntimeError(
        "Refusing to build with inconsistent repository version:\n"
        + "\n".join(version_report["errors"])
    )
APP_VERSION = version_report["version"]


def _collect_parto_resources(repo_root: Path) -> List[Tuple[str, str]]:
    """
    Collect logo.png, LICENSE, and all non-Python runtime assets under
    ``parto/resources/`` (localization catalogs, theme SVG assets, and any
    future subdirectories such as fonts or presets).
    """
    collected: List[Tuple[str, str]] = []

    logo_png = repo_root / "logo.png"
    license_file = repo_root / "LICENSE"
    if not logo_png.is_file():
        raise FileNotFoundError(f"Required asset missing: {logo_png}")
    if not license_file.is_file():
        raise FileNotFoundError(f"Required license file missing: {license_file}")

    collected.append((str(logo_png), "."))
    collected.append((str(license_file), "."))

    resources_root = repo_root / "parto" / "resources"
    if not resources_root.is_dir():
        raise FileNotFoundError(f"Required resources directory missing: {resources_root}")

    for required_locale in ("en", "fa"):
        catalog = resources_root / "locales" / required_locale / "locale.json"
        if not catalog.is_file():
            raise FileNotFoundError(f"Required localization catalog missing: {catalog}")

    assets_dir = resources_root / "assets"
    if not assets_dir.is_dir() or not any(assets_dir.glob("*.svg")):
        raise FileNotFoundError(f"Required SVG theme assets missing in: {assets_dir}")

    skip_suffixes = {".py", ".pyc", ".pyo", ".md"}
    skip_dirs = {"__pycache__", ".git"}

    for current_root, dirs, files in os.walk(resources_root):
        dirs[:] = sorted(d for d in dirs if d not in skip_dirs and not d.startswith("."))
        current_path = Path(current_root)
        rel_dir = current_path.relative_to(repo_root)
        for fname in sorted(files):
            if fname.startswith("."):
                continue
            file_path = current_path / fname
            if file_path.suffix.lower() in skip_suffixes:
                continue
            collected.append((str(file_path), rel_dir.as_posix()))

    return collected


datas: List[Tuple[str, str]] = _collect_parto_resources(REPO_ROOT)
binaries: List[Tuple[str, str]] = []
hiddenimports: List[str] = [
    # Core Qt modules (QtSvg is required for QSS url("...svg") rendering in palettes.py)
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtWidgets",
    "PySide6.QtSvg",
    "shiboken6",
    # Pillow image format plugins & core helpers
    "PIL.Image",
    "PIL.ImageEnhance",
    "PIL.ImageFilter",
    "PIL.ImageOps",
    "PIL.ImageFile",
    "PIL.ExifTags",
    "PIL.TiffTags",
    "PIL.PngImagePlugin",
    "PIL.JpegImagePlugin",
    "PIL.WebPImagePlugin",
    "PIL.BmpImagePlugin",
    "PIL.TiffImagePlugin",
    "PIL.GifImagePlugin",
    "PIL.IcoImagePlugin",
    # Localization & stdlib networking (optional external AI providers)
    "babel.numbers",
    "babel.dates",
    "babel.plural",
    "babel.localedata",
    "urllib.request",
    "urllib.parse",
    "urllib.error",
    "ssl",
    "mimetypes",
]

# Automatically bundle all current and future parto.* submodules (including lazy imports)
hiddenimports += collect_submodules("parto")

# Bundle Babel CLDR locale-data/*.dat and global.dat for offline EN/FA plural rules
datas += collect_data_files("babel")

# Bundle pillow_heif Python package, native extension, and libheif shared libraries/DLLs
try:
    heif_datas, heif_bins, heif_hidden = collect_all("pillow_heif")
    datas += heif_datas
    binaries += heif_bins
    hiddenimports += heif_hidden
except Exception as exc:
    raise RuntimeError(f"Failed to collect required pillow_heif dependency: {exc}") from exc

# Exclude development-only modules, dev status server, alternative Qt bindings,
# and heavy unused Qt modules to keep installers compact and clean.
excludes: List[str] = [
    "pytest",
    "_pytest",
    "pluggy",
    "tests",
    "conftest",
    "server",
    "tkinter",
    "_tkinter",
    "PyQt5",
    "PyQt6",
    "IPython",
    "jupyter",
    "PySide6.Qt3DAnimation",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DExtras",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DRender",
    "PySide6.QtBluetooth",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtDesigner",
    "PySide6.QtGraphs",
    "PySide6.QtHelp",
    "PySide6.QtHttpServer",
    "PySide6.QtLocation",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtNfc",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtPositioning",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuick3D",
    "PySide6.QtQuickWidgets",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtSpatialAudio",
    "PySide6.QtSql",
    "PySide6.QtStateMachine",
    "PySide6.QtTest",
    "PySide6.QtTextToSpeech",
    "PySide6.QtWebChannel",
    "PySide6.QtWebEngine",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebSockets",
    "PySide6.QtWebView",
    "PySide6.QtXml",
]

# Deduplicate while preserving order
hiddenimports = list(dict.fromkeys(hiddenimports))

runtime_hook = Path(SPECPATH).resolve() / "runtime_hook_qt.py"  # noqa: F821

a = Analysis(  # noqa: F821
    [str(ENTRY_SCRIPT)],
    pathex=[str(REPO_ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[str(runtime_hook)],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)  # noqa: F821

app_name = "Parto" if IS_WINDOWS else "parto"

icon_arg = None
version_arg = None
if IS_WINDOWS:
    env_icon = os.environ.get("PARTO_WINDOWS_ICON", "").strip()
    if env_icon:
        chosen_icon = Path(env_icon)
        if not chosen_icon.is_file():
            raise FileNotFoundError(f"PARTO_WINDOWS_ICON does not exist: {chosen_icon}")
        icon_arg = str(chosen_icon)
    else:
        default_icon = REPO_ROOT / "packaging" / "windows" / "parto.ico"
        if default_icon.is_file():
            icon_arg = str(default_icon)

    env_version_file = os.environ.get("PARTO_WINDOWS_VERSION_FILE", "").strip()
    if env_version_file:
        chosen_version = Path(env_version_file)
        if not chosen_version.is_file():
            raise FileNotFoundError(
                f"PARTO_WINDOWS_VERSION_FILE does not exist: {chosen_version}"
            )
        version_arg = str(chosen_version)

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=app_name,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,  # Preserve Qt plugin .qtmetadata sections
    upx=False,    # Avoid AV false positives on Windows and Qt library corruption
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=icon_arg,
    version=version_arg,
)

coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name=app_name,
    contents_directory="_internal",
)
