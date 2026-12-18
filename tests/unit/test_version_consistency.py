# tests/unit/test_version_consistency.py
"""
Unit Tests — Version Consistency & Maintainer Attribution Audit
Author & Maintainer: Ali Kamrani (علی کامرانی)

Enforces:
1. Single source of truth: `parto.__version__` (strict SemVer MAJOR.MINOR.PATCH).
2. No hardcoded release-line restrictions (0.4.0, 1.0.0, and all future versions work).
3. All runtime components derive from `parto.__version__`.
4. Packaging configuration (pyproject.toml, package.json) matches `parto.__version__`.
5. CHANGELOG latest release entry matches `parto.__version__`.
6. Attribution identifies Ali Kamrani (علی کامرانی) as Author & Maintainer.
"""

import json
import os
import re
import sys
import tempfile
from pathlib import Path

from parto import __version__, __author__

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "../.."))
SCRIPTS_DIR = os.path.join(REPO_ROOT, "packaging", "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

# Strict Semantic Versioning 2.0.0 core (MAJOR.MINOR.PATCH, no leading zeros)
SEMVER_CORE_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")


def is_valid_semver(version: str) -> bool:
    """Return True if ``version`` is a valid MAJOR.MINOR.PATCH semantic version."""
    return isinstance(version, str) and SEMVER_CORE_RE.match(version) is not None


def _read_pyproject_project_version(pyproject_path: str) -> str:
    raw = Path(pyproject_path).read_bytes()
    if sys.version_info >= (3, 11):
        import tomllib
        data = tomllib.loads(raw.decode("utf-8"))
        version = data.get("project", {}).get("version")
        assert isinstance(version, str), "[project].version missing in pyproject.toml"
        return version.strip()

    in_project = False
    for line in raw.decode("utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            in_project = stripped == "[project]"
            continue
        if in_project:
            match = re.match(r'^version\s*=\s*"([^"]+)"', stripped)
            if match:
                return match.group(1).strip()
    raise AssertionError("[project].version not found in pyproject.toml")


def test_authoritative_version_format():
    """Verify parto.__version__ follows strict Semantic Versioning (MAJOR.MINOR.PATCH)."""
    assert is_valid_semver(__version__), (
        f"Version '{__version__}' is not valid semver (MAJOR.MINOR.PATCH without leading zeros)"
    )


def test_future_semantic_versions_accepted():
    """Regression: verify 0.4.0 and arbitrary future semantic versions are accepted."""
    import validate_version

    future_versions = ("0.4.0", "0.5.0", "0.6.0", "0.12.3", "1.0.0", "1.1.0", "2.0.0", "10.20.30")
    for ver in future_versions:
        assert is_valid_semver(ver), f"Expected future version '{ver}' to be accepted"

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "parto").mkdir()
        for ver in ("0.4.0", "1.0.0", "2.3.4"):
            (root / "parto" / "__init__.py").write_text(
                f'"""Version: {ver}\n"""\n__version__ = "{ver}"\n',
                encoding="utf-8",
            )
            (root / "pyproject.toml").write_text(
                f'[project]\nname = "parto"\nversion = "{ver}"\n',
                encoding="utf-8",
            )
            (root / "package.json").write_text(
                json.dumps({"name": "parto", "version": ver}),
                encoding="utf-8",
            )
            (root / "CHANGELOG.md").write_text(
                f"# Changelog\n\n## [Unreleased]\n\n## [{ver}] - 2027-01-01\n",
                encoding="utf-8",
            )
            report = validate_version.validate_repository_version(root, tag=f"v{ver}")
            assert report["valid"], f"Future release {ver} was rejected: {report['errors']}"
            assert report["artifacts"]["windows"] == f"Parto-Setup-{ver}-Windows-x64.exe"
            assert report["artifacts"]["linux"] == f"parto_{ver}_amd64.deb"


def test_invalid_semantic_versions_rejected():
    """Verify malformed semantic versions and leading zeros are rejected."""
    for bad in ("", "0.4", "v0.4.0", "0.4.0.0", "01.0.0", "0.04.0", "0.4.01", "0.4.0-rc.1", "abc"):
        assert not is_valid_semver(bad), f"Expected invalid version '{bad}' to be rejected"


def test_maintainer_attribution():
    """Verify maintainer attribution identifies Ali Kamrani (علی کامرانی)."""
    assert "Ali Kamrani" in __author__
    assert "علی کامرانی" in __author__


def test_parto_init_docstring_version_consistency():
    """Verify parto/__init__.py module docstring Version matches __version__."""
    init_path = os.path.join(REPO_ROOT, "parto", "__init__.py")
    source = Path(init_path).read_text(encoding="utf-8")
    match = re.search(r"^Version:\s*([0-9A-Za-z._-]+)\s*$", source, re.MULTILINE)
    assert match is not None, "Version: header missing from parto/__init__.py docstring"
    assert match.group(1) == __version__, (
        f"parto/__init__.py docstring Version ({match.group(1)}) != __version__ ({__version__})"
    )


def test_pyproject_toml_version_consistency():
    """Verify pyproject.toml [project].version matches parto.__version__."""
    pyproject_path = os.path.join(REPO_ROOT, "pyproject.toml")
    assert os.path.exists(pyproject_path), "pyproject.toml missing"
    assert _read_pyproject_project_version(pyproject_path) == __version__


def test_package_json_version_consistency():
    """Verify package.json matches parto.__version__."""
    package_json_path = os.path.join(REPO_ROOT, "package.json")
    if os.path.exists(package_json_path):
        with open(package_json_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        assert data.get("version") == __version__


def test_changelog_latest_release_matches_version():
    """Verify CHANGELOG.md top release header matches the current version."""
    changelog_path = os.path.join(REPO_ROOT, "CHANGELOG.md")
    assert os.path.exists(changelog_path), "CHANGELOG.md missing"

    with open(changelog_path, "r", encoding="utf-8") as f:
        content = f.read()

    # Find first release header: ## [X.Y.Z] (skips ## [Unreleased])
    match = re.search(r"^##\s*\[(\d+\.\d+\.\d+)\]", content, re.MULTILINE)
    assert match is not None, "No release header found in CHANGELOG.md"
    latest_changelog_ver = match.group(1)
    assert latest_changelog_ver == __version__, (
        f"CHANGELOG latest release [{latest_changelog_ver}] does not match "
        f"parto.__version__ ({__version__})"
    )


def test_server_py_reports_authoritative_version():
    """Verify server.py references the authoritative version and author dynamically."""
    server_path = os.path.join(REPO_ROOT, "server.py")
    with open(server_path, "r", encoding="utf-8") as f:
        code = f.read()

    assert "from parto import __version__" in code
    assert "from parto import" in code and "__author__" in code


def test_main_py_reports_authoritative_version():
    """Verify main.py configures QApplication version from parto.__version__."""
    main_path = os.path.join(REPO_ROOT, "main.py")
    with open(main_path, "r", encoding="utf-8") as f:
        code = f.read()

    assert "from parto import __version__" in code
    assert "app.setApplicationVersion(__version__)" in code


def test_about_dialog_reports_dynamic_version(qapp):
    """Verify AboutDialog displays the current version dynamically."""
    from parto.ui.dialogs.about import AboutDialog
    dlg = AboutDialog()
    title_labels = [w for w in dlg.findChildren(object) if hasattr(w, "text") and f"v{__version__}" in w.text()]
    assert len(title_labels) >= 1, f"AboutDialog does not display current version v{__version__}"
    dlg.close()
