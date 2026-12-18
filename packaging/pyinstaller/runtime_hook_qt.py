"""
PyInstaller runtime hook for Parto.

Ensures Qt loads bundled PySide6 plugins (including SVG imageformats and
platform plugins) on both Windows and Linux even if the host session exports a
conflicting ``QT_PLUGIN_PATH`` or ``QT_QPA_PLATFORM_PLUGIN_PATH``. Set
``PARTO_KEEP_QT_PLUGIN_PATH=1`` to opt out for debugging.
"""

import os
import sys

os.environ.setdefault("QT_API", "pyside6")

# Suppress blocking Win32 missing-DLL / WER modal dialogs during non-interactive smoke tests.
if sys.platform == "win32" and os.environ.get("PARTO_SMOKE_TEST", "").strip() == "1":
    try:
        import ctypes as _ctypes

        _ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002 | 0x8000)
    except Exception:
        pass


def _is_within(path_value: str, root: str) -> bool:
    norm_path = os.path.normcase(os.path.abspath(path_value))
    norm_root = os.path.normcase(os.path.abspath(root))
    return norm_path == norm_root or norm_path.startswith(norm_root + os.sep)


meipass = getattr(sys, "_MEIPASS", None)
if meipass:
    if os.environ.get("PARTO_KEEP_QT_PLUGIN_PATH") != "1":
        bundled_plugins = None
        for rel_parts in (
            ("PySide6", "Qt", "plugins"),
            ("PySide6", "plugins"),
            ("PySide6", "Qt6", "plugins"),
        ):
            candidate = os.path.join(meipass, *rel_parts)
            if os.path.isdir(candidate):
                bundled_plugins = os.path.abspath(candidate)
                break

        if bundled_plugins:
            existing_plugin_path = os.environ.get("QT_PLUGIN_PATH", "").strip()
            existing_entries = [p for p in existing_plugin_path.split(os.pathsep) if p.strip()]
            all_in_bundle = bool(existing_entries) and all(
                _is_within(entry, meipass) for entry in existing_entries
            )
            if not all_in_bundle:
                os.environ["QT_PLUGIN_PATH"] = bundled_plugins

            existing_qpa = os.environ.get("QT_QPA_PLATFORM_PLUGIN_PATH", "").strip()
            if existing_qpa and not _is_within(existing_qpa, meipass):
                bundled_platforms = os.path.join(bundled_plugins, "platforms")
                if os.path.isdir(bundled_platforms):
                    os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = bundled_platforms
                else:
                    os.environ.pop("QT_QPA_PLATFORM_PLUGIN_PATH", None)

    if sys.platform == "win32" and hasattr(os, "add_dll_directory"):
        dll_dirs = [
            os.path.join(meipass, *rel_parts)
            for rel_parts in (("PySide6",), ("shiboken6",), ("pillow_heif",))
        ]
        try:
            for entry in sorted(os.listdir(meipass)):
                if entry.endswith(".libs"):
                    dll_dirs.append(os.path.join(meipass, entry))
        except OSError:
            pass
        for dll_dir in dll_dirs:
            if os.path.isdir(dll_dir):
                try:
                    os.add_dll_directory(dll_dir)
                except OSError:
                    pass
