#!/usr/bin/env bash
# Build Parto Debian package (parto_{VERSION}_amd64.deb) for Ubuntu 22.04+ x86_64.
#
# Steps:
#   1. Read & validate authoritative version from parto/__init__.py.
#   2. Build PyInstaller one-folder bundle into dist/parto/ (unless --skip-pyinstaller).
#   3. Stage /opt/parto, /usr/bin/parto, desktop entry, hicolor icons, copyright, and DEBIAN/.
#   4. Compute Installed-Size and render DEBIAN/control from packaging/linux/control.
#   5. Build parto_{VERSION}_amd64.deb via dpkg-deb --root-owner-group -Zxz.
#   6. Generate SHA-256 checksum file and validate the package + run frozen smoke test.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

PYTHON_BIN="python3"
DIST_DIR=""
OUTPUT_DIR="${REPO_ROOT}/dist/release"
WORK_ROOT="${REPO_ROOT}/build"
EXPECTED_TAG=""
SKIP_PYINSTALLER=0
SKIP_CHANGELOG=0
SKIP_VALIDATION=0
SKIP_SMOKE_TEST=0
SKIP_LDD=0
CLEAN=0

usage() {
    cat <<'EOF'
Usage: packaging/linux/build_deb.sh [options]

Options:
  --python <bin>          Python executable (default: python3)
  --dist-dir <dir>        Existing PyInstaller one-folder dir (default: dist/parto)
  --output-dir <dir>      Output directory for .deb artifact (default: dist/release)
  --work-dir <dir>        Working/staging directory root (default: build)
  --tag <tag>             Expected Git release tag (must equal v{VERSION})
  --skip-pyinstaller      Reuse existing --dist-dir instead of running PyInstaller
  --skip-changelog        Skip CHANGELOG.md release header check (dry-run builds only)
  --skip-validation       Skip post-build validate_package.py check
  --skip-smoke-test       Skip non-interactive frozen smoke test
  --skip-ldd              Skip ldd shared-library checks during validation (unit tests only)
  --clean                 Remove previous build/pyinstaller, build/deb, and dist/parto dirs
  -h, --help              Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --python) PYTHON_BIN="$2"; shift 2 ;;
        --dist-dir) DIST_DIR="$2"; shift 2 ;;
        --output-dir) OUTPUT_DIR="$2"; shift 2 ;;
        --work-dir) WORK_ROOT="$2"; shift 2 ;;
        --tag) EXPECTED_TAG="$2"; shift 2 ;;
        --skip-pyinstaller) SKIP_PYINSTALLER=1; shift ;;
        --skip-changelog) SKIP_CHANGELOG=1; shift ;;
        --skip-validation) SKIP_VALIDATION=1; shift ;;
        --skip-smoke-test) SKIP_SMOKE_TEST=1; shift ;;
        --skip-ldd) SKIP_LDD=1; shift ;;
        --clean) CLEAN=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "ERROR: Unknown option: $1" >&2; usage >&2; exit 2 ;;
    esac
done

if ! command -v dpkg-deb >/dev/null 2>&1; then
    echo "ERROR: dpkg-deb is required to build .deb packages (install package 'dpkg')." >&2
    exit 1
fi

HOST_ARCH="$(uname -m)"
if [[ "${HOST_ARCH}" != "x86_64" ]]; then
    echo "WARNING: Host architecture is '${HOST_ARCH}', expected 'x86_64' for amd64 packaging." >&2
fi

cd "${REPO_ROOT}"

# Resolve relative paths to absolute paths
if [[ -z "${DIST_DIR}" ]]; then
    DIST_DIR="${REPO_ROOT}/dist/parto"
elif [[ "${DIST_DIR}" != /* ]]; then
    DIST_DIR="${REPO_ROOT}/${DIST_DIR}"
fi
if [[ "${OUTPUT_DIR}" != /* ]]; then
    OUTPUT_DIR="${REPO_ROOT}/${OUTPUT_DIR}"
fi

if [[ "${WORK_ROOT}" != /* ]]; then
    WORK_ROOT="${REPO_ROOT}/${WORK_ROOT}"
fi

# 1. Validate & retrieve authoritative version
VER_ARGS=("${REPO_ROOT}/packaging/scripts/validate_version.py" "--repo-root" "${REPO_ROOT}" "--print")
if [[ -n "${EXPECTED_TAG}" ]]; then
    VER_ARGS+=("--tag" "${EXPECTED_TAG}")
fi
if [[ "${SKIP_CHANGELOG}" -eq 1 ]]; then
    VER_ARGS+=("--skip-changelog")
fi
APP_VERSION="$("${PYTHON_BIN}" "${VER_ARGS[@]}")"
echo ">>> Building Parto v${APP_VERSION} Debian package (amd64)"

WORK_PYI="${WORK_ROOT}/pyinstaller"
STAGE_PARENT="${WORK_ROOT}/deb"
STAGE_DIR="${STAGE_PARENT}/parto_${APP_VERSION}_amd64"
DEB_NAME="parto_${APP_VERSION}_amd64.deb"
DEB_PATH="${OUTPUT_DIR}/${DEB_NAME}"

if [[ "${CLEAN}" -eq 1 ]]; then
    rm -rf "${WORK_PYI}" "${STAGE_PARENT}"
    if [[ "${SKIP_PYINSTALLER}" -eq 0 ]]; then
        rm -rf "${DIST_DIR}"
    fi
fi

# 2. Build PyInstaller one-folder bundle
if [[ "${SKIP_PYINSTALLER}" -eq 0 ]]; then
    echo ">>> Running PyInstaller..."
    "${PYTHON_BIN}" -m PyInstaller \
        --noconfirm \
        --clean \
        --distpath "${REPO_ROOT}/dist" \
        --workpath "${WORK_PYI}" \
        "${REPO_ROOT}/packaging/pyinstaller/parto.spec"
fi

if [[ ! -x "${DIST_DIR}/parto" ]]; then
    echo "ERROR: Expected executable '${DIST_DIR}/parto' not found or not executable." >&2
    exit 1
fi

# 3. Stage Debian package layout
rm -rf "${STAGE_DIR}"
mkdir -p \
    "${STAGE_DIR}/DEBIAN" \
    "${STAGE_DIR}/opt/parto" \
    "${STAGE_DIR}/usr/bin" \
    "${STAGE_DIR}/usr/share/applications" \
    "${STAGE_DIR}/usr/share/doc/parto" \
    "${STAGE_DIR}/usr/share/icons/hicolor" \
    "${OUTPUT_DIR}"

echo ">>> Copying PyInstaller bundle to /opt/parto..."
cp -a "${DIST_DIR}/." "${STAGE_DIR}/opt/parto/"

# Defensive cleanup of transient files if present
find "${STAGE_DIR}/opt/parto" -name "__pycache__" -type d -prune -exec rm -rf {} +
find "${STAGE_DIR}/opt/parto" -type f \( -name ".env" -o -name "*.log" -o -name "*.pyc" -o -name "*.pyo" \) -delete

# Launcher, desktop entry, maintainer scripts
install -m 0755 "${SCRIPT_DIR}/parto.sh" "${STAGE_DIR}/usr/bin/parto"
install -m 0644 "${SCRIPT_DIR}/parto.desktop" "${STAGE_DIR}/usr/share/applications/parto.desktop"
install -m 0755 "${SCRIPT_DIR}/postinst" "${STAGE_DIR}/DEBIAN/postinst"
install -m 0755 "${SCRIPT_DIR}/postrm" "${STAGE_DIR}/DEBIAN/postrm"

# Generate hicolor icons from logo.png without modifying logo.png
echo ">>> Generating Freedesktop hicolor icons..."
"${PYTHON_BIN}" "${REPO_ROOT}/packaging/scripts/generate_icons.py" \
    --target linux \
    --source "${REPO_ROOT}/logo.png" \
    --linux-out "${STAGE_DIR}/usr/share/icons/hicolor"

# Copyright file (Debian policy standard)
{
    echo "Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/"
    echo "Upstream-Name: Parto"
    echo "Upstream-Contact: Ali Kamrani <kamrani.exe@gmail.com>"
    echo "Source: https://github.com/MRThugh/Parto"
    echo ""
    echo "Files: *"
    echo "Copyright: Ali Kamrani"
    echo "License: MIT"
    sed 's/^$/./; s/^/ /' "${REPO_ROOT}/LICENSE"
} > "${STAGE_DIR}/usr/share/doc/parto/copyright"
chmod 0644 "${STAGE_DIR}/usr/share/doc/parto/copyright"

# Normalize directory, bundle, and icon permissions (safe under restrictive umasks such as 0077)
find "${STAGE_DIR}" -type d -exec chmod 0755 {} +
chmod -R a+rX "${STAGE_DIR}/opt/parto"
chmod 0755 "${STAGE_DIR}/opt/parto/parto"
find "${STAGE_DIR}/usr/share/icons" -type f -exec chmod 0644 {} +
chmod -R go-w "${STAGE_DIR}"

# 4. Compute Installed-Size (KiB, excluding DEBIAN/) and render control file
INSTALLED_SIZE="$(du -sk --exclude=DEBIAN "${STAGE_DIR}" | awk '{print $1}')"
if [[ -z "${INSTALLED_SIZE}" || "${INSTALLED_SIZE}" -le 0 ]]; then
    INSTALLED_SIZE=1
fi

"${PYTHON_BIN}" - "${SCRIPT_DIR}/control" "${STAGE_DIR}/DEBIAN/control" "${APP_VERSION}" "${INSTALLED_SIZE}" <<'PY'
import sys
from pathlib import Path

src, dst, version, size = sys.argv[1:5]
text = Path(src).read_text(encoding="utf-8")
text = text.replace("@VERSION@", version).replace("@INSTALLED_SIZE@", size)
if not text.endswith("\n"):
    text += "\n"
Path(dst).write_text(text, encoding="utf-8")
PY
chmod 0644 "${STAGE_DIR}/DEBIAN/control"

# 5. Build .deb archive with root:root ownership and xz compression (compatible across Ubuntu 22.04/24.04 & Debian 12)
echo ">>> Building ${DEB_PATH}..."
rm -f "${DEB_PATH}" "${DEB_PATH}.sha256"
dpkg-deb --build --root-owner-group -Zxz "${STAGE_DIR}" "${DEB_PATH}"

# 6. Generate SHA-256 checksum
(
    cd "${OUTPUT_DIR}"
    sha256sum "${DEB_NAME}" > "${DEB_NAME}.sha256"
)

# 7. Validate generated .deb
if [[ "${SKIP_VALIDATION}" -eq 0 ]]; then
    VAL_ARGS=(
        "${REPO_ROOT}/packaging/scripts/validate_package.py"
        "--mode" "deb"
        "--path" "${DEB_PATH}"
        "--expected-version" "${APP_VERSION}"
    )
    if [[ "${SKIP_LDD}" -eq 1 ]]; then
        VAL_ARGS+=("--skip-ldd")
    fi
    "${PYTHON_BIN}" "${VAL_ARGS[@]}"
fi

# 8. Run non-interactive frozen smoke test
if [[ "${SKIP_SMOKE_TEST}" -eq 0 ]]; then
    QT_QPA_PLATFORM=offscreen "${PYTHON_BIN}" "${REPO_ROOT}/packaging/scripts/run_smoke_test.py" \
        --executable "${DIST_DIR}/parto" \
        --expected-version "${APP_VERSION}" \
        --report-out "${STAGE_PARENT}/smoke_report_linux.json"
fi

echo "SUCCESS: Built ${DEB_PATH}"
cat "${DEB_PATH}.sha256"
