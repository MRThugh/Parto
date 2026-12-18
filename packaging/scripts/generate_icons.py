#!/usr/bin/env python3
"""
Generate platform-native application icons from the original ``logo.png``.

Never modifies the source ``logo.png``. Supports:
- Windows multi-resolution ``.ico`` (16, 24, 32, 48, 64, 128, 256 px)
- Linux Freedesktop hicolor PNG icon tree (``{size}x{size}/apps/parto.png``)

Uses Pillow as the primary backend (always installed in Parto build environments)
with an automatic ImageMagick (``magick`` / ``convert``) fallback when Pillow is absent.
"""

from __future__ import annotations

import argparse
import shutil
import struct
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Tuple

ICON_SIZES: Tuple[int, ...] = (16, 24, 32, 48, 64, 128, 256)
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def default_repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _find_imagemagick() -> Optional[str]:
    for candidate in ("magick", "convert"):
        found = shutil.which(candidate)
        if found:
            return found
    return None


def _has_pillow() -> bool:
    try:
        from PIL import Image  # noqa: F401
        return True
    except ImportError:
        return False


def generate_windows_ico(source_logo: Path, output_ico: Path) -> str:
    """Generate a multi-resolution Windows ICO file from ``source_logo``."""
    output_ico.parent.mkdir(parents=True, exist_ok=True)
    if _has_pillow():
        from PIL import Image
        with Image.open(source_logo) as raw:
            rgba = raw.convert("RGBA")
            resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS")
            # Build resized RGBA frames so Windows picks exact crisp bitmaps at every DPI
            base = rgba.resize((256, 256), resample) if rgba.size != (256, 256) else rgba.copy()
            base.save(
                output_ico,
                format="ICO",
                sizes=[(sz, sz) for sz in ICON_SIZES],
            )
        return "pillow"

    magick = _find_imagemagick()
    if magick:
        size_arg = ",".join(str(sz) for sz in ICON_SIZES)
        cmd = [
            magick,
            str(source_logo),
            "-background",
            "none",
            "-define",
            f"icon:auto-resize={size_arg}",
            str(output_ico),
        ]
        subprocess.run(cmd, check=True)
        return Path(magick).name

    raise RuntimeError(
        "Cannot generate Windows .ico: neither Pillow nor ImageMagick (magick/convert) is installed."
    )


def generate_linux_hicolor(source_logo: Path, hicolor_root: Path) -> str:
    """Generate Freedesktop hicolor PNG icons under ``{hicolor_root}/{W}x{H}/apps/parto.png``."""
    if _has_pillow():
        from PIL import Image
        resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS")
        with Image.open(source_logo) as raw:
            rgba = raw.convert("RGBA")
            for sz in ICON_SIZES:
                dest = hicolor_root / f"{sz}x{sz}" / "apps" / "parto.png"
                dest.parent.mkdir(parents=True, exist_ok=True)
                if rgba.size == (sz, sz):
                    rgba.save(dest, format="PNG", optimize=True)
                else:
                    resized = rgba.resize((sz, sz), resample)
                    resized.save(dest, format="PNG", optimize=True)
        return "pillow"

    magick = _find_imagemagick()
    if magick:
        for sz in ICON_SIZES:
            dest = hicolor_root / f"{sz}x{sz}" / "apps" / "parto.png"
            dest.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                [
                    magick,
                    str(source_logo),
                    "-background",
                    "none",
                    "-resize",
                    f"{sz}x{sz}!",
                    f"PNG32:{dest}",
                ],
                check=True,
            )
        return Path(magick).name

    raise RuntimeError(
        "Cannot generate Linux hicolor icons: neither Pillow nor ImageMagick is installed."
    )


def inspect_ico(ico_path: Path) -> List[int]:
    """Validate an ICO header and return the list of embedded square icon widths."""
    data = ico_path.read_bytes()
    if len(data) < 6:
        raise ValueError(f"ICO file is too small ({len(data)} bytes): {ico_path}")
    reserved, icon_type, count = struct.unpack_from("<HHH", data, 0)
    if reserved != 0 or icon_type != 1:
        raise ValueError(f"Invalid ICO header in {ico_path}: reserved={reserved}, type={icon_type}")
    if count == 0 or len(data) < 6 + count * 16:
        raise ValueError(f"Truncated ICO directory in {ico_path}: count={count}")

    widths: List[int] = []
    for idx in range(count):
        width_byte, height_byte, _, _, _, _, size_bytes, offset = struct.unpack_from(
            "<BBBBHHII", data, 6 + idx * 16
        )
        width = 256 if width_byte == 0 else width_byte
        height = 256 if height_byte == 0 else height_byte
        if width != height:
            raise ValueError(f"Non-square icon entry {width}x{height} in {ico_path}")
        if offset + size_bytes > len(data):
            raise ValueError(f"ICO entry {idx} exceeds file bounds in {ico_path}")
        widths.append(width)
    return sorted(widths)


def inspect_png_size(png_path: Path) -> Tuple[int, int]:
    """Validate PNG signature and return ``(width, height)`` from IHDR."""
    data = png_path.read_bytes()
    if len(data) < 24 or data[:8] != PNG_SIGNATURE or data[12:16] != b"IHDR":
        raise ValueError(f"Invalid PNG file: {png_path}")
    width, height = struct.unpack_from(">II", data, 16)
    return width, height


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Generate Parto icons from logo.png.")
    parser.add_argument(
        "--source",
        type=Path,
        default=default_repo_root() / "logo.png",
        help="Path to source logo.png (read-only).",
    )
    parser.add_argument(
        "--target",
        choices=("windows", "linux", "all"),
        required=True,
        help="Target platform icon set to generate.",
    )
    parser.add_argument(
        "--windows-out",
        type=Path,
        default=default_repo_root() / "packaging" / "windows" / "parto.ico",
        help="Destination path for Windows .ico.",
    )
    parser.add_argument(
        "--linux-out",
        type=Path,
        default=default_repo_root() / "build" / "icons" / "hicolor",
        help="Destination root directory for Linux hicolor PNG tree.",
    )
    args = parser.parse_args(argv)

    source_logo = args.source.resolve()
    if not source_logo.is_file():
        print(f"ERROR: Source logo not found: {source_logo}", file=sys.stderr)
        return 1

    try:
        src_w, src_h = inspect_png_size(source_logo)
        if src_w < 256 or src_h < 256:
            print(
                f"WARNING: Source logo is {src_w}x{src_h}; at least 256x256 is recommended.",
                file=sys.stderr,
            )

        if args.target in ("windows", "all"):
            backend = generate_windows_ico(source_logo, args.windows_out)
            embedded = inspect_ico(args.windows_out)
            if sorted(ICON_SIZES) != embedded:
                raise RuntimeError(
                    f"Generated ICO sizes {embedded} do not match expected {list(ICON_SIZES)}"
                )
            print(f"Generated Windows ICO via {backend}: {args.windows_out} ({embedded})")

        if args.target in ("linux", "all"):
            backend = generate_linux_hicolor(source_logo, args.linux_out)
            for sz in ICON_SIZES:
                icon_file = args.linux_out / f"{sz}x{sz}" / "apps" / "parto.png"
                w, h = inspect_png_size(icon_file)
                if (w, h) != (sz, sz):
                    raise RuntimeError(f"Generated {icon_file} has size {w}x{h}, expected {sz}x{sz}")
            print(f"Generated Linux hicolor icons via {backend}: {args.linux_out}")
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
