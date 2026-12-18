# Parto — Cross-Platform Release & Packaging Guide

This document describes the permanent, automated build and distribution infrastructure for **Parto (پرتو)** (`MRThugh/Parto`). Every official release tagged `v{VERSION}` builds and attaches independently installable packages for Windows 10/11 (x64) and Ubuntu Linux (x64) without manual workflow edits.

| Platform | Target OS | Format | Output Filename |
| :--- | :--- | :--- | :--- |
| Windows | Windows 10 / 11 (x64) | Inno Setup 6 installer | `Parto-Setup-{VERSION}-Windows-x64.exe` |
| Linux | Ubuntu 22.04 LTS+ (x86_64 / amd64) | Native Debian package | `parto_{VERSION}_amd64.deb` |

Each release also attaches `SHA256SUMS.txt` containing SHA-256 digests for both installers.

---

## Architecture of the Release System

```text
Parto/
├── .github/workflows/
│   ├── ci.yml                                 # Existing push/PR CI (Python 3.10–3.12)
│   └── build-release.yml                      # Permanent tag & manual release pipeline
├── packaging/
│   ├── requirements-build.txt                 # Build-only deps (PyInstaller 6.x)
│   ├── pyinstaller/
│   │   ├── parto.spec                         # Universal one-folder spec (Windows + Linux)
│   │   └── runtime_hook_qt.py                 # Defensive Qt plugin & Windows DLL path hook
│   ├── windows/
│   │   ├── parto.iss                          # Inno Setup 6 script (UTF-8 with BOM, x64)
│   │   ├── parto.ico                          # Multi-size Windows icon generated from logo.png
│   │   └── build.ps1                          # Windows build + validate + smoke test + ISCC
│   ├── linux/
│   │   ├── build_deb.sh                       # Linux build + stage + dpkg-deb + validate
│   │   ├── control                            # Debian control template (@VERSION@, @INSTALLED_SIZE@)
│   │   ├── parto.desktop                      # Freedesktop desktop entry (EN + FA)
│   │   ├── parto.sh                           # POSIX launcher installed to /usr/bin/parto
│   │   ├── postinst                           # Desktop DB & hicolor icon cache refresh
│   │   └── postrm                             # Cache refresh on removal (preserves user data)
│   └── scripts/
│       ├── validate_version.py                # Authoritative version reader & consistency check
│       ├── generate_icons.py                  # logo.png -> parto.ico + hicolor PNGs
│       ├── generate_windows_version_info.py   # PyInstaller VSVersionInfo generator
│       ├── validate_package.py                # dist / .deb / .exe validator
│       └── run_smoke_test.py                  # Isolated headless runtime smoke test
└── tests/packaging/
    └── test_packaging_infrastructure.py       # Automated packaging test suite
```

### Key Design Choices

- **One-folder PyInstaller (`COLLECT`, PyInstaller 6 `_internal/` layout):** Avoids one-file temp-directory extraction overhead, prevents Qt plugin lookup issues, keeps startup fast, and avoids Windows antivirus false positives. `upx=False` and `strip=False` preserve Qt `.qtmetadata` sections and binary integrity.
- **Single authoritative version source (`parto/__init__.py`):** No reusable packaging script, spec, template, or workflow hardcodes a release version. `validate_version.py` reads `__version__` via AST, requires strict `MAJOR.MINOR.PATCH` Semantic Versioning (no leading zeros), verifies exact parity with the `parto/__init__.py` docstring `Version:` header, `pyproject.toml`, `package.json`, `CHANGELOG.md`, and the Git tag `v{VERSION}`, and checks `index.html` and `README.md` version badges (warning by default; enforced as errors with `--strict-docs`).
- **Native GitHub-hosted runners:** Windows installers compile on `windows-latest`; Ubuntu packages compile on `ubuntu-22.04` (linking against glibc `<= 2.35` so binaries remain forward-compatible with Ubuntu 22.04, 24.04, and newer releases).
- **Atomic release publishing:** `publish-release` runs only on `push` to `v*` tags after `verify-and-test`, `build-windows`, and `build-ubuntu` all succeed. If either platform fails, no partial release is published.

---

## Supported Operating Systems

- **Windows 10 and Windows 11 (x64 / x86_64):** Supports system-wide installation (`C:\Program Files\Parto`) or per-user installation (`%LOCALAPPDATA%\Programs\Parto`) via the installer dialog. No preinstalled Python is required.
- **Ubuntu 22.04 LTS, Ubuntu 24.04 LTS, and newer (amd64):** Installed to `/opt/parto/` with `/usr/bin/parto` launcher, `/usr/share/applications/parto.desktop`, and Freedesktop hicolor icons (`16x16` through `256x256`). No preinstalled Python or pip is required. Unavoidable system shared libraries (glibc, XCB/X11, OpenGL/EGL, fontconfig, D-Bus, GLib with `libglib2.0-0 | libglib2.0-0t64` transition support) are declared in `packaging/linux/control` and resolved automatically by `apt`.

---

## Required Development Tools

### Windows (Local Build)
- Python 3.10–3.12 **64-bit (x64)**
- PowerShell 5.1 or PowerShell 7 (`pwsh`)
- [Inno Setup 6](https://jrsoftware.org/isinfo.php) (`winget install JRSoftware.InnoSetup` or `choco install innosetup`)
- Python packages from `requirements.txt` and `packaging/requirements-build.txt`

### Ubuntu (Local Build)
- Ubuntu 22.04 LTS x86_64 (recommended for glibc compatibility) or newer
- Python 3.10–3.12 (`python3-venv`, `python3-pip`)
- System tools & Qt/XCB libraries:
  ```bash
  sudo apt-get update
  sudo apt-get install -y \
    binutils desktop-file-utils dpkg-dev file \
    libdbus-1-3 libegl1 libfontconfig1 libfreetype6 libgl1 libopengl0 \
    libx11-6 libx11-xcb1 libxcb-cursor0 libxcb-glx0 libxcb-icccm4 \
    libxcb-image0 libxcb-keysyms1 libxcb-randr0 libxcb-render-util0 \
    libxcb-render0 libxcb-shape0 libxcb-shm0 libxcb-sync1 libxcb-util1 \
    libxcb-xfixes0 libxcb-xinerama0 libxcb-xkb1 libxkbcommon-x11-0 libxkbcommon0
  ```
- Python packages from `requirements.txt` and `packaging/requirements-build.txt`

---

## Local Windows Build Instructions

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
pip install -r packaging/requirements-build.txt

# Build PyInstaller bundle, validate, smoke test, and compile Inno Setup installer
.\packaging\windows\build.ps1 -Clean
```

Output:
- `dist\release\Parto-Setup-{VERSION}-Windows-x64.exe`
- `dist\release\Parto-Setup-{VERSION}-Windows-x64.exe.sha256`

Useful flags:
- `-SkipChangelogCheck` — allow local test builds before cutting a `CHANGELOG.md` entry.
- `-SkipSmokeTest` — skip launching `Parto.exe --smoke-test`.
- `-OutputDir <path>` — write installer to a custom directory.

---

## Local Ubuntu Build Instructions

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
pip install -r packaging/requirements-build.txt

# Build PyInstaller bundle, stage .deb, validate, and run offscreen smoke test
bash packaging/linux/build_deb.sh --clean
```

Output:
- `dist/release/parto_{VERSION}_amd64.deb`
- `dist/release/parto_{VERSION}_amd64.deb.sha256`

Test installing and removing the generated package locally:
```bash
sudo apt-get install -y ./dist/release/parto_*_amd64.deb
parto --version
QT_QPA_PLATFORM=offscreen python3 packaging/scripts/run_smoke_test.py --executable /usr/bin/parto
sudo apt-get remove -y parto
```

Useful flags:
- `--skip-pyinstaller --dist-dir <dir>` — repackage an existing PyInstaller bundle.
- `--skip-changelog` — allow dry-run builds before cutting a `CHANGELOG.md` entry.
- `--skip-smoke-test` — skip running `parto --smoke-test`.
- `--output-dir <dir>` — write `.deb` to a custom directory.

---

## Running Packaging Tests & Generating a Test Build

```bash
# Run packaging infrastructure tests (stdlib-only, works without PySide6/pytest)
python3 -m unittest discover -s tests/packaging -v

# Run full test suite (when PySide6, Pillow, NumPy, Babel, and pytest are installed)
QT_QPA_PLATFORM=offscreen pytest -v

# Validate version consistency standalone
python3 packaging/scripts/validate_version.py --json
```

### Triggering a Non-Publishing Test Build in GitHub Actions

1. Open **Actions → Parto Build & Release** in GitHub.
2. Click **Run workflow** on your target branch.
3. Optionally check **Skip CHANGELOG.md release header check** if testing before updating `CHANGELOG.md`.
4. Download `windows-installer` and `ubuntu-deb` from the workflow run's **Artifacts** section. Manual `workflow_dispatch` runs **never** create or modify a GitHub Release.

---

## Creating a New Official Release

1. Update the version to the new Semantic Version `X.Y.Z` (e.g., `0.4.0`) in:
   - `parto/__init__.py` (`__version__ = "X.Y.Z"` and docstring `Version: X.Y.Z`) — **authoritative source**
   - `pyproject.toml` (`[project].version = "X.Y.Z"`)
   - `package.json` (`"version": "X.Y.Z"`)
   - `CHANGELOG.md` (add `## [X.Y.Z] - YYYY-MM-DD` above the previous release)
   - `index.html` (static `.badge` label) and `README.md` (version badge) — `server.py` injects `parto.__version__` dynamically at runtime, while `validate_version.py` warns on badge drift and `--strict-docs` enforces exact matches.
   - No manual edits to `tests/unit/test_version_consistency.py` or reusable packaging scripts/workflows are required for `0.4.0`, `1.0.0`, or any future `MAJOR.MINOR.PATCH` release.
2. Verify everything locally:
   ```bash
   python3 packaging/scripts/validate_version.py --tag vX.Y.Z --strict-docs
   python3 -m unittest discover -s tests/packaging -v
   QT_QPA_PLATFORM=offscreen pytest -v
   ```
3. Commit, tag, and push using the **`v{VERSION}`** convention:
   ```bash
   git add parto/__init__.py pyproject.toml package.json CHANGELOG.md index.html README.md
   git commit -m "release: vX.Y.Z"
   git tag -a vX.Y.Z -m "Parto vX.Y.Z"
   git push origin main
   git push origin vX.Y.Z
   ```

### Git Tag Conventions & Artifact Upload

- Tags **must** match `v{MAJOR}.{MINOR}.{PATCH}` (for example `v0.4.0`, `v1.0.0`).
- If the tag disagrees with `parto/__init__.py`, `verify-and-test` fails immediately before building.
- Once both platform builds succeed, `publish-release` downloads both intermediate artifacts, verifies their `.sha256` digests, creates a combined `SHA256SUMS.txt`, and publishes `Parto-Setup-{VERSION}-Windows-x64.exe`, `parto_{VERSION}_amd64.deb`, and `SHA256SUMS.txt` to the GitHub Release using `gh release` (with `GITHUB_TOKEN` scoped to `contents: write` exclusively in that job).

---

## Managing Dependencies & Resources

### Adding New Python Dependencies
1. Add the dependency to both `requirements.txt` and `pyproject.toml` (`[project].dependencies`).
2. If the package uses dynamic imports, data files, or bundled native libraries (like `babel` or `pillow_heif`), add `collect_data_files(...)` / `collect_all(...)` or explicit entries to `hiddenimports` in `packaging/pyinstaller/parto.spec`.
3. Add a lightweight runtime import/codec check to `_run_smoke_test()` in `main.py` if it is critical to startup or file I/O.

### Adding New Native System Dependencies (Linux)
1. Add the Debian runtime library package to `Depends:` in `packaging/linux/control` (use `pkg | pkgt64` alternatives where Ubuntu 24.04 applied the `time_t` rename).
2. Add the same package to the system-dependency installation step of `build-ubuntu` in `.github/workflows/build-release.yml` so `ldd` and install verification pass.

### Adding New Resources & Locales
- Place runtime assets (new locale directories `parto/resources/locales/<lang>/locale.json`, SVG icons, fonts, presets) anywhere under `parto/resources/`. `parto.spec` recursively collects **all** non-Python files under `parto/resources/` automatically.
- Access bundled files through `resource_path()` (in `main.py`) or `sys._MEIPASS` + `sys.executable` directory checks. Never write to the installation directory at runtime; store user data in `QStandardPaths.writableLocation(QStandardPaths.AppDataLocation)` or `~/.parto`.
- If you replace `logo.png` (keep at least `256x256` RGBA PNG), refresh the checked-in Windows icon fallback:
  ```bash
  python3 packaging/scripts/generate_icons.py --target windows
  ```

---

## Troubleshooting

### Qt Plugin Errors (e.g., `Could not find the Qt platform plugin "xcb"` or missing SVGs)
- **Linux XCB missing library:** Run `QT_DEBUG_PLUGINS=1 /usr/bin/parto` to inspect which `.so` failed to load. On Ubuntu 22.04/24.04 with PySide6 6.5+, the most common cause is a missing `libxcb-cursor0` or `libxkbcommon-x11-0` — install the `.deb` via `sudo apt-get install ./parto_*.deb` rather than `dpkg -i` alone so dependencies are resolved automatically.
- **Headless / SSH sessions:** Set `QT_QPA_PLATFORM=offscreen` when running smoke tests without X11/Wayland.
- **Conflicting host Qt environment:** `runtime_hook_qt.py` overrides any host-exported `QT_PLUGIN_PATH` or `QT_QPA_PLATFORM_PLUGIN_PATH` pointing outside the frozen bundle so system Qt installations (e.g., KDE/Conda) cannot inject incompatible plugins. Set `PARTO_KEEP_QT_PLUGIN_PATH=1` only when intentionally debugging with external plugins.
- **Missing spinbox arrows or dock close icons:** Parto renders theme SVGs via QSS `url("...")`. Ensure `PySide6.QtSvg` remains in `hiddenimports` in `parto.spec` and `imageformats/libqsvg.so` (`qsvg.dll`) is present in `_internal/PySide6/.../plugins/`.

### Missing Resources After Freezing
- Verify the file lives under `parto/resources/` (or is listed in `_collect_parto_resources()` in `parto.spec`).
- Inspect the generated bundle with `python3 packaging/scripts/validate_package.py --mode dist --platform linux --path dist/parto` (or `--platform windows --path dist/Parto`).
- On Windows paths containing spaces (such as `C:\Program Files\Parto`), always quote `url("...")` values inside Qt stylesheets (`parto/themes/palettes.py` does this automatically).

---

## Known Operating System Limitations

- **Code signing:** Windows executables and `.deb` repositories are currently unsigned. Windows SmartScreen may display an "Unknown publisher" warning until an EV/OV code-signing certificate is configured in GitHub Secrets.
- **Windows installer wizard language:** Inno Setup 6 does not ship an official Persian (`Farsi.isl`) translation by default, so the installer wizard is currently in English while the installed Parto application itself ships with full English (LTR) and Persian (RTL) runtime localization.
- **Optional `keyring` backend:** `keyring` is optional in `requirements.txt` and is not bundled by default; optional external AI API keys fall back cleanly to the isolated `0o600` file `~/.parto/credentials.json`.
- **Architecture:** Current packages target `x86_64` / `amd64` only (ARM64 Windows/Linux and macOS are out of scope).
- **File-association launch arguments:** `main.py` currently does not open an image path passed as a positional CLI argument, so `parto.desktop` omits `MimeType=` to remain strictly compliant with `desktop-file-validate`.
- **Persian typography on minimal Linux:** `parto` recommends `fonts-vazirmatn | fonts-noto-core`; on minimal Ubuntu installations without recommended packages, install a Persian-capable font (`sudo apt install fonts-noto-core`) for optimal Persian rendering.

---

## Verification Scope & Native Platform Requirements

Clearly distinguish **static/synthetic checks** from **real OS build and installation verification**:

- **Static & synthetic validation (runs on minimal Python 3.10+ Linux hosts without GUI packages):**
  - Version consistency and SemVer validation (`packaging/scripts/validate_version.py --strict-docs`).
  - Python AST/compilation checks, `bash -n` / `sh -n` syntax checks, workflow structure checks, and localization catalog parity.
  - `python3 -m unittest discover -s tests/packaging -v`, including synthetic `dpkg-deb` construction (when `dpkg-deb` is installed) and `umask 0077` permission checks.
- **Native build, runtime & installation validation (must run on target OS — automated by `.github/workflows/build-release.yml`):**
  - **Windows 10/11 x64 (`windows-latest`):** Real PyInstaller freeze, `Parto.exe` and installer PE `VersionInfo` checks, Inno Setup 6 compilation, `run_smoke_test.py` (verifying `MainWindow`, `qsvg`, Pillow, `pillow_heif`, Babel, and EN/FA locales), silent install into the default `C:\Program Files\Parto` (`/ALLUSERS`), post-install smoke test, and silent uninstall confirming `%USERPROFILE%\.parto` is preserved.
  - **Ubuntu 22.04 x64 (`ubuntu-22.04`):** Real PyInstaller freeze, `ldd` shared-library resolution (including `*.libs` and `pillow_heif`), `desktop-file-validate`, `dpkg-deb` archive creation, `sudo apt-get install ./parto_{VERSION}_amd64.deb`, `dpkg-query` version/architecture verification, offscreen `run_smoke_test.py` via `/usr/bin/parto`, and `sudo apt-get remove -y parto` confirming `~/.parto` is preserved.
