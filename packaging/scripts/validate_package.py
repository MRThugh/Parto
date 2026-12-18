#!/usr/bin/env python3
"""
Validate Parto build outputs and installable distribution packages.

Modes:
- ``dist``: Inspect a PyInstaller one-folder bundle directory (Windows or Linux).
- ``windows-installer``: Inspect ``Parto-Setup-{VERSION}-Windows-x64.exe``.
- ``deb``: Inspect ``parto_{VERSION}_amd64.deb`` using ``dpkg-deb``, Freedesktop
  desktop-entry checks, launcher syntax checks, and extracted ELF/ldd checks.

Uses Python 3.10+ standard library plus standard host inspection tools when available.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from generate_icons import ICON_SIZES, inspect_png_size
from validate_version import artifact_names, default_repo_root, read_init_version

EXPECTED_THEMES: Tuple[str, ...] = ("dark", "light", "graphite", "midnight", "nord")
EXPECTED_SVG_TEMPLATES: Tuple[str, ...] = (
    "spin_up_{theme}.svg",
    "spin_down_{theme}.svg",
    "spin_up_disabled_{theme}.svg",
    "spin_down_disabled_{theme}.svg",
    "dock_close_{theme}.svg",
    "dock_float_{theme}.svg",
)
EXPECTED_LOCALES: Tuple[str, ...] = ("en", "fa")
FORBIDDEN_BASENAMES = {".env", ".env.local", "test_report.xml", "pytest.ini", "server.py"}
FORBIDDEN_PATH_SEGMENTS = {".git", ".pytest_cache", "__pycache__", "venv", ".venv"}
FORBIDDEN_EXTENSIONS = (".log", ".pyc", ".pyo")

REQUIRED_DEB_DEPENDS = (
    "libc6",
    "libgl1",
    "libegl1",
    "libopengl0",
    "libxkbcommon-x11-0",
    "libxcb-cursor0",
    "libfontconfig1",
    "libdbus-1-3",
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inspect_binary_arch(path: Path) -> str:
    """Inspect ELF or PE binary headers directly to determine executable architecture."""
    data = path.read_bytes()[:4096]
    if data.startswith(b"\x7fELF") and len(data) >= 20:
        ei_class = data[4]
        ei_data = data[5]
        endian = "<" if ei_data == 1 else ">"
        e_machine = struct.unpack_from(f"{endian}H", data, 18)[0]
        if ei_class == 2 and e_machine == 0x3E:
            return "elf-x86_64"
        if ei_class == 2 and e_machine == 0xB7:
            return "elf-aarch64"
        return f"elf-class{ei_class}-machine0x{e_machine:x}"

    if data.startswith(b"MZ") and len(data) >= 0x40:
        pe_offset = struct.unpack_from("<I", data, 0x3C)[0]
        if pe_offset + 6 <= len(data) and data[pe_offset:pe_offset + 4] == b"PE\x00\x00":
            machine = struct.unpack_from("<H", data, pe_offset + 4)[0]
            if machine == 0x8664:
                return "pe-x86_64"
            if machine == 0x014C:
                return "pe-x86"
            if machine == 0xAA64:
                return "pe-arm64"
            return f"pe-machine0x{machine:x}"
        return "mz-non-pe"

    return "unknown"


def _expected_svg_names() -> List[str]:
    names: List[str] = []
    for theme in EXPECTED_THEMES:
        for tpl in EXPECTED_SVG_TEMPLATES:
            names.append(tpl.format(theme=theme))
    return names


def _find_qt_plugins_dir(contents_dir: Path) -> Optional[Path]:
    for rel in (
        Path("PySide6") / "Qt" / "plugins",
        Path("PySide6") / "plugins",
        Path("PySide6") / "Qt6" / "plugins",
    ):
        candidate = contents_dir / rel
        if candidate.is_dir():
            return candidate
    return None


def _run_ldd_check(binary: Path, library_dirs: Sequence[Path]) -> Tuple[List[str], Optional[str]]:
    """Run ``ldd`` on an ELF binary with bundle library dirs on ``LD_LIBRARY_PATH``."""
    ldd_bin = shutil.which("ldd")
    if not ldd_bin:
        return [], "ldd not installed on host; shared-library resolution skipped"

    env = os.environ.copy()
    existing = env.get("LD_LIBRARY_PATH", "")
    search_parts = [str(d) for d in library_dirs if d.is_dir()]
    if existing:
        search_parts.append(existing)
    env["LD_LIBRARY_PATH"] = os.pathsep.join(search_parts)

    proc = subprocess.run(
        [ldd_bin, str(binary)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
    missing: List[str] = []
    for line in combined.splitlines():
        if "=> not found" in line:
            missing.append(line.strip())
    if proc.returncode != 0 and not missing:
        return [], f"ldd exited {proc.returncode} on {binary.name}: {combined.strip()}"
    return missing, None


def _check_windows_pe_version_info(
    exe_path: Path,
    expected_version: str,
    label: str = "Executable",
) -> Tuple[List[str], List[str], Optional[Dict[str, Any]]]:
    """Inspect Windows PE VersionInfo via PowerShell when running on Windows."""
    errors: List[str] = []
    warnings: List[str] = []
    if sys.platform != "win32":
        warnings.append(
            f"Running on non-Windows host; skipped Windows PE VersionInfo inspection for {exe_path.name}."
        )
        return errors, warnings, None

    ps = shutil.which("pwsh") or shutil.which("powershell")
    if not ps:
        warnings.append(
            f"PowerShell not found; skipped Windows PE VersionInfo inspection for {exe_path.name}."
        )
        return errors, warnings, None

    escaped = str(exe_path).replace("'", "''")
    script = (
        f"$v = (Get-Item -LiteralPath '{escaped}').VersionInfo; "
        "@{CompanyName=$v.CompanyName;ProductName=$v.ProductName;"
        "ProductVersion=$v.ProductVersion;FileVersion=$v.FileVersion;"
        "FileDescription=$v.FileDescription} | ConvertTo-Json -Compress"
    )
    proc = subprocess.run([ps, "-NoProfile", "-Command", script], capture_output=True, text=True, check=False)
    if proc.returncode != 0 or not proc.stdout.strip():
        warnings.append(
            f"Could not read Windows VersionInfo via PowerShell for {exe_path.name}: {proc.stderr.strip()}"
        )
        return errors, warnings, None

    meta = json.loads(proc.stdout.strip())
    if "Ali Kamrani" not in str(meta.get("CompanyName", "")):
        errors.append(f"{label} CompanyName invalid: {meta.get('CompanyName')!r}")
    if "Parto" not in str(meta.get("ProductName", "")):
        errors.append(f"{label} ProductName invalid: {meta.get('ProductName')!r}")
    expected_four = f"{expected_version}.0"
    if str(meta.get("ProductVersion", "")).strip() not in (expected_version, expected_four):
        errors.append(
            f"{label} ProductVersion {meta.get('ProductVersion')!r} != {expected_version!r}"
        )
    if str(meta.get("FileVersion", "")).strip() not in (expected_version, expected_four):
        errors.append(
            f"{label} FileVersion {meta.get('FileVersion')!r} != {expected_four!r}"
        )
    return errors, warnings, meta


def validate_dist(
    dist_dir: Path,
    platform_name: str,
    skip_ldd: bool = False,
    expected_version: Optional[str] = None,
) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []
    checks: Dict[str, Any] = {"mode": "dist", "platform": platform_name, "path": str(dist_dir)}

    if not dist_dir.is_dir():
        return {"valid": False, "errors": [f"Distribution directory does not exist: {dist_dir}"], "warnings": [], "checks": checks}

    exe_name = "Parto.exe" if platform_name == "windows" else "parto"
    exe_path = dist_dir / exe_name
    checks["executable"] = str(exe_path)
    if not exe_path.is_file():
        errors.append(f"Missing main executable: {exe_path}")
    else:
        if platform_name == "linux":
            mode = exe_path.stat().st_mode
            if not (mode & stat.S_IXUSR):
                errors.append(f"Linux executable lacks owner execute permission: {exe_path}")
        arch = inspect_binary_arch(exe_path)
        checks["architecture"] = arch
        expected_arch = "pe-x86_64" if platform_name == "windows" else "elf-x86_64"
        if arch != expected_arch:
            errors.append(f"Executable architecture mismatch: expected {expected_arch}, got {arch}")
        if platform_name == "windows" and expected_version:
            vi_errs, vi_warns, vi_meta = _check_windows_pe_version_info(
                exe_path, expected_version, label="Executable"
            )
            errors.extend(vi_errs)
            warnings.extend(vi_warns)
            if vi_meta is not None:
                checks["version_info"] = vi_meta

    internal_dir = dist_dir / "_internal"
    contents_dir = internal_dir if internal_dir.is_dir() else dist_dir
    checks["contents_dir"] = str(contents_dir)

    for rel_file in ("logo.png", "LICENSE"):
        candidate = contents_dir / rel_file
        if not candidate.is_file():
            errors.append(f"Missing bundled file: {rel_file}")

    # Locales
    locales_dir = contents_dir / "parto" / "resources" / "locales"
    discovered_locales: List[str] = []
    if not locales_dir.is_dir():
        errors.append(f"Missing locales directory: {locales_dir}")
    else:
        for child in sorted(locales_dir.iterdir()):
            catalog_file = child / "locale.json"
            if child.is_dir() and catalog_file.is_file():
                try:
                    payload = json.loads(catalog_file.read_text(encoding="utf-8"))
                    meta_id = payload.get("metadata", {}).get("id")
                    if meta_id != child.name:
                        errors.append(
                            f"Locale metadata.id '{meta_id}' does not match folder '{child.name}'"
                        )
                    else:
                        discovered_locales.append(child.name)
                except Exception as exc:
                    errors.append(f"Invalid locale catalog JSON {catalog_file}: {exc}")
        for req_loc in EXPECTED_LOCALES:
            if req_loc not in discovered_locales:
                errors.append(f"Missing required localization catalog: {req_loc}")
    checks["locales"] = discovered_locales

    # SVG theme assets
    assets_dir = contents_dir / "parto" / "resources" / "assets"
    missing_svgs: List[str] = []
    if not assets_dir.is_dir():
        errors.append(f"Missing SVG assets directory: {assets_dir}")
    else:
        for svg_name in _expected_svg_names():
            svg_file = assets_dir / svg_name
            if not svg_file.is_file() or svg_file.stat().st_size == 0:
                missing_svgs.append(svg_name)
        if missing_svgs:
            errors.append(
                f"Missing {len(missing_svgs)} SVG theme asset(s): {', '.join(missing_svgs[:6])}"
            )
    checks["expected_svg_count"] = len(_expected_svg_names())
    checks["missing_svg_count"] = len(missing_svgs)

    # Qt plugins
    plugins_dir = _find_qt_plugins_dir(contents_dir)
    checks["qt_plugins_dir"] = str(plugins_dir) if plugins_dir else None
    if not plugins_dir:
        errors.append("Missing PySide6 Qt plugins directory in bundle.")
    else:
        if platform_name == "windows":
            required_plugins = [
                Path("platforms") / "qwindows.dll",
                Path("imageformats") / "qsvg.dll",
                Path("iconengines") / "qsvgicon.dll",
            ]
        else:
            required_plugins = [
                Path("platforms") / "libqxcb.so",
                Path("platforms") / "libqoffscreen.so",
                Path("imageformats") / "libqsvg.so",
                Path("iconengines") / "libqsvgicon.so",
            ]
        for rel_plugin in required_plugins:
            if not (plugins_dir / rel_plugin).is_file():
                errors.append(f"Missing required Qt plugin: {rel_plugin.as_posix()}")

    # Babel CLDR data
    babel_data = contents_dir / "babel" / "locale-data"
    babel_global = contents_dir / "babel" / "global.dat"
    if not babel_data.is_dir() or not babel_global.is_file():
        errors.append("Missing bundled Babel CLDR data (babel/locale-data or babel/global.dat).")

    # pillow_heif presence (directory or compiled extension)
    has_heif = any(contents_dir.glob("*pillow_heif*"))
    if not has_heif:
        errors.append("Missing bundled pillow_heif package or native extension.")
    checks["has_pillow_heif"] = has_heif

    # Forbidden files / leakage check
    leaked: List[str] = []
    for root, dirs, files in os.walk(dist_dir):
        rel_root_parts = set(Path(root).relative_to(dist_dir).parts)
        bad_dirs = rel_root_parts & FORBIDDEN_PATH_SEGMENTS
        if bad_dirs:
            leaked.append(str(Path(root).relative_to(dist_dir)))
            dirs[:] = []
            continue
        for fname in files:
            rel_path = (Path(root) / fname).relative_to(dist_dir)
            if fname in FORBIDDEN_BASENAMES or fname.endswith(FORBIDDEN_EXTENSIONS):
                leaked.append(rel_path.as_posix())
            elif fname == "pytest" or fname.startswith("pytest-") or fname.startswith("_pytest"):
                leaked.append(rel_path.as_posix())
    if leaked:
        errors.append(f"Forbidden/development files found in bundle: {', '.join(leaked[:10])}")

    # Optional Linux file + ldd inspection
    if platform_name == "linux" and exe_path.is_file():
        file_bin = shutil.which("file")
        if file_bin:
            proc = subprocess.run([file_bin, "-b", str(exe_path)], capture_output=True, text=True, check=False)
            checks["file_output"] = proc.stdout.strip()
        if not skip_ldd:
            lib_dirs = [
                contents_dir,
                contents_dir / "PySide6",
                contents_dir / "PySide6" / "Qt" / "lib",
                contents_dir / "shiboken6",
                contents_dir / "pillow_heif",
            ] + sorted(p for p in contents_dir.glob("*.libs") if p.is_dir())
            targets = [exe_path]
            if plugins_dir:
                for rel in (
                    Path("platforms") / "libqxcb.so",
                    Path("platforms") / "libqoffscreen.so",
                    Path("imageformats") / "libqsvg.so",
                ):
                    p = plugins_dir / rel
                    if p.is_file():
                        targets.append(p)
            heif_pkg = contents_dir / "pillow_heif"
            if heif_pkg.is_dir():
                for so_file in sorted(heif_pkg.glob("*.so*")):
                    if so_file.is_file() and not so_file.is_symlink():
                        targets.append(so_file)
            ldd_report: Dict[str, Any] = {}
            for target in targets:
                missing_libs, note = _run_ldd_check(target, lib_dirs)
                ldd_report[target.name] = {"missing": missing_libs, "note": note}
                if note:
                    warnings.append(note)
                if missing_libs:
                    errors.append(
                        f"Unresolved shared libraries in {target.name}: {', '.join(missing_libs)}"
                    )
            checks["ldd"] = ldd_report

    return {"valid": len(errors) == 0, "errors": errors, "warnings": warnings, "checks": checks}


def validate_desktop_entry(desktop_path: Path) -> Tuple[List[str], List[str]]:
    """Validate a Freedesktop ``.desktop`` file statically and via ``desktop-file-validate``."""
    errors: List[str] = []
    warnings: List[str] = []
    if not desktop_path.is_file():
        return [f"Desktop entry file missing: {desktop_path}"], warnings

    content = desktop_path.read_text(encoding="utf-8")
    in_entry = False
    fields: Dict[str, str] = {}
    for lineno, raw_line in enumerate(content.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            in_entry = line == "[Desktop Entry]"
            continue
        if in_entry:
            if "=" not in line:
                errors.append(f"Invalid desktop entry line {lineno}: {raw_line}")
                continue
            key, val = line.split("=", 1)
            fields[key.strip()] = val.strip()

    expected_exact = {
        "Type": "Application",
        "Name": "Parto",
        "Name[fa]": "پرتو",
        "Icon": "parto",
        "Terminal": "false",
    }
    for key, val in expected_exact.items():
        if fields.get(key) != val:
            errors.append(f"Desktop entry {key} expected '{val}', got '{fields.get(key)}'")

    exec_val = fields.get("Exec", "")
    if not exec_val or "parto" not in exec_val:
        errors.append(f"Desktop entry Exec is invalid or missing: '{exec_val}'")

    categories = fields.get("Categories", "")
    if not categories.endswith(";") or "Graphics;" not in categories:
        errors.append(f"Desktop entry Categories must include Graphics and end with ';': '{categories}'")

    if "MimeType" in fields and not any(tok in exec_val for tok in ("%f", "%F", "%u", "%U")):
        errors.append("Desktop entry declares MimeType without %f/%F/%u/%U in Exec")

    dfv = shutil.which("desktop-file-validate")
    if dfv:
        proc = subprocess.run([dfv, str(desktop_path)], capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            errors.append(f"desktop-file-validate failed: {(proc.stdout + proc.stderr).strip()}")
    else:
        warnings.append("desktop-file-validate not installed; ran built-in Freedesktop validation only")

    return errors, warnings


def validate_deb(
    deb_path: Path,
    expected_version: str,
    skip_ldd: bool = False,
    inspect_extracted: bool = True,
) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []
    expected_name = artifact_names(expected_version)["linux_deb"]
    checks: Dict[str, Any] = {
        "mode": "deb",
        "path": str(deb_path),
        "expected_filename": expected_name,
    }

    if not deb_path.is_file():
        return {"valid": False, "errors": [f"DEB package not found: {deb_path}"], "warnings": [], "checks": checks}

    if deb_path.name != expected_name:
        errors.append(f"DEB filename '{deb_path.name}' does not match expected '{expected_name}'")

    checks["size_bytes"] = deb_path.stat().st_size
    checks["sha256"] = sha256_file(deb_path)

    dpkg_deb = shutil.which("dpkg-deb")
    if not dpkg_deb:
        return {"valid": False, "errors": ["dpkg-deb is not installed on this host."], "warnings": [], "checks": checks}

    # Check archive magic (Debian binary package is an `ar` archive)
    if deb_path.read_bytes()[:8] != b"!<arch>\n":
        errors.append(f"File is not a valid Debian ar archive: {deb_path}")

    # dpkg-deb --info
    info_proc = subprocess.run([dpkg_deb, "--info", str(deb_path)], capture_output=True, text=True, check=False)
    if info_proc.returncode != 0:
        errors.append(f"dpkg-deb --info failed: {info_proc.stderr.strip()}")
    else:
        checks["info_ok"] = True

    def _field(name: str) -> str:
        proc = subprocess.run(
            [dpkg_deb, "--field", str(deb_path), name],
            capture_output=True,
            text=True,
            check=False,
        )
        return proc.stdout.strip() if proc.returncode == 0 else ""

    pkg = _field("Package")
    ver = _field("Version")
    arch = _field("Architecture")
    maintainer = _field("Maintainer")
    depends = _field("Depends")
    installed_size = _field("Installed-Size")
    description = _field("Description")
    checks["control"] = {
        "Package": pkg,
        "Version": ver,
        "Architecture": arch,
        "Installed-Size": installed_size,
    }

    if pkg != "parto":
        errors.append(f"DEB Package expected 'parto', got '{pkg}'")
    if ver != expected_version:
        errors.append(f"DEB Version expected '{expected_version}', got '{ver}'")
    if arch != "amd64":
        errors.append(f"DEB Architecture expected 'amd64', got '{arch}'")
    if "Ali Kamrani" not in maintainer:
        errors.append(f"DEB Maintainer missing 'Ali Kamrani': '{maintainer}'")
    if not installed_size.isdigit() or int(installed_size) <= 0:
        errors.append(f"DEB Installed-Size must be a positive integer, got '{installed_size}'")
    if not description:
        errors.append("DEB Description is empty")
    if "libzlib1g" in depends:
        errors.append("DEB Depends references nonexistent package 'libzlib1g' (use 'zlib1g')")
    for dep in REQUIRED_DEB_DEPENDS:
        if not re.search(rf"\b{re.escape(dep)}\b", depends):
            errors.append(f"DEB Depends is missing required system library '{dep}'")

    # dpkg-deb --contents
    contents_proc = subprocess.run([dpkg_deb, "--contents", str(deb_path)], capture_output=True, text=True, check=False)
    if contents_proc.returncode != 0:
        errors.append(f"dpkg-deb --contents failed: {contents_proc.stderr.strip()}")
    else:
        entries: Dict[str, Tuple[str, str]] = {}
        non_root: List[str] = []
        for line in contents_proc.stdout.splitlines():
            parts = line.split(None, 5)
            if len(parts) < 6:
                continue
            perms, owner, _, _, _, entry_path = parts
            # Strip symlink target if present
            clean_path = entry_path.split(" -> ", 1)[0].rstrip("/") or "."
            entries[clean_path] = (perms, owner)
            if owner != "root/root":
                non_root.append(f"{clean_path} ({owner})")

        checks["entry_count"] = len(entries)
        if non_root:
            errors.append(f"DEB contains entries not owned by root/root: {', '.join(non_root[:5])}")

        bad_writable: List[str] = []
        bad_unreadable: List[str] = []
        for entry_path, (perms, _) in entries.items():
            if len(perms) < 10 or perms.startswith("l"):
                continue
            if perms[5] == "w" or perms[8] == "w":
                bad_writable.append(f"{entry_path} ({perms})")
            if entry_path.startswith("./opt/parto") and perms[7] != "r":
                bad_unreadable.append(f"{entry_path} ({perms})")
        if bad_writable:
            errors.append(f"DEB contains group/world-writable entries: {', '.join(bad_writable[:5])}")
        if bad_unreadable:
            errors.append(f"DEB contains non-world-readable entries under /opt/parto: {', '.join(bad_unreadable[:5])}")

        for req_exec in ("./opt/parto/parto", "./usr/bin/parto"):
            if req_exec not in entries:
                errors.append(f"DEB missing executable entry: {req_exec}")
            else:
                perms = entries[req_exec][0]
                if "x" not in perms[1:4] or "x" not in perms[7:10]:
                    errors.append(f"DEB executable {req_exec} is not executable by owner/others: {perms}")

        required_files = [
            "./usr/share/applications/parto.desktop",
            "./usr/share/doc/parto/copyright",
        ] + [f"./usr/share/icons/hicolor/{sz}x{sz}/apps/parto.png" for sz in ICON_SIZES]
        for req_file in required_files:
            if req_file not in entries:
                errors.append(f"DEB missing required file: {req_file}")

    # Extract to temp directory for deep validation
    if inspect_extracted:
        with tempfile.TemporaryDirectory(prefix="parto_deb_validate_") as tmp:
            tmp_path = Path(tmp)
            ext_proc = subprocess.run(
                [dpkg_deb, "-x", str(deb_path), str(tmp_path)],
                capture_output=True,
                text=True,
                check=False,
            )
            if ext_proc.returncode != 0:
                errors.append(f"dpkg-deb extraction failed: {ext_proc.stderr.strip()}")
            else:
                # Desktop entry
                d_errs, d_warns = validate_desktop_entry(
                    tmp_path / "usr" / "share" / "applications" / "parto.desktop"
                )
                errors.extend(d_errs)
                warnings.extend(d_warns)

                # Launcher script
                launcher = tmp_path / "usr" / "bin" / "parto"
                if launcher.is_file():
                    launcher_text = launcher.read_text(encoding="utf-8", errors="replace")
                    if "/opt/parto" not in launcher_text:
                        errors.append("Launcher /usr/bin/parto does not reference /opt/parto")
                    sh_bin = shutil.which("sh")
                    if sh_bin:
                        sh_proc = subprocess.run([sh_bin, "-n", str(launcher)], capture_output=True, text=True, check=False)
                        if sh_proc.returncode != 0:
                            errors.append(f"Launcher shell syntax error: {sh_proc.stderr.strip()}")

                # Hicolor PNG dimensions
                for sz in ICON_SIZES:
                    icon_file = tmp_path / "usr" / "share" / "icons" / "hicolor" / f"{sz}x{sz}" / "apps" / "parto.png"
                    if icon_file.is_file():
                        try:
                            w, h = inspect_png_size(icon_file)
                            if (w, h) != (sz, sz):
                                errors.append(f"Icon {icon_file.name} in {sz}x{sz} has actual size {w}x{h}")
                        except Exception as exc:
                            errors.append(str(exc))

                # Validate extracted /opt/parto bundle
                dist_report = validate_dist(tmp_path / "opt" / "parto", "linux", skip_ldd=skip_ldd)
                errors.extend(dist_report["errors"])
                warnings.extend(dist_report["warnings"])
                checks["extracted_dist"] = dist_report["checks"]

    return {"valid": len(errors) == 0, "errors": errors, "warnings": warnings, "checks": checks}


def validate_windows_installer(
    exe_path: Path,
    expected_version: str,
    min_size_bytes: int = 10_000_000,
) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []
    expected_name = artifact_names(expected_version)["windows_installer"]
    checks: Dict[str, Any] = {
        "mode": "windows-installer",
        "path": str(exe_path),
        "expected_filename": expected_name,
    }

    if not exe_path.is_file():
        return {"valid": False, "errors": [f"Windows installer not found: {exe_path}"], "warnings": [], "checks": checks}

    if exe_path.name != expected_name:
        errors.append(f"Installer filename '{exe_path.name}' does not match expected '{expected_name}'")

    size_bytes = exe_path.stat().st_size
    checks["size_bytes"] = size_bytes
    if size_bytes < min_size_bytes:
        errors.append(
            f"Installer size ({size_bytes} bytes) is below expected minimum ({min_size_bytes} bytes)."
        )

    arch = inspect_binary_arch(exe_path)
    checks["pe_arch"] = arch
    # Note: Inno Setup 6 bootstrapper stub is a PE32 executable that installs x64 payload
    if arch not in ("pe-x86", "pe-x86_64"):
        errors.append(f"Installer is not a valid Windows PE executable (detected: {arch})")

    checks["sha256"] = sha256_file(exe_path)

    vi_errs, vi_warns, vi_meta = _check_windows_pe_version_info(
        exe_path, expected_version, label="Installer"
    )
    errors.extend(vi_errs)
    warnings.extend(vi_warns)
    if vi_meta is not None:
        checks["version_info"] = vi_meta

    return {"valid": len(errors) == 0, "errors": errors, "warnings": warnings, "checks": checks}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Validate Parto packaging artifacts.")
    parser.add_argument(
        "--mode",
        choices=("dist", "deb", "windows-installer"),
        required=True,
        help="Validation mode.",
    )
    parser.add_argument("--path", type=Path, required=True, help="Path to artifact or dist directory.")
    parser.add_argument(
        "--platform",
        choices=("windows", "linux"),
        default=None,
        help="Target platform (required for --mode dist).",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=default_repo_root(),
        help="Repository root used to read authoritative version when --expected-version is omitted.",
    )
    parser.add_argument(
        "--expected-version",
        default=None,
        help="Expected release version (defaults to parto/__init__.py).",
    )
    parser.add_argument(
        "--skip-ldd",
        action="store_true",
        help="Skip ldd shared-library checks (for synthetic archive unit tests only).",
    )
    parser.add_argument(
        "--min-size-bytes",
        type=int,
        default=10_000_000,
        help="Minimum expected size in bytes for --mode windows-installer.",
    )
    parser.add_argument("--json", dest="print_json", action="store_true", help="Output JSON report.")
    args = parser.parse_args(argv)

    expected_version = args.expected_version
    if not expected_version:
        expected_version, _ = read_init_version(args.repo_root.resolve())

    if args.mode == "dist":
        if not args.platform:
            parser.error("--platform is required when --mode is dist")
        report = validate_dist(
            args.path,
            args.platform,
            skip_ldd=args.skip_ldd,
            expected_version=expected_version,
        )
    elif args.mode == "deb":
        report = validate_deb(args.path, expected_version, skip_ldd=args.skip_ldd)
    else:
        report = validate_windows_installer(
            args.path, expected_version, min_size_bytes=args.min_size_bytes
        )

    if args.print_json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        if report["valid"]:
            print(f"OK: {args.mode} validation passed for {args.path}")
        else:
            print(f"FAIL: {args.mode} validation failed for {args.path}", file=sys.stderr)
        for warn in report["warnings"]:
            print(f"WARNING: {warn}", file=sys.stderr)
        for err in report["errors"]:
            print(f"ERROR: {err}", file=sys.stderr)

    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
