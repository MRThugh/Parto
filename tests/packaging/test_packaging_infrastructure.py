# tests/packaging/test_packaging_infrastructure.py
"""
Automated Packaging & Release Infrastructure Tests (stdlib-only, unittest + pytest compatible).

Verifies:
- Authoritative version resolution, consistency checks, and Git tag validation.
- Absence of hardcoded release versions in reusable packaging scripts/templates/workflows.
- PyInstaller spec AST validity, resource discovery declarations, and excludes.
- Windows Inno Setup script (UTF-8 BOM, metadata, x64, dynamic version, no console).
- Windows multi-resolution .ico icon and Linux hicolor PNG generation (without mutating logo.png).
- Debian control template, Freedesktop desktop entry, launcher, and maintainer scripts.
- End-to-end synthetic .deb construction and validation via dpkg-deb (when installed).
- Package validator detection of missing resources, wrong filenames, and leaked dev files.
- GitHub Actions release workflow structure and safety invariants.
- Frozen resource resolution for main.py, parto/themes/palettes.py, and parto/localization/manager.py.
- Localization catalog parity & static AST key hygiene after packaging changes.
- Presence of required documentation sections in PACKAGING.md and README.md.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = REPO_ROOT / "packaging" / "scripts"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import generate_icons
import generate_windows_version_info
import run_smoke_test
import validate_package
import validate_version


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_minimal_elf64_x86_64() -> bytes:
    """Construct a valid 64-byte ELF64 little-endian x86-64 executable header (for static arch tests)."""
    header = bytearray(64)
    header[0:4] = b"\x7fELF"
    header[4] = 2  # ELFCLASS64
    header[5] = 1  # ELFDATA2LSB
    header[6] = 1  # EV_CURRENT
    struct.pack_into("<HHI", header, 16, 2, 0x3E, 1)  # ET_EXEC, EM_X86_64, EV_CURRENT
    return bytes(header)


def _make_minimal_pe(machine: int = 0x8664) -> bytes:
    """Construct a minimal valid DOS+PE header (for static arch tests)."""
    buf = bytearray(0x100)
    buf[0:2] = b"MZ"
    struct.pack_into("<I", buf, 0x3C, 0x80)
    buf[0x80:0x84] = b"PE\x00\x00"
    struct.pack_into("<H", buf, 0x84, machine)
    return bytes(buf)


def _build_synthetic_dist(dist_dir: Path, platform_name: str) -> None:
    """Populate a synthetic PyInstaller 6+ onedir tree mirroring parto.spec output."""
    dist_dir.mkdir(parents=True, exist_ok=True)
    internal = dist_dir / "_internal"
    internal.mkdir()

    if platform_name == "linux":
        exe = dist_dir / "parto"
        exe.write_bytes(_make_minimal_elf64_x86_64())
        exe.chmod(0o755)
        plugin_rels = [
            "PySide6/Qt/plugins/platforms/libqxcb.so",
            "PySide6/Qt/plugins/platforms/libqoffscreen.so",
            "PySide6/Qt/plugins/imageformats/libqsvg.so",
            "PySide6/Qt/plugins/iconengines/libqsvgicon.so",
        ]
    else:
        exe = dist_dir / "Parto.exe"
        exe.write_bytes(_make_minimal_pe(0x8664))
        plugin_rels = [
            "PySide6/plugins/platforms/qwindows.dll",
            "PySide6/plugins/imageformats/qsvg.dll",
            "PySide6/plugins/iconengines/qsvgicon.dll",
        ]

    shutil.copy2(REPO_ROOT / "logo.png", internal / "logo.png")
    shutil.copy2(REPO_ROOT / "LICENSE", internal / "LICENSE")
    shutil.copytree(REPO_ROOT / "parto" / "resources" / "locales", internal / "parto" / "resources" / "locales")
    shutil.copytree(REPO_ROOT / "parto" / "resources" / "assets", internal / "parto" / "resources" / "assets")

    for rel in plugin_rels:
        p = internal / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"stub-plugin")

    babel_dir = internal / "babel"
    (babel_dir / "locale-data").mkdir(parents=True)
    (babel_dir / "locale-data" / "en.dat").write_bytes(b"stub")
    (babel_dir / "locale-data" / "fa.dat").write_bytes(b"stub")
    (babel_dir / "global.dat").write_bytes(b"stub")

    heif_dir = internal / "pillow_heif"
    heif_dir.mkdir()
    (heif_dir / "_pillow_heif.so").write_bytes(b"stub")


class TestVersionManagement(unittest.TestCase):
    def test_repository_version_is_consistent(self) -> None:
        report = validate_version.validate_repository_version(REPO_ROOT)
        self.assertTrue(report["valid"], msg=f"Errors: {report['errors']}")
        version = report["version"]
        self.assertRegex(version, r"^\d+\.\d+\.\d+$")
        self.assertEqual(report["sources"]["pyproject_toml"], version)
        self.assertEqual(report["sources"]["package_json"], version)
        self.assertEqual(report["sources"]["changelog_md"], version)
        self.assertEqual(report["artifacts"]["windows"], f"Parto-Setup-{version}-Windows-x64.exe")
        self.assertEqual(report["artifacts"]["linux"], f"parto_{version}_amd64.deb")

    def test_tag_validation_accepts_matching_and_rejects_mismatch(self) -> None:
        version, _ = validate_version.read_init_version(REPO_ROOT)
        ok_short = validate_version.validate_repository_version(REPO_ROOT, tag=f"v{version}")
        ok_ref = validate_version.validate_repository_version(REPO_ROOT, tag=f"refs/tags/v{version}")
        bad_ver = validate_version.validate_repository_version(REPO_ROOT, tag="v9.9.9")
        bad_prefix = validate_version.validate_repository_version(REPO_ROOT, tag=version)

        self.assertTrue(ok_short["valid"])
        self.assertTrue(ok_ref["valid"])
        self.assertFalse(bad_ver["valid"])
        self.assertFalse(bad_prefix["valid"])

    def test_detects_mismatched_metadata_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "parto").mkdir()
            (root / "parto" / "__init__.py").write_text('__version__ = "1.2.3"\n', encoding="utf-8")
            (root / "pyproject.toml").write_text('[project]\nname = "parto"\nversion = "1.2.4"\n', encoding="utf-8")
            (root / "package.json").write_text('{"name": "parto", "version": "1.2.5"}\n', encoding="utf-8")
            (root / "CHANGELOG.md").write_text("# Changelog\n\n## [1.2.0]\n", encoding="utf-8")

            report = validate_version.validate_repository_version(root, tag="v1.2.3")
            self.assertFalse(report["valid"])
            self.assertGreaterEqual(len(report["errors"]), 3)

            # Works for any future version when aligned
            (root / "pyproject.toml").write_text('[project]\nname = "parto"\nversion = "1.2.3"\n', encoding="utf-8")
            (root / "package.json").write_text('{"name": "parto", "version": "1.2.3"}\n', encoding="utf-8")
            (root / "CHANGELOG.md").write_text("# Changelog\n\n## [Unreleased]\n\n## [1.2.3] - 2027-01-01\n", encoding="utf-8")
            ok = validate_version.validate_repository_version(root, tag="v1.2.3")
            self.assertTrue(ok["valid"], msg=ok["errors"])

    def test_cli_github_output_and_print(self) -> None:
        version, _ = validate_version.read_init_version(REPO_ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            gh_out = Path(tmp) / "gh_output.txt"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "validate_version.py"),
                    "--tag",
                    f"v{version}",
                    "--print",
                    "--github-output",
                    str(gh_out),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            self.assertEqual(proc.stdout.strip(), version)
            lines = dict(line.split("=", 1) for line in gh_out.read_text(encoding="utf-8").splitlines())
            self.assertEqual(lines["version"], version)
            self.assertEqual(lines["windows_version"], f"{version}.0")
            self.assertEqual(lines["tag"], f"v{version}")
            self.assertEqual(lines["windows_artifact"], f"Parto-Setup-{version}-Windows-x64.exe")
            self.assertEqual(lines["linux_artifact"], f"parto_{version}_amd64.deb")

    def test_no_hardcoded_version_in_reusable_packaging_files(self) -> None:
        version, _ = validate_version.read_init_version(REPO_ROOT)
        reusable_files = [
            REPO_ROOT / "packaging" / "pyinstaller" / "parto.spec",
            REPO_ROOT / "packaging" / "pyinstaller" / "runtime_hook_qt.py",
            REPO_ROOT / "packaging" / "windows" / "parto.iss",
            REPO_ROOT / "packaging" / "windows" / "build.ps1",
            REPO_ROOT / "packaging" / "linux" / "build_deb.sh",
            REPO_ROOT / "packaging" / "linux" / "control",
            REPO_ROOT / "packaging" / "linux" / "parto.desktop",
            REPO_ROOT / "packaging" / "linux" / "parto.sh",
            REPO_ROOT / "packaging" / "linux" / "postinst",
            REPO_ROOT / "packaging" / "linux" / "postrm",
            REPO_ROOT / "packaging" / "scripts" / "validate_version.py",
            REPO_ROOT / "packaging" / "scripts" / "generate_icons.py",
            REPO_ROOT / "packaging" / "scripts" / "generate_windows_version_info.py",
            REPO_ROOT / "packaging" / "scripts" / "validate_package.py",
            REPO_ROOT / "packaging" / "scripts" / "run_smoke_test.py",
            REPO_ROOT / ".github" / "workflows" / "build-release.yml",
        ]
        for path in reusable_files:
            text = path.read_text(encoding="utf-8-sig")
            self.assertNotIn(
                version,
                text,
                msg=f"Reusable packaging file {path.relative_to(REPO_ROOT)} hardcodes version {version}",
            )

    def test_future_versions_accepted_and_no_0_3_x_guard(self) -> None:
        vc_text = (REPO_ROOT / "tests" / "unit" / "test_version_consistency.py").read_text(encoding="utf-8")
        self.assertNotIn("(0, 3)", vc_text, "test_version_consistency.py must not hardcode (0, 3)")
        self.assertNotIn('!= "0.4.0"', vc_text, "test_version_consistency.py must not prohibit 0.4.0")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "parto").mkdir()
            for ver in ("0.4.0", "0.5.0", "1.0.0", "2.1.3"):
                (root / "parto" / "__init__.py").write_text(
                    f'"""Version: {ver}\n"""\n__version__ = "{ver}"\n', encoding="utf-8"
                )
                (root / "pyproject.toml").write_text(
                    f'[project]\nname = "parto"\nversion = "{ver}"\n', encoding="utf-8"
                )
                (root / "package.json").write_text(
                    json.dumps({"name": "parto", "version": ver}), encoding="utf-8"
                )
                (root / "CHANGELOG.md").write_text(
                    f"# Changelog\n\n## [{ver}] - 2027-01-01\n", encoding="utf-8"
                )
                report = validate_version.validate_repository_version(root, tag=f"v{ver}")
                self.assertTrue(report["valid"], msg=f"{ver} rejected: {report['errors']}")
                self.assertEqual(report["artifacts"]["windows"], f"Parto-Setup-{ver}-Windows-x64.exe")
                self.assertEqual(report["artifacts"]["linux"], f"parto_{ver}_amd64.deb")

            for bad in ("0.04.0", "01.0.0", "0.4.01"):
                (root / "parto" / "__init__.py").write_text(f'__version__ = "{bad}"\n', encoding="utf-8")
                (root / "pyproject.toml").write_text(f'[project]\nversion = "{bad}"\n', encoding="utf-8")
                (root / "package.json").write_text(json.dumps({"version": bad}), encoding="utf-8")
                (root / "CHANGELOG.md").write_text(f"## [{bad}]\n", encoding="utf-8")
                report = validate_version.validate_repository_version(root, skip_changelog=True)
                self.assertFalse(report["valid"], msg=f"Leading-zero version {bad} should be rejected")

    def test_docstring_mismatch_and_windows_version_bounds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "parto").mkdir()
            (root / "parto" / "__init__.py").write_text(
                '"""Parto\nVersion: 9.9.9\n"""\n__version__ = "1.2.3"\n', encoding="utf-8"
            )
            (root / "pyproject.toml").write_text('[project]\nversion = "1.2.3"\n', encoding="utf-8")
            (root / "package.json").write_text('{"version": "1.2.3"}\n', encoding="utf-8")
            (root / "CHANGELOG.md").write_text("## [1.2.3] - 2027-01-01\n", encoding="utf-8")
            report = validate_version.validate_repository_version(root)
            self.assertFalse(report["valid"], "parto/__init__.py docstring mismatch must be a hard error")
            self.assertTrue(any("docstring" in err for err in report["errors"]))

        self.assertIn("filevers=(65535, 65535, 65535, 0)", generate_windows_version_info.render_version_info("65535.65535.65535"))
        for overflow in ("65536.0.0", "1.70000.0", "0.0.65536"):
            with self.assertRaises(ValueError):
                generate_windows_version_info.render_version_info(overflow)

    def test_doc_badge_mismatch_warning_vs_strict_docs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "parto").mkdir()
            (root / "parto" / "__init__.py").write_text('__version__ = "1.4.0"\n', encoding="utf-8")
            (root / "pyproject.toml").write_text('[project]\nversion = "1.4.0"\n', encoding="utf-8")
            (root / "package.json").write_text('{"version": "1.4.0"}\n', encoding="utf-8")
            (root / "CHANGELOG.md").write_text("## [1.4.0] - 2027-01-01\n", encoding="utf-8")
            (root / "index.html").write_text('<span class="badge">v1.3.0</span>', encoding="utf-8")
            (root / "README.md").write_text("![v](https://img.shields.io/badge/version-1.3.0-blue.svg)", encoding="utf-8")

            warn_report = validate_version.validate_repository_version(root)
            self.assertTrue(warn_report["valid"], msg=warn_report["errors"])
            self.assertEqual(len(warn_report["warnings"]), 2)

            strict_report = validate_version.validate_repository_version(root, strict_docs=True)
            self.assertFalse(strict_report["valid"])
            self.assertEqual(len(strict_report["errors"]), 2)


class TestPackagingFilesAndConfigs(unittest.TestCase):
    def test_pyinstaller_spec_ast_and_declarations(self) -> None:
        spec_path = REPO_ROOT / "packaging" / "pyinstaller" / "parto.spec"
        source = spec_path.read_text(encoding="utf-8")
        ast.parse(source, filename=str(spec_path))

        for required in (
            '"main.py"',
            '"logo.png"',
            '"LICENSE"',
            '"PySide6.QtSvg"',
            'collect_submodules("parto")',
            'collect_data_files("babel")',
            'collect_all("pillow_heif")',
            "COLLECT(",
            'contents_directory="_internal"',
            "console=False",
            "upx=False",
            '"pytest"',
            '"server"',
            "PARTO_WINDOWS_ICON does not exist",
            "PARTO_WINDOWS_VERSION_FILE does not exist",
        ):
            self.assertIn(required, source, msg=f"parto.spec missing expected token: {required}")

    def test_windows_inno_setup_script(self) -> None:
        iss_path = REPO_ROOT / "packaging" / "windows" / "parto.iss"
        raw = iss_path.read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"), "parto.iss must use UTF-8 with BOM for Unicode display name")
        text = raw.decode("utf-8-sig")

        for required in (
            "#ifndef AppVersion",
            "#error",
            "AppName \"Parto\"",
            "AppDisplayName \"Parto — پرتو\"",
            "AppPublisher \"Ali Kamrani\"",
            "MinVersion=10.0",
            "x64compatible",
            "OutputBaseFilename=Parto-Setup-{#AppVersion}-Windows-x64",
            "DisableDirPage=no",
            'Name: "desktopicon"',
            "UninstallDisplayName={#AppDisplayName}",
            "VersionInfoVersion={#AppVersion}.0",
            "VersionInfoProductVersion={#AppVersion}",
            "PrivilegesRequiredOverridesAllowed=dialog commandline",
            "{autoprograms}",
            "{autodesktop}",
        ):
            self.assertIn(required, text, msg=f"parto.iss missing: {required}")

    def test_windows_version_info_generator(self) -> None:
        rendered = generate_windows_version_info.render_version_info("2.5.1")
        self.assertIn("filevers=(2, 5, 1, 0)", rendered)
        self.assertIn("prodvers=(2, 5, 1, 0)", rendered)
        self.assertIn("'FileVersion', '2.5.1.0'", rendered)
        self.assertIn("'ProductVersion', '2.5.1'", rendered)
        self.assertIn("'CompanyName', 'Ali Kamrani'", rendered)
        self.assertIn("'ProductName', 'Parto — پرتو'", rendered)
        self.assertIn("'OriginalFilename', 'Parto.exe'", rendered)

    def test_tracked_windows_ico_and_icon_generator_preserve_logo(self) -> None:
        logo = REPO_ROOT / "logo.png"
        before_hash = _sha256(logo)

        tracked_ico = REPO_ROOT / "packaging" / "windows" / "parto.ico"
        self.assertTrue(tracked_ico.is_file(), "packaging/windows/parto.ico must exist")
        self.assertEqual(generate_icons.inspect_ico(tracked_ico), list(generate_icons.ICON_SIZES))

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            out_ico = tmp_path / "parto.ico"
            out_hicolor = tmp_path / "hicolor"
            rc = generate_icons.main(
                ["--target", "all", "--source", str(logo), "--windows-out", str(out_ico), "--linux-out", str(out_hicolor)]
            )
            self.assertEqual(rc, 0)
            self.assertEqual(generate_icons.inspect_ico(out_ico), list(generate_icons.ICON_SIZES))
            for sz in generate_icons.ICON_SIZES:
                png = out_hicolor / f"{sz}x{sz}" / "apps" / "parto.png"
                self.assertEqual(generate_icons.inspect_png_size(png), (sz, sz))

        self.assertEqual(_sha256(logo), before_hash, "logo.png must never be modified")

    def test_linux_control_desktop_and_shell_scripts(self) -> None:
        control = (REPO_ROOT / "packaging" / "linux" / "control").read_text(encoding="utf-8")
        self.assertTrue(control.endswith("\n"), "Debian control file must end with trailing newline")
        for token in (
            "Package: parto",
            "Version: @VERSION@",
            "Architecture: amd64",
            "Installed-Size: @INSTALLED_SIZE@",
            "Ali Kamrani",
            "libxcb-cursor0",
            "libopengl0",
            "libglib2.0-0t64",
            "zlib1g",
        ):
            self.assertIn(token, control)
        self.assertNotIn("libzlib1g", control)

        d_errs, _ = validate_package.validate_desktop_entry(REPO_ROOT / "packaging" / "linux" / "parto.desktop")
        self.assertEqual(d_errs, [], msg=f"Desktop entry errors: {d_errs}")

        bash = shutil.which("bash")
        if bash:
            proc = subprocess.run([bash, "-n", str(REPO_ROOT / "packaging" / "linux" / "build_deb.sh")], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)

        sh = shutil.which("sh")
        if sh:
            for script in ("parto.sh", "postinst", "postrm"):
                proc = subprocess.run([sh, "-n", str(REPO_ROOT / "packaging" / "linux" / script)], capture_output=True, text=True)
                self.assertEqual(proc.returncode, 0, msg=proc.stderr)

        postrm = (REPO_ROOT / "packaging" / "linux" / "postrm").read_text(encoding="utf-8")
        self.assertNotIn("rm ", postrm)
        self.assertNotIn("$HOME", postrm)

    def test_github_actions_workflow_structure_and_ci_preserved(self) -> None:
        ci_yml = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertIn("name: Parto CI", ci_yml)

        wf_path = REPO_ROOT / ".github" / "workflows" / "build-release.yml"
        wf = wf_path.read_text(encoding="utf-8")
        for token in (
            '- "v*"',
            "workflow_dispatch:",
            "contents: read",
            "contents: write",
            "verify-and-test:",
            "build-windows:",
            "runs-on: windows-latest",
            "build-ubuntu:",
            "runs-on: ubuntu-22.04",
            "publish-release:",
            "needs: [verify-and-test, build-windows, build-ubuntu]",
            "success() && github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v')",
            "libopengl0",
            '--repo "${GH_REPO}"',
            "C:\\Program Files\\Parto",
            "actions/checkout@v4",
            "actions/setup-python@v5",
            "actions/upload-artifact@v4",
            "actions/download-artifact@v4",
            "gh release create",
            "SHA256SUMS.txt",
        ):
            self.assertIn(token, wf, msg=f"build-release.yml missing: {token}")

        # Ensure contents: write appears only once in non-comment YAML lines (scoped to publish-release)
        write_lines = [
            line for line in wf.splitlines()
            if not line.lstrip().startswith("#") and re.match(r"^\s*contents:\s*write\s*$", line)
        ]
        self.assertEqual(len(write_lines), 1, msg=f"Unexpected contents: write lines: {write_lines}")
        # Ensure no tabs and balanced GitHub Actions expression braces
        self.assertNotIn("\t", wf, "YAML workflow must not contain tab characters")
        self.assertEqual(wf.count("${{"), wf.count("}}"), "Unbalanced ${{ }} expressions in workflow")
        # Ensure secrets are never echoed
        self.assertNotRegex(wf, r"echo.*\$\{\{\s*secrets\.")

    def test_runtime_hook_qt_overrides_conflicting_host_paths(self) -> None:
        hook_path = REPO_ROOT / "packaging" / "pyinstaller" / "runtime_hook_qt.py"
        hook_source = hook_path.read_text(encoding="utf-8")

        def _exec_hook(meipass: Path, env_overrides: dict[str, str]) -> dict[str, str]:
            with mock.patch.dict(os.environ, {}, clear=False):
                for key in ("QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH", "PARTO_KEEP_QT_PLUGIN_PATH"):
                    os.environ.pop(key, None)
                os.environ.update(env_overrides)
                with mock.patch.object(sys, "_MEIPASS", str(meipass), create=True):
                    exec(compile(hook_source, str(hook_path), "exec"), {"__name__": "_runtime_hook_test"})
                return {
                    "QT_PLUGIN_PATH": os.environ.get("QT_PLUGIN_PATH", ""),
                    "QT_QPA_PLATFORM_PLUGIN_PATH": os.environ.get("QT_QPA_PLATFORM_PLUGIN_PATH", ""),
                }

        with tempfile.TemporaryDirectory() as tmp:
            meipass = Path(tmp) / "_internal"
            bundled = meipass / "PySide6" / "Qt" / "plugins"
            platforms = bundled / "platforms"
            platforms.mkdir(parents=True)

            # Foreign host paths are overridden
            res = _exec_hook(
                meipass,
                {
                    "QT_PLUGIN_PATH": "/usr/lib/qt5/plugins",
                    "QT_QPA_PLATFORM_PLUGIN_PATH": "/usr/lib/qt5/plugins/platforms",
                },
            )
            self.assertEqual(res["QT_PLUGIN_PATH"], str(bundled.resolve()))
            self.assertEqual(res["QT_QPA_PLATFORM_PLUGIN_PATH"], str(platforms.resolve()))

            # Prefix collision outside _MEIPASS is overridden
            res_prefix = _exec_hook(meipass, {"QT_PLUGIN_PATH": f"{meipass}2/plugins"})
            self.assertEqual(res_prefix["QT_PLUGIN_PATH"], str(bundled.resolve()))

            # Mixed foreign + bundled path is replaced with bundled only
            res_mixed = _exec_hook(meipass, {"QT_PLUGIN_PATH": f"/usr/lib/qt5/plugins{os.pathsep}{bundled}"})
            self.assertEqual(res_mixed["QT_PLUGIN_PATH"], str(bundled.resolve()))

            # Opt-out flag preserves host paths
            res_keep = _exec_hook(
                meipass,
                {"PARTO_KEEP_QT_PLUGIN_PATH": "1", "QT_PLUGIN_PATH": "/custom/plugins"},
            )
            self.assertEqual(res_keep["QT_PLUGIN_PATH"], "/custom/plugins")


class TestValidatorsAndSyntheticDebBuild(unittest.TestCase):
    def test_dist_validator_detects_missing_and_forbidden_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dist = Path(tmp) / "Parto"
            _build_synthetic_dist(dist, "windows")
            ok = validate_package.validate_dist(dist, "windows")
            self.assertTrue(ok["valid"], msg=ok["errors"])

            # Missing logo.png
            (dist / "_internal" / "logo.png").unlink()
            bad_logo = validate_package.validate_dist(dist, "windows")
            self.assertFalse(bad_logo["valid"])
            shutil.copy2(REPO_ROOT / "logo.png", dist / "_internal" / "logo.png")

            # Missing fa locale
            shutil.rmtree(dist / "_internal" / "parto" / "resources" / "locales" / "fa")
            bad_loc = validate_package.validate_dist(dist, "windows")
            self.assertFalse(bad_loc["valid"])
            shutil.copytree(REPO_ROOT / "parto" / "resources" / "locales" / "fa", dist / "_internal" / "parto" / "resources" / "locales" / "fa")

            # Forbidden .env file
            (dist / "_internal" / ".env").write_text("SECRET=1\n", encoding="utf-8")
            bad_env = validate_package.validate_dist(dist, "windows")
            self.assertFalse(bad_env["valid"])

    def test_windows_installer_validator_checks_filename_and_pe(self) -> None:
        version, _ = validate_version.read_init_version(REPO_ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            good_exe = tmp_path / f"Parto-Setup-{version}-Windows-x64.exe"
            good_exe.write_bytes(_make_minimal_pe(0x014C))
            ok = validate_package.validate_windows_installer(good_exe, version, min_size_bytes=64)
            self.assertTrue(ok["valid"], msg=ok["errors"])

            wrong_name = tmp_path / "Parto-Setup-0.0.0-Windows-x64.exe"
            wrong_name.write_bytes(_make_minimal_pe(0x014C))
            bad_name = validate_package.validate_windows_installer(wrong_name, version, min_size_bytes=64)
            self.assertFalse(bad_name["valid"])

            not_pe = tmp_path / "bad" / f"Parto-Setup-{version}-Windows-x64.exe"
            not_pe.parent.mkdir()
            not_pe.write_bytes(b"not a PE executable")
            bad_pe = validate_package.validate_windows_installer(not_pe, version, min_size_bytes=1)
            self.assertFalse(bad_pe["valid"])

    @unittest.skipUnless(shutil.which("dpkg-deb") is not None, "dpkg-deb not installed")
    def test_synthetic_deb_build_and_validation_end_to_end(self) -> None:
        """
        Exercise packaging/linux/build_deb.sh --skip-pyinstaller with a synthetic
        onedir fixture to verify real dpkg-deb packaging, permissions, root/root
        ownership, hicolor icon embedding, and validate_package.py inspection.
        """
        version, _ = validate_version.read_init_version(REPO_ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            dist_dir = tmp_path / "dist_parto"
            out_dir = tmp_path / "release"
            work_dir = tmp_path / "work"
            _build_synthetic_dist(dist_dir, "linux")

            proc = subprocess.run(
                [
                    "bash",
                    str(REPO_ROOT / "packaging" / "linux" / "build_deb.sh"),
                    "--skip-pyinstaller",
                    "--skip-smoke-test",
                    "--skip-ldd",
                    "--dist-dir",
                    str(dist_dir),
                    "--output-dir",
                    str(out_dir),
                    "--work-dir",
                    str(work_dir),
                    "--tag",
                    f"v{version}",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")

            deb_path = out_dir / f"parto_{version}_amd64.deb"
            sha_path = out_dir / f"parto_{version}_amd64.deb.sha256"
            self.assertTrue(deb_path.is_file())
            self.assertTrue(sha_path.is_file())

            # Verify SHA-256 checksum matches
            if shutil.which("sha256sum"):
                chk = subprocess.run(["sha256sum", "-c", sha_path.name], cwd=out_dir, capture_output=True, text=True)
                self.assertEqual(chk.returncode, 0, msg=chk.stderr)

            # Verify maintainer scripts exist inside DEBIAN control archive
            ctrl = subprocess.run(["dpkg-deb", "-I", str(deb_path)], capture_output=True, text=True)
            self.assertEqual(ctrl.returncode, 0)
            self.assertIn("postinst", ctrl.stdout)
            self.assertIn("postrm", ctrl.stdout)

    @unittest.skipUnless(shutil.which("dpkg-deb") is not None, "dpkg-deb not installed")
    def test_synthetic_deb_permissions_under_restrictive_umask(self) -> None:
        if os.name == "nt":
            self.skipTest("POSIX umask test")
        version, _ = validate_version.read_init_version(REPO_ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            dist_dir = tmp_path / "dist_parto"
            out_dir = tmp_path / "release"
            work_dir = tmp_path / "work"
            _build_synthetic_dist(dist_dir, "linux")
            # Simulate restrictive source permissions created under umask 0077
            (dist_dir / "_internal" / "logo.png").chmod(0o600)
            (dist_dir / "_internal" / "pillow_heif").chmod(0o700)

            proc = subprocess.run(
                [
                    "bash",
                    "-c",
                    'umask 0077 && exec bash "$@"',
                    "_",
                    str(REPO_ROOT / "packaging" / "linux" / "build_deb.sh"),
                    "--skip-pyinstaller",
                    "--skip-smoke-test",
                    "--skip-ldd",
                    "--dist-dir",
                    str(dist_dir),
                    "--output-dir",
                    str(out_dir),
                    "--work-dir",
                    str(work_dir),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")

            deb_path = out_dir / f"parto_{version}_amd64.deb"
            contents = subprocess.run(["dpkg-deb", "--contents", str(deb_path)], capture_output=True, text=True, check=True)
            for line in contents.stdout.splitlines():
                parts = line.split(None, 5)
                if len(parts) < 6:
                    continue
                perms, _, _, _, _, entry_path = parts
                if perms.startswith("l"):
                    continue
                self.assertNotEqual(perms[5], "w", msg=f"Group-writable entry: {line}")
                self.assertNotEqual(perms[8], "w", msg=f"World-writable entry: {line}")
                if entry_path.startswith("./opt/parto"):
                    self.assertEqual(perms[7], "r", msg=f"Not world-readable: {line}")

    def test_dist_validator_checks_windows_pe_version_info_on_win32(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dist = Path(tmp) / "Parto"
            _build_synthetic_dist(dist, "windows")

            good_json = json.dumps({
                "CompanyName": "Ali Kamrani",
                "ProductName": "Parto — پرتو",
                "ProductVersion": "0.4.0",
                "FileVersion": "0.4.0.0",
            })
            bad_json = json.dumps({
                "CompanyName": "Ali Kamrani",
                "ProductName": "Parto — پرتو",
                "ProductVersion": "0.3.9",
                "FileVersion": "0.3.9.0",
            })
            with mock.patch.object(validate_package.sys, "platform", "win32"), \
                 mock.patch.object(validate_package.shutil, "which", return_value="pwsh"):
                with mock.patch.object(
                    validate_package.subprocess,
                    "run",
                    return_value=subprocess.CompletedProcess([], 0, stdout=good_json, stderr=""),
                ):
                    ok = validate_package.validate_dist(dist, "windows", expected_version="0.4.0")
                    self.assertTrue(ok["valid"], msg=ok["errors"])
                with mock.patch.object(
                    validate_package.subprocess,
                    "run",
                    return_value=subprocess.CompletedProcess([], 0, stdout=bad_json, stderr=""),
                ):
                    bad = validate_package.validate_dist(dist, "windows", expected_version="0.4.0")
                    self.assertFalse(bad["valid"])
                    self.assertTrue(any("ProductVersion" in e for e in bad["errors"]))


class TestFrozenResourceResolutionAndDocs(unittest.TestCase):
    def test_resource_path_resolution_via_isolated_ast(self) -> None:
        """Test main.resource_path without requiring PySide6 at import time."""
        source = (REPO_ROOT / "main.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        func_node = next(
            n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "resource_path"
        )
        ns = {"os": os, "sys": sys, "__file__": str(REPO_ROOT / "main.py")}
        exec(compile(ast.Module(body=[func_node], type_ignores=[]), "main.py", "exec"), ns)
        rp = ns["resource_path"]

        # Source mode finds logo.png
        self.assertEqual(Path(rp("logo.png")).resolve(), (REPO_ROOT / "logo.png").resolve())

        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "Parto Bundle"
            internal = bundle / "_internal"
            internal.mkdir(parents=True)
            (internal / "logo.png").write_bytes(b"frozen-logo")
            fake_exe = bundle / "Parto.exe"
            fake_exe.write_bytes(b"exe")

            with mock.patch.object(sys, "_MEIPASS", str(internal), create=True), \
                 mock.patch.object(sys, "frozen", True, create=True), \
                 mock.patch.object(sys, "executable", str(fake_exe)):
                self.assertEqual(Path(rp("logo.png")).resolve(), (internal / "logo.png").resolve())

    def test_palettes_frozen_resolution_and_quoted_qss_urls(self) -> None:
        # Load palettes.py directly so parto/themes/__init__.py (which imports PySide6) is not executed
        spec = importlib.util.spec_from_file_location(
            "_parto_palettes_isolated",
            REPO_ROOT / "parto" / "themes" / "palettes.py",
        )
        assert spec is not None and spec.loader is not None
        pal_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pal_mod)

        orig_cache = pal_mod._ASSET_CACHE_DIR
        try:
            with tempfile.TemporaryDirectory(prefix="Program Files Parto ") as tmp:
                internal = Path(tmp) / "_internal"
                assets = internal / "parto" / "resources" / "assets"
                shutil.copytree(REPO_ROOT / "parto" / "resources" / "assets", assets)

                pal_mod._ASSET_CACHE_DIR = None
                with mock.patch.object(sys, "_MEIPASS", str(internal), create=True), \
                     mock.patch.object(sys, "frozen", True, create=True):
                    qss = pal_mod.get_theme_stylesheet("dark")
                    self.assertIn('image: url("', qss)
                    self.assertIn('titlebar-close-icon: url("', qss)
                    self.assertIn(assets.as_posix(), qss)
                    self.assertNotIn("\\", pal_mod.get_spinbox_arrow_icons("dark", pal_mod.THEME_PALETTES["dark"])["up"])

                # Simulate unwritable asset cache dir (regular file blocks os.makedirs even as root)
                blocker = Path(tmp) / "not_a_dir"
                blocker.write_text("readonly", encoding="utf-8")
                pal_mod._ASSET_CACHE_DIR = str(blocker)
                fallback = pal_mod.get_spinbox_arrow_icons("dark", pal_mod.THEME_PALETTES["dark"])
                for icon_path in fallback.values():
                    self.assertTrue(os.path.isfile(icon_path))
        finally:
            pal_mod._ASSET_CACHE_DIR = orig_cache

    def test_localization_discovers_catalogs_and_static_keys_clean(self) -> None:
        from parto.localization.loader import LanguageCatalogLoader
        from parto.localization.validator import scan_codebase_translation_keys, validate_catalog_parity

        en_cat, en_err = LanguageCatalogLoader.load_from_file(
            str(REPO_ROOT / "parto" / "resources" / "locales" / "en" / "locale.json"),
            expected_locale_id="en",
        )
        fa_cat, fa_err = LanguageCatalogLoader.load_from_file(
            str(REPO_ROOT / "parto" / "resources" / "locales" / "fa" / "locale.json"),
            expected_locale_id="fa",
        )
        self.assertIsNone(en_err)
        self.assertIsNone(fa_err)
        assert en_cat is not None and fa_cat is not None

        equal, missing_fa, missing_en = validate_catalog_parity(en_cat, fa_cat)
        self.assertTrue(equal, msg=f"missing_fa={missing_fa}, missing_en={missing_en}")

        scanned = scan_codebase_translation_keys(str(REPO_ROOT))
        unknown_in_en = set(scanned.keys()) - en_cat.keys()
        self.assertEqual(unknown_in_en, set(), msg=f"Unknown translation keys scanned: {unknown_in_en}")

    def test_main_cli_flag_parser_preserves_qt_flags(self) -> None:
        source = (REPO_ROOT / "main.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        func_node = next(
            n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_parse_cli_flags"
        )
        ns = {"os": os}
        exec(compile(ast.Module(body=[func_node], type_ignores=[]), "main.py", "exec"), ns)
        parse = ns["_parse_cli_flags"]

        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PARTO_SMOKE_TEST", None)
            os.environ.pop("PARTO_SMOKE_TEST_OUTPUT", None)
            flags, remaining = parse(
                ["parto", "--platform", "offscreen", "--smoke-test", "--smoke-test-output", "out.json", "--version"]
            )
        self.assertTrue(flags["smoke_test"])
        self.assertEqual(flags["smoke_test_output"], "out.json")
        self.assertTrue(flags["version"])
        self.assertEqual(remaining, ["parto", "--platform", "offscreen"])

    def test_main_cli_flag_parser_equals_syntax(self) -> None:
        source = (REPO_ROOT / "main.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        func_node = next(
            n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_parse_cli_flags"
        )
        ns = {"os": os}
        exec(compile(ast.Module(body=[func_node], type_ignores=[]), "main.py", "exec"), ns)
        parse = ns["_parse_cli_flags"]

        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PARTO_SMOKE_TEST", None)
            os.environ.pop("PARTO_SMOKE_TEST_OUTPUT", None)
            flags, remaining = parse(
                ["parto", "--version-output=ver.txt", "--smoke-test-output=smoke.json", "--platform", "offscreen"]
            )
        self.assertEqual(flags["version_output"], "ver.txt")
        self.assertEqual(flags["smoke_test_output"], "smoke.json")
        self.assertEqual(remaining, ["parto", "--platform", "offscreen"])

    def test_server_py_has_no_hardcoded_current_version_literal(self) -> None:
        version, _ = validate_version.read_init_version(REPO_ROOT)
        server_text = (REPO_ROOT / "server.py").read_text(encoding="utf-8")
        self.assertNotIn(f"v{version}", server_text, "server.py must not hardcode the current version literal")
        self.assertIn("re.sub(", server_text)

    def test_provider_user_agents_use_dynamic_version(self) -> None:
        version, _ = validate_version.read_init_version(REPO_ROOT)
        for rel in (
            "parto/intent/providers/openai_compatible.py",
            "parto/intent/image_gen/providers.py",
        ):
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn(f"Parto-Image-Editor/{version}", text, f"Hardcoded User-Agent version in {rel}")
            self.assertIn("Parto-Image-Editor/{PARTO_VERSION}", text, f"Missing dynamic User-Agent in {rel}")

    def test_smoke_test_runner_contract_with_stub_binary(self) -> None:
        if os.name == "nt":
            self.skipTest("POSIX stub executable test")
        version, _ = validate_version.read_init_version(REPO_ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            stub = tmp_path / "parto_stub"
            stub.write_text(
                f"#!{sys.executable}\n"
                "import json, sys\n"
                "args = sys.argv[1:]\n"
                "if '--version' in args:\n"
                "    out = args[args.index('--version-output') + 1]\n"
                f"    open(out, 'w', encoding='utf-8').write('Parto {version}\\n')\n"
                "    sys.exit(0)\n"
                "if '--smoke-test' in args:\n"
                "    out = args[args.index('--smoke-test-output') + 1]\n"
                "    payload = {\n"
                "        'status': 'ok',\n"
                f"        'version': '{version}',\n"
                "        'main_window_initialized': True,\n"
                "        'svg_image_format': True,\n"
                "        'resources': {'locales': ['en', 'fa']},\n"
                "        'errors': [],\n"
                "    }\n"
                "    open(out, 'w', encoding='utf-8').write(json.dumps(payload))\n"
                "    sys.exit(0)\n",
                encoding="utf-8",
            )
            stub.chmod(0o755)
            report_out = tmp_path / "report.json"
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "run_smoke_test.py"), "--executable", str(stub), "--report-out", str(report_out)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
            self.assertTrue(report_out.is_file())

    def test_documentation_complete(self) -> None:
        pkg_doc = (REPO_ROOT / "PACKAGING.md").read_text(encoding="utf-8")
        for heading in (
            "Architecture",
            "Windows",
            "Ubuntu",
            "GitHub Actions",
            "Qt",
            "Dependencies",
            "Resources",
            "Limitations",
            "Verification",
            "libopengl0",
            "Creating a New Official Release",
        ):
            self.assertIn(heading, pkg_doc, msg=f"PACKAGING.md missing topic: {heading}")
        self.assertNotIn('(major, minor) == (0, 3)', pkg_doc)
        self.assertNotIn('__version__ != "0.4.0"', pkg_doc)

        tests_readme = (REPO_ROOT / "tests" / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("not prematurely set", tests_readme)
        self.assertIn("validate_version.py", tests_readme)

        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("PACKAGING.md", readme)
        self.assertIn("Parto-Setup-", readme)
        self.assertIn("amd64.deb", readme)
        self.assertIn("Install from Source", readme)


def _load_main_ast_defs(*names: str, extra_ns: dict[str, object] | None = None) -> dict[str, object]:
    """Compile selected top-level defs/classes from main.py without importing PySide6."""
    source = (REPO_ROOT / "main.py").read_text(encoding="utf-8")
    tree = ast.parse(source, filename="main.py")
    wanted = set(names)
    nodes = [
        node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name in wanted
    ]
    missing = wanted - {node.name for node in nodes}
    if missing:
        raise AssertionError(f"Missing top-level definitions in main.py: {sorted(missing)}")
    ns: dict[str, object] = {"os": os, "sys": sys, "__file__": str(REPO_ROOT / "main.py")}
    if extra_ns:
        ns.update(extra_ns)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "main.py", "exec"), ns)
    return ns


def _write_posix_stub(path: Path, body: str) -> Path:
    path.write_text(f"#!{sys.executable}\n{body}\n", encoding="utf-8")
    path.chmod(0o755)
    return path


class TestSmokeTestReliabilityAndWindowsRuntime(unittest.TestCase):
    def test_smoke_test_timeout_records_phase_streams_and_diagnostics(self) -> None:
        if os.name == "nt":
            self.skipTest("POSIX stub executable test")
        version, _ = validate_version.read_init_version(REPO_ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            stub = _write_posix_stub(
                tmp_path / "parto_hang",
                (
                    "import json, sys, time\n"
                    "args = sys.argv[1:]\n"
                    "if '--version' in args:\n"
                    "    out = args[args.index('--version-output') + 1]\n"
                    f"    open(out, 'w', encoding='utf-8').write('Parto {version}\\n')\n"
                    "    sys.exit(0)\n"
                    "trace = args[args.index('--smoke-test-trace') + 1]\n"
                    "with open(trace, 'w', encoding='utf-8') as fh:\n"
                    "    fh.write(json.dumps({'kind': 'phase', 'phase': 'bootstrap', 'status': 'start', 'elapsed_ms': 1.0}) + '\\n')\n"
                    "    fh.write(json.dumps({'kind': 'phase', 'phase': 'bootstrap', 'status': 'done', 'elapsed_ms': 2.0}) + '\\n')\n"
                    "    fh.write(json.dumps({'kind': 'phase', 'phase': 'main_window_init', 'status': 'start', 'elapsed_ms': 3.0}) + '\\n')\n"
                    "    fh.write(json.dumps({'kind': 'qt', 'level': 'warning', 'phase': 'main_window_init', 'message': 'simulated qt warning'}) + '\\n')\n"
                    "    fh.flush()\n"
                    "sys.stdout.write('stdout marker Parto — پرتو\\n'); sys.stdout.flush()\n"
                    "sys.stderr.write('stderr marker before hang\\n'); sys.stderr.flush()\n"
                    "time.sleep(60)\n"
                ),
            )
            report_out = tmp_path / "report.json"
            diag_dir = tmp_path / "diag"
            env = dict(os.environ, GITHUB_ACTIONS="true")
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS_DIR / "run_smoke_test.py"),
                    "--executable",
                    str(stub),
                    "--expected-version",
                    version,
                    "--timeout",
                    "1.5",
                    "--report-out",
                    str(report_out),
                    "--diagnostics-dir",
                    str(diag_dir),
                ],
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            self.assertEqual(proc.returncode, 1)
            self.assertIn("::error::", proc.stderr)
            self.assertIn("main_window_init", proc.stderr)
            self.assertTrue(report_out.is_file())

            report = json.loads(report_out.read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "timeout")
            self.assertEqual(report["failure_kind"], "timeout")
            self.assertEqual(report["stage"], "smoke_test")
            self.assertEqual(report["failed_phase"], "main_window_init")
            self.assertTrue(report["timed_out"])
            self.assertEqual(report["timeout_seconds"], 1.5)
            self.assertEqual(Path(report["executable"]).resolve(), stub.resolve())
            self.assertIn("--smoke-test", report["command"])
            self.assertEqual(report["platform"]["sys_platform"], sys.platform)
            self.assertIn("stdout marker Parto — پرتو", report["stdout"])
            self.assertIn("stderr marker before hang", report["stderr"])
            self.assertEqual(report["trace"]["completed_phases"], ["bootstrap"])
            self.assertEqual(report["trace"]["active_phase"], "main_window_init")
            self.assertEqual(len(report["trace"]["qt_messages"]), 1)
            self.assertTrue((diag_dir / "smoke_trace.jsonl").is_file())
            self.assertTrue((diag_dir / "smoke_stdout.log").is_file())
            self.assertTrue((diag_dir / "smoke_stderr.log").is_file())

    def test_version_check_timeout_writes_failure_report(self) -> None:
        if os.name == "nt":
            self.skipTest("POSIX stub executable test")
        version, _ = validate_version.read_init_version(REPO_ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            stub = _write_posix_stub(
                tmp_path / "parto_ver_hang",
                "import sys, time\nsys.stderr.write('hanging in version\\n'); sys.stderr.flush()\ntime.sleep(60)\n",
            )
            report_out = tmp_path / "report.json"
            rc = run_smoke_test.main(
                [
                    "--executable",
                    str(stub),
                    "--expected-version",
                    version,
                    "--timeout",
                    "1.0",
                    "--report-out",
                    str(report_out),
                ]
            )
            self.assertEqual(rc, 1)
            report = json.loads(report_out.read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "timeout")
            self.assertEqual(report["stage"], "version_check")
            self.assertEqual(report["failed_phase"], "version_check")
            self.assertTrue(report["timed_out"])
            self.assertIn("hanging in version", report["stderr"])

    def test_timeout_during_teardown_preserves_written_app_report(self) -> None:
        if os.name == "nt":
            self.skipTest("POSIX stub executable test")
        version, _ = validate_version.read_init_version(REPO_ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            stub = _write_posix_stub(
                tmp_path / "parto_teardown_hang",
                (
                    "import json, sys, time\n"
                    "args = sys.argv[1:]\n"
                    "if '--version' in args:\n"
                    "    open(args[args.index('--version-output') + 1], 'w', encoding='utf-8').write("
                    f"'Parto {version}\\n')\n"
                    "    sys.exit(0)\n"
                    "out = args[args.index('--smoke-test-output') + 1]\n"
                    "trace = args[args.index('--smoke-test-trace') + 1]\n"
                    "payload = {'status': 'ok', "
                    f"'version': '{version}', "
                    "'main_window_initialized': True, 'svg_image_format': True, "
                    "'resources': {'locales': ['en', 'fa']}, 'errors': []}\n"
                    "open(out, 'w', encoding='utf-8').write(json.dumps(payload))\n"
                    "with open(trace, 'w', encoding='utf-8') as fh:\n"
                    "    for ev in (\n"
                    "        {'kind': 'phase', 'phase': 'report_write', 'status': 'start'},\n"
                    "        {'kind': 'phase', 'phase': 'report_write', 'status': 'done'},\n"
                    "        {'kind': 'phase', 'phase': 'qt_teardown', 'status': 'start'},\n"
                    "    ):\n"
                    "        fh.write(json.dumps(ev) + '\\n')\n"
                    "    fh.flush()\n"
                    "time.sleep(60)\n"
                ),
            )
            report_out = tmp_path / "report.json"
            rc = run_smoke_test.main(
                [
                    "--executable",
                    str(stub),
                    "--expected-version",
                    version,
                    "--timeout",
                    "1.5",
                    "--report-out",
                    str(report_out),
                ]
            )
            self.assertEqual(rc, 1)
            report = json.loads(report_out.read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "timeout")
            self.assertEqual(report["failed_phase"], "qt_teardown")
            self.assertIsInstance(report["app_report"], dict)
            self.assertEqual(report["app_report"]["status"], "ok")

    def test_timeout_terminates_child_and_grandchild_processes_posix(self) -> None:
        if os.name == "nt":
            self.skipTest("POSIX process-group test")
        version, _ = validate_version.read_init_version(REPO_ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            child_pid_file = tmp_path / "child.pid"
            grand_pid_file = tmp_path / "grandchild.pid"
            grand_code = (
                "import os, signal, time; "
                "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                f"open({str(grand_pid_file)!r}, 'w', encoding='utf-8').write(str(os.getpid())); "
                "time.sleep(60)"
            )
            stub = _write_posix_stub(
                tmp_path / "parto_spawn_grandchild",
                (
                    "import os, subprocess, sys, time\n"
                    "args = sys.argv[1:]\n"
                    "if '--version' in args:\n"
                    "    open(args[args.index('--version-output') + 1], 'w', encoding='utf-8').write("
                    f"'Parto {version}\\n')\n"
                    "    sys.exit(0)\n"
                    f"open({str(child_pid_file)!r}, 'w', encoding='utf-8').write(str(os.getpid()))\n"
                    f"subprocess.Popen([sys.executable, '-c', {grand_code!r}])\n"
                    "time.sleep(60)\n"
                ),
            )
            report_out = tmp_path / "report.json"
            rc = run_smoke_test.main(
                [
                    "--executable",
                    str(stub),
                    "--expected-version",
                    version,
                    "--timeout",
                    "1.5",
                    "--report-out",
                    str(report_out),
                ]
            )
            self.assertEqual(rc, 1)
            report = json.loads(report_out.read_text(encoding="utf-8"))
            self.assertTrue(report["cleanup"]["terminated"])
            self.assertTrue(child_pid_file.is_file())
            self.assertTrue(grand_pid_file.is_file())

            child_pid = int(child_pid_file.read_text(encoding="utf-8").strip())
            grand_pid = int(grand_pid_file.read_text(encoding="utf-8").strip())
            for pid in (child_pid, grand_pid):
                deadline = time.monotonic() + 3.0
                alive = True
                while time.monotonic() < deadline:
                    try:
                        os.kill(pid, 0)
                    except ProcessLookupError:
                        alive = False
                        break
                    except PermissionError:
                        break
                    time.sleep(0.05)
                self.assertFalse(alive, msg=f"Orphaned process {pid} survived smoke-test timeout cleanup")

    def test_terminate_process_tree_windows_uses_taskkill_and_falls_back(self) -> None:
        fake_proc = mock.MagicMock()
        fake_proc.pid = 4242
        fake_proc.poll.side_effect = [None, 1, 1, 1]
        fake_proc.wait.return_value = 1

        with mock.patch.object(run_smoke_test.shutil, "which", return_value=r"C:\Windows\System32\taskkill.exe"), \
             mock.patch.object(
                 run_smoke_test.subprocess,
                 "run",
                 return_value=subprocess.CompletedProcess([], 0, stdout="SUCCESS", stderr=""),
             ) as mock_run:
            info = run_smoke_test._terminate_process_tree(fake_proc, grace_seconds=0.1, platform_name="win32")

        self.assertTrue(info["terminated"])
        self.assertEqual(info["method"], "taskkill")
        mock_run.assert_called_once()
        cmd = mock_run.call_args.args[0]
        self.assertEqual(cmd, [r"C:\Windows\System32\taskkill.exe", "/F", "/T", "/PID", "4242"])
        self.assertNotIn("shell", mock_run.call_args.kwargs)

        # Fallback to proc.kill() when taskkill is unavailable
        fallback_proc = mock.MagicMock()
        fallback_proc.pid = 5151
        fallback_proc.poll.side_effect = [None, None, None, -9]
        fallback_proc.wait.side_effect = [subprocess.TimeoutExpired("x", 0.1), -9]
        with mock.patch.object(run_smoke_test.shutil, "which", return_value=None):
            fb_info = run_smoke_test._terminate_process_tree(fallback_proc, grace_seconds=0.1, platform_name="win32")
        fallback_proc.kill.assert_called_once()
        self.assertTrue(fb_info["terminated"])
        self.assertEqual(fb_info["method"], "proc.kill")

    def test_missing_report_and_invalid_json_report_handling(self) -> None:
        if os.name == "nt":
            self.skipTest("POSIX stub executable test")
        version, _ = validate_version.read_init_version(REPO_ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            crash_stub = _write_posix_stub(
                tmp_path / "parto_crash",
                (
                    "import sys\n"
                    "args = sys.argv[1:]\n"
                    "if '--version' in args:\n"
                    "    open(args[args.index('--version-output') + 1], 'w', encoding='utf-8').write("
                    f"'Parto {version}\\n')\n"
                    "    sys.exit(0)\n"
                    "sys.stderr.write('fatal crash\\n')\n"
                    "sys.exit(139)\n"
                ),
            )
            crash_report = tmp_path / "crash_report.json"
            rc = run_smoke_test.main(
                ["--executable", str(crash_stub), "--expected-version", version, "--report-out", str(crash_report)]
            )
            self.assertEqual(rc, 1)
            data = json.loads(crash_report.read_text(encoding="utf-8"))
            self.assertEqual(data["failure_kind"], "missing_report")
            self.assertEqual(data["returncode"], 139)

            bad_json_stub = _write_posix_stub(
                tmp_path / "parto_bad_json",
                (
                    "import sys\n"
                    "args = sys.argv[1:]\n"
                    "if '--version' in args:\n"
                    "    open(args[args.index('--version-output') + 1], 'w', encoding='utf-8').write("
                    f"'Parto {version}\\n')\n"
                    "    sys.exit(0)\n"
                    "open(args[args.index('--smoke-test-output') + 1], 'w', encoding='utf-8').write('{truncated')\n"
                    "sys.exit(0)\n"
                ),
            )
            bad_report = tmp_path / "bad_report.json"
            rc2 = run_smoke_test.main(
                ["--executable", str(bad_json_stub), "--expected-version", version, "--report-out", str(bad_report)]
            )
            self.assertEqual(rc2, 1)
            data2 = json.loads(bad_report.read_text(encoding="utf-8"))
            self.assertEqual(data2["failure_kind"], "invalid_report")
            self.assertIsNotNone(data2["app_report_parse_error"])

    def test_missing_qt_plugins_and_empty_platform_detected(self) -> None:
        if os.name == "nt":
            self.skipTest("POSIX stub executable test")
        version, _ = validate_version.read_init_version(REPO_ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            stub = _write_posix_stub(
                tmp_path / "parto_missing_plugins",
                (
                    "import json, sys\n"
                    "args = sys.argv[1:]\n"
                    "if '--version' in args:\n"
                    "    open(args[args.index('--version-output') + 1], 'w', encoding='utf-8').write("
                    f"'Parto {version}\\n')\n"
                    "    sys.exit(0)\n"
                    "payload = {\n"
                    "    'status': 'ok',\n"
                    f"    'version': '{version}',\n"
                    "    'frozen': True,\n"
                    "    'qt_platform': '',\n"
                    "    'svg_image_format': False,\n"
                    "    'qt_plugins_on_disk': {'missing': ['platforms/qwindows.dll']},\n"
                    "    'main_window_initialized': True,\n"
                    "    'resources': {'locales': ['en', 'fa']},\n"
                    "    'errors': [],\n"
                    "}\n"
                    "open(args[args.index('--smoke-test-output') + 1], 'w', encoding='utf-8').write(json.dumps(payload))\n"
                ),
            )
            report_out = tmp_path / "report.json"
            rc = run_smoke_test.main(
                ["--executable", str(stub), "--expected-version", version, "--report-out", str(report_out)]
            )
            self.assertEqual(rc, 1)
            data = json.loads(report_out.read_text(encoding="utf-8"))
            self.assertEqual(data["failure_kind"], "assertion_failed")
            joined = "\n".join(data["errors"])
            self.assertIn("SVG", joined)
            self.assertIn("qt_platform", joined)
            self.assertIn("qwindows.dll", joined)

    def test_main_write_text_safe_handles_cp1252_none_and_closed_streams(self) -> None:
        ns = _load_main_ast_defs("_write_stream_safe", "_write_stderr_safe", "_write_text_safe")
        write_text_safe = ns["_write_text_safe"]
        write_stderr_safe = ns["_write_stderr_safe"]
        payload = json.dumps({"display_name": "Parto — پرتو", "status": "ok"}, ensure_ascii=False)

        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "smoke.json"
            raw_buf = io.BytesIO()
            strict_cp1252 = io.TextIOWrapper(raw_buf, encoding="cp1252", errors="strict")
            with mock.patch.object(sys, "stdout", strict_cp1252):
                write_text_safe(payload, str(out_file))  # type: ignore[operator]
            strict_cp1252.flush()
            decoded_stdout = raw_buf.getvalue().decode("cp1252")
            self.assertIn("Parto", decoded_stdout)
            self.assertEqual(json.loads(out_file.read_text(encoding="utf-8"))["display_name"], "Parto — پرتو")

            # sys.stdout = None (Windows windowed executable without redirected handle)
            out_file_none = Path(tmp) / "smoke_none.json"
            with mock.patch.object(sys, "stdout", None):
                write_text_safe(payload, str(out_file_none))  # type: ignore[operator]
            self.assertEqual(json.loads(out_file_none.read_text(encoding="utf-8"))["display_name"], "Parto — پرتو")

            # Closed stream
            closed = io.StringIO()
            closed.close()
            out_file_closed = Path(tmp) / "smoke_closed.json"
            with mock.patch.object(sys, "stdout", closed):
                write_text_safe(payload, str(out_file_closed))  # type: ignore[operator]
            self.assertTrue(out_file_closed.is_file())

            # _write_stderr_safe on strict cp1252 and None
            err_buf = io.BytesIO()
            err_stream = io.TextIOWrapper(err_buf, encoding="cp1252", errors="strict")
            with mock.patch.object(sys, "stderr", err_stream):
                write_stderr_safe("ERROR: Parto — پرتو")  # type: ignore[operator]
            self.assertIn("ERROR: Parto", err_buf.getvalue().decode("cp1252"))
            with mock.patch.object(sys, "stderr", None):
                write_stderr_safe("ERROR: Parto — پرتو")  # type: ignore[operator]

    def test_runner_safe_print_and_build_smoke_env_isolation(self) -> None:
        buf = io.BytesIO()
        strict_cp1252 = io.TextIOWrapper(buf, encoding="cp1252", errors="strict")
        run_smoke_test._safe_print('{"display_name": "Parto — پرتو"}', stream=strict_cp1252)
        self.assertIn("Parto", buf.getvalue().decode("cp1252"))
        with mock.patch.object(run_smoke_test.sys, "stdout", None):
            run_smoke_test._safe_print("ignored")

        with tempfile.TemporaryDirectory() as tmp:
            linux_root = Path(tmp) / "linux"
            linux_env = run_smoke_test._build_smoke_env(linux_root, base_env={}, platform_name="linux")
            for sub in ("home", "appdata", "localappdata", "config", "data", "cache", "temp"):
                self.assertTrue((linux_root / sub).is_dir(), msg=f"Missing created dir: {sub}")
            self.assertEqual(linux_env["QT_QPA_PLATFORM"], "offscreen")
            self.assertEqual(linux_env["PYTHONUTF8"], "1")
            self.assertEqual(linux_env["PYTHONIOENCODING"], "utf-8:replace")
            self.assertEqual(linux_env["PARTO_REDUCED_MOTION"], "1")

            win_root = Path(tmp) / "win"
            with mock.patch.object(
                run_smoke_test.ntpath,
                "splitdrive",
                return_value=("C:", r"\Users\runner\AppData\Local\Temp\smoke\home"),
            ):
                win_env = run_smoke_test._build_smoke_env(win_root, base_env={}, platform_name="win32")
            self.assertNotIn("QT_QPA_PLATFORM", win_env, "Windows smoke env must not force QT_QPA_PLATFORM=offscreen")
            self.assertEqual(win_env["HOMEDRIVE"], "C:")
            self.assertEqual(win_env["HOMEPATH"], r"\Users\runner\AppData\Local\Temp\smoke\home")
            self.assertIn("qt.qpa.plugin.warning=true", win_env["QT_LOGGING_RULES"])

    def test_runtime_hook_qt_windows_set_error_mode_only_in_smoke_test(self) -> None:
        hook_path = REPO_ROOT / "packaging" / "pyinstaller" / "runtime_hook_qt.py"
        hook_source = hook_path.read_text(encoding="utf-8")

        fake_kernel32 = types.SimpleNamespace(SetErrorMode=mock.MagicMock())
        fake_ctypes = types.SimpleNamespace(windll=types.SimpleNamespace(kernel32=fake_kernel32))

        with mock.patch.object(sys, "platform", "win32"), \
             mock.patch.dict(sys.modules, {"ctypes": fake_ctypes}), \
             mock.patch.dict(os.environ, {"PARTO_SMOKE_TEST": "1"}, clear=False):
            exec(compile(hook_source, str(hook_path), "exec"), {"__name__": "_runtime_hook_win_smoke"})
        fake_kernel32.SetErrorMode.assert_called_once_with(0x0001 | 0x0002 | 0x8000)

        fake_kernel32.SetErrorMode.reset_mock()
        with mock.patch.object(sys, "platform", "win32"), \
             mock.patch.dict(sys.modules, {"ctypes": fake_ctypes}), \
             mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PARTO_SMOKE_TEST", None)
            exec(compile(hook_source, str(hook_path), "exec"), {"__name__": "_runtime_hook_win_normal"})
        fake_kernel32.SetErrorMode.assert_not_called()

    def test_main_smoke_tracer_and_parse_trace_roundtrip(self) -> None:
        ns = _load_main_ast_defs("_SmokeTracer")
        tracer_cls = ns["_SmokeTracer"]
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            trace_file = tmp_path / "trace.jsonl"
            tracer = tracer_cls(str(trace_file))  # type: ignore[operator]
            tracer.start("bootstrap")
            tracer.done("bootstrap")
            tracer.start("qapplication_init")
            tracer.qt_message("warning", "plugin path adjusted")
            tracer.error("qapplication_init", "boom")
            tracer.close()

            with open(trace_file, "a", encoding="utf-8") as fh:
                fh.write("Fatal Python error: Segmentation fault\n")

            parsed = run_smoke_test._parse_trace_file(trace_file)
            self.assertTrue(parsed["exists"])
            self.assertEqual(parsed["completed_phases"], ["bootstrap"])
            self.assertEqual(parsed["error_phase"], "qapplication_init")
            self.assertEqual(parsed["error_message"], "boom")
            self.assertEqual(len(parsed["qt_messages"]), 1)
            self.assertIn("Fatal Python error: Segmentation fault", parsed["unparsed_lines"])

            # Unwritable trace path (parent is an existing regular file) must not raise
            blocker = tmp_path / "blocker"
            blocker.write_text("x", encoding="utf-8")
            bad_tracer = tracer_cls(str(blocker / "trace.jsonl"))  # type: ignore[operator]
            bad_tracer.start("bootstrap")
            bad_tracer.done("bootstrap")
            bad_tracer.close()

    def test_main_frozen_smoke_test_contract_and_py310_ast(self) -> None:
        for rel in (
            "main.py",
            "parto/ui/main_window.py",
            "packaging/scripts/run_smoke_test.py",
            "packaging/pyinstaller/runtime_hook_qt.py",
        ):
            src = (REPO_ROOT / rel).read_text(encoding="utf-8")
            ast.parse(src, filename=rel, feature_version=(3, 10))
            ast.parse(src, filename=rel, feature_version=(3, 11))

        ns = _load_main_ast_defs("_parse_cli_flags")
        parse = ns["_parse_cli_flags"]
        with mock.patch.dict(os.environ, {}, clear=False):
            for key in ("PARTO_SMOKE_TEST", "PARTO_SMOKE_TEST_OUTPUT", "PARTO_SMOKE_TEST_TRACE"):
                os.environ.pop(key, None)
            flags_sep, rem_sep = parse(["parto", "--smoke-test-trace", "t.jsonl", "--platform", "windows"])  # type: ignore[operator]
            flags_eq, rem_eq = parse(["parto", "--smoke-test-trace=t2.jsonl"])  # type: ignore[operator]
        self.assertEqual(flags_sep["smoke_test_trace"], "t.jsonl")
        self.assertEqual(rem_sep, ["parto", "--platform", "windows"])
        self.assertEqual(flags_eq["smoke_test_trace"], "t2.jsonl")
        self.assertEqual(rem_eq, ["parto"])

        main_src = (REPO_ROOT / "main.py").read_text(encoding="utf-8")
        for token in (
            "MainWindow()",
            "def _write_stderr_safe(",
            "_pump_events_bounded",
            "qInstallMessageHandler",
            "clear_icon_cache()",
            "SetErrorMode",
            "_set_abort_behavior",
            "QStandardPaths.setTestModeEnabled(True)",
            "except BaseException",
            "if sys.platform.startswith(\"linux\"):",
        ):
            self.assertIn(token, main_src, msg=f"main.py missing expected smoke-test contract token: {token}")

        # Report must be written before MainWindow is closed and Qt resources are torn down
        idx_report = main_src.index('tracer.start("report_write")')
        idx_close = main_src.index('tracer.start("window_close")')
        idx_teardown = main_src.index('tracer.start("qt_teardown")')
        self.assertLess(idx_report, idx_close)
        self.assertLess(idx_close, idx_teardown)

        # MainWindow.closeEvent cleans up toast, dock animators, and ActionContextManager
        mw_src = (REPO_ROOT / "parto" / "ui" / "main_window.py").read_text(encoding="utf-8")
        self.assertIn("layers_animator", mw_src)
        self.assertIn("ctx.set_environment(None, None)", mw_src)

    def test_windows_ci_and_build_script_diagnostics_and_ubuntu_unchanged(self) -> None:
        ps1 = (REPO_ROOT / "packaging" / "windows" / "build.ps1").read_text(encoding="utf-8")
        self.assertIn('"--timeout", "60"', ps1)
        self.assertIn('"--diagnostics-dir"', ps1)
        self.assertIn("smoke_logs_windows", ps1)

        wf = (REPO_ROOT / ".github" / "workflows" / "build-release.yml").read_text(encoding="utf-8")
        self.assertIn("--diagnostics-dir build/windows/smoke_logs_installed", wf)
        self.assertIn("build/windows/smoke_logs_*/**", wf)
        self.assertIn("if: failure()", wf)
        self.assertIn("GITHUB_STEP_SUMMARY", wf)
        self.assertIn("if: always()", wf)
        self.assertIn("bash packaging/linux/build_deb.sh", wf)
        self.assertIn("needs: [verify-and-test, build-windows, build-ubuntu]", wf)


if __name__ == "__main__":
    unittest.main()
