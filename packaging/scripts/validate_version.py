#!/usr/bin/env python3
"""
Authoritative version reader and consistency validator for Parto releases.

Single source of truth: ``parto/__init__.py`` (``__version__``).
Verifies alignment with ``pyproject.toml``, ``package.json`` (if present),
``CHANGELOG.md`` (latest non-Unreleased release header), and an optional Git tag
(``v{VERSION}``). Uses Python 3.10+ standard library only.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
CHANGELOG_HEADER_RE = re.compile(r"^##\s*\[(\d+\.\d+\.\d+)\]", re.MULTILINE)
INDEX_BADGE_RE = re.compile(r'class="badge"[^>]*>\s*v(\d+\.\d+\.\d+)\b')
README_BADGE_RE = re.compile(r"img\.shields\.io/badge/version-(\d+\.\d+\.\d+)-")


def default_repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def read_init_version(repo_root: Path) -> Tuple[str, Optional[str]]:
    """Read ``__version__`` from ``parto/__init__.py`` via AST (no runtime import)."""
    init_path = repo_root / "parto" / "__init__.py"
    if not init_path.is_file():
        raise FileNotFoundError(f"Authoritative version file not found: {init_path}")

    source = init_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(init_path))
    version_value: Optional[str] = None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "__version__":
                    if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                        version_value = node.value.value.strip()
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and node.target.id == "__version__":
                if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                    version_value = node.value.value.strip()

    if not version_value:
        raise ValueError(f"Could not locate string __version__ assignment in {init_path}")

    doc_match = re.search(r"^Version:\s*([0-9A-Za-z._-]+)\s*$", source, re.MULTILINE)
    docstring_version = doc_match.group(1) if doc_match else None
    return version_value, docstring_version


def read_pyproject_version(repo_root: Path) -> str:
    """Read ``[project].version`` from ``pyproject.toml`` (stdlib-only on 3.10+)."""
    pyproject_path = repo_root / "pyproject.toml"
    if not pyproject_path.is_file():
        raise FileNotFoundError(f"pyproject.toml not found: {pyproject_path}")

    raw_bytes = pyproject_path.read_bytes()
    if sys.version_info >= (3, 11):
        import tomllib
        data = tomllib.loads(raw_bytes.decode("utf-8"))
        project = data.get("project")
        if not isinstance(project, dict) or not isinstance(project.get("version"), str):
            raise ValueError("[project].version missing or non-string in pyproject.toml")
        return project["version"].strip()

    # Python 3.10 fallback: locate version inside [project] section
    text = raw_bytes.decode("utf-8")
    in_project = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            in_project = stripped == "[project]"
            continue
        if in_project:
            match = re.match(r'^version\s*=\s*"([^"]+)"', stripped)
            if match:
                return match.group(1).strip()
    raise ValueError("[project].version not found in pyproject.toml")


def read_package_json_version(repo_root: Path) -> Optional[str]:
    pkg_path = repo_root / "package.json"
    if not pkg_path.is_file():
        return None
    data = json.loads(pkg_path.read_text(encoding="utf-8"))
    val = data.get("version")
    return str(val).strip() if val is not None else None


def read_changelog_version(repo_root: Path) -> Optional[str]:
    changelog_path = repo_root / "CHANGELOG.md"
    if not changelog_path.is_file():
        return None
    text = changelog_path.read_text(encoding="utf-8")
    match = CHANGELOG_HEADER_RE.search(text)
    return match.group(1) if match else None


def read_index_html_version(repo_root: Path) -> Optional[str]:
    index_path = repo_root / "index.html"
    if not index_path.is_file():
        return None
    text = index_path.read_text(encoding="utf-8")
    match = INDEX_BADGE_RE.search(text)
    return match.group(1) if match else None


def read_readme_badge_version(repo_root: Path) -> Optional[str]:
    readme_path = repo_root / "README.md"
    if not readme_path.is_file():
        return None
    text = readme_path.read_text(encoding="utf-8")
    match = README_BADGE_RE.search(text)
    return match.group(1) if match else None


def normalize_tag(raw_tag: str) -> str:
    tag = raw_tag.strip()
    if tag.startswith("refs/tags/"):
        tag = tag[len("refs/tags/"):]
    return tag


def parse_semver_tuple(version: str) -> Tuple[int, int, int]:
    match = SEMVER_RE.match(version)
    if not match:
        raise ValueError(
            f"Version '{version}' must follow strict Semantic Versioning (MAJOR.MINOR.PATCH)."
        )
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def artifact_names(version: str) -> Dict[str, str]:
    return {
        "windows_installer": f"Parto-Setup-{version}-Windows-x64.exe",
        "linux_deb": f"parto_{version}_amd64.deb",
        "tag": f"v{version}",
        "windows_version": f"{version}.0",
    }


def validate_repository_version(
    repo_root: Path,
    tag: Optional[str] = None,
    skip_changelog: bool = False,
    strict_docs: bool = False,
) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []

    version, docstring_version = read_init_version(repo_root)
    try:
        major, minor, patch = parse_semver_tuple(version)
    except ValueError as exc:
        errors.append(str(exc))
        major, minor, patch = 0, 0, 0

    if docstring_version and docstring_version != version:
        errors.append(
            f"parto/__init__.py docstring says 'Version: {docstring_version}', "
            f"which does not match __version__ ('{version}')."
        )

    pyproject_version: Optional[str] = None
    try:
        pyproject_version = read_pyproject_version(repo_root)
        if pyproject_version != version:
            errors.append(
                f"pyproject.toml version ({pyproject_version}) does not match "
                f"parto/__init__.py ({version})."
            )
    except Exception as exc:
        errors.append(f"Failed to validate pyproject.toml version: {exc}")

    package_json_version: Optional[str] = None
    try:
        package_json_version = read_package_json_version(repo_root)
        if package_json_version is not None and package_json_version != version:
            errors.append(
                f"package.json version ({package_json_version}) does not match "
                f"parto/__init__.py ({version})."
            )
    except Exception as exc:
        errors.append(f"Failed to validate package.json version: {exc}")

    changelog_version: Optional[str] = None
    if not skip_changelog:
        try:
            changelog_version = read_changelog_version(repo_root)
            if changelog_version is None:
                errors.append("CHANGELOG.md is missing or contains no '## [X.Y.Z]' release header.")
            elif changelog_version != version:
                errors.append(
                    f"CHANGELOG.md latest release [{changelog_version}] does not match "
                    f"parto/__init__.py ({version})."
                )
        except Exception as exc:
            errors.append(f"Failed to validate CHANGELOG.md version: {exc}")

    normalized_tag: Optional[str] = None
    if tag is not None and tag.strip() != "":
        normalized_tag = normalize_tag(tag)
        expected_tag = f"v{version}"
        if normalized_tag != expected_tag:
            errors.append(
                f"Git release tag '{normalized_tag}' does not match expected tag '{expected_tag}' "
                f"for parto.__version__ '{version}'."
            )

    index_version = read_index_html_version(repo_root)
    if index_version is not None and index_version != version:
        msg = (
            f"index.html static badge version (v{index_version}) does not match "
            f"parto/__init__.py ({version})."
        )
        (errors if strict_docs else warnings).append(msg)

    readme_version = read_readme_badge_version(repo_root)
    if readme_version is not None and readme_version != version:
        msg = (
            f"README.md version badge ({readme_version}) does not match "
            f"parto/__init__.py ({version})."
        )
        (errors if strict_docs else warnings).append(msg)

    names = artifact_names(version)
    return {
        "valid": len(errors) == 0,
        "version": version,
        "semver_tuple": [major, minor, patch],
        "windows_version": names["windows_version"],
        "windows_version_tuple": [major, minor, patch, 0],
        "expected_tag": names["tag"],
        "provided_tag": normalized_tag,
        "artifacts": {
            "windows": names["windows_installer"],
            "linux": names["linux_deb"],
        },
        "sources": {
            "parto_init": version,
            "parto_init_docstring": docstring_version,
            "pyproject_toml": pyproject_version,
            "package_json": package_json_version,
            "changelog_md": changelog_version,
            "index_html_badge": index_version,
            "readme_badge": readme_version,
        },
        "warnings": warnings,
        "errors": errors,
    }


def write_github_output(output_path: Path, report: Dict[str, Any]) -> None:
    lines = [
        f"version={report['version']}",
        f"windows_version={report['windows_version']}",
        f"tag={report['expected_tag']}",
        f"windows_artifact={report['artifacts']['windows']}",
        f"linux_artifact={report['artifacts']['linux']}",
    ]
    with output_path.open("a", encoding="utf-8") as fh:
        for line in lines:
            fh.write(f"{line}\n")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read and validate Parto's authoritative application version."
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=default_repo_root(),
        help="Path to repository root (defaults to repository containing this script).",
    )
    parser.add_argument(
        "--tag",
        default=None,
        help="Optional Git release tag (or refs/tags/...) that must equal v{VERSION}.",
    )
    parser.add_argument(
        "--skip-changelog",
        action="store_true",
        help="Skip CHANGELOG.md latest release header verification (for dry-run builds only).",
    )
    parser.add_argument(
        "--strict-docs",
        action="store_true",
        help="Treat index.html and README.md version badge mismatches as hard errors.",
    )
    parser.add_argument(
        "--print",
        dest="print_version",
        action="store_true",
        help="Print only the validated version string to stdout.",
    )
    parser.add_argument(
        "--print-windows-version",
        action="store_true",
        help="Print only the 4-part Windows version (MAJOR.MINOR.PATCH.0) to stdout.",
    )
    parser.add_argument(
        "--json",
        dest="print_json",
        action="store_true",
        help="Print the full validation report as JSON.",
    )
    parser.add_argument(
        "--github-output",
        type=Path,
        default=None,
        help="Append resolved release outputs to the specified GitHub Actions output file.",
    )
    args = parser.parse_args(argv)

    try:
        report = validate_repository_version(
            repo_root=args.repo_root.resolve(),
            tag=args.tag,
            skip_changelog=args.skip_changelog,
            strict_docs=args.strict_docs,
        )
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.print_json:
        print(json.dumps(report, indent=2))
    elif not report["valid"]:
        for err in report["errors"]:
            print(f"ERROR: {err}", file=sys.stderr)
    elif args.print_version:
        print(report["version"])
    elif args.print_windows_version:
        print(report["windows_version"])
    else:
        print(f"OK: Parto version {report['version']} is consistent across repository metadata.")

    if not args.print_json:
        for warn in report["warnings"]:
            print(f"WARNING: {warn}", file=sys.stderr)

    if report["valid"] and args.github_output is not None:
        write_github_output(args.github_output, report)

    if not report["valid"]:
        if args.print_json:
            for err in report["errors"]:
                print(f"ERROR: {err}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
