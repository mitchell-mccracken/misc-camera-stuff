#!/usr/bin/env python3
"""Convert Pakon scans of black & white film to true neutral grayscale.

The Pakon is tuned for color negative film, so B&W scans come out with a warm
tint. This script throws away the tint (chroma) and keeps only the tonal
information, writing a real single-channel grayscale file.

Usage:
    python pakon_bw.py SCANS_DIR                 # writes to SCANS_DIR/bw/
    python pakon_bw.py SCANS_DIR -o out_dir
    python pakon_bw.py img1.tif img2.jpg -o out_dir
    python pakon_bw.py SCANS_DIR --mode green --auto-levels
"""

from __future__ import annotations

import argparse
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import tifffile
from PIL import Image

EXTENSIONS = {".tif", ".tiff", ".jpg", ".jpeg", ".png", ".bmp"}

# Rec. 709 / sRGB luminance weights (applied in linear light).
LUMA_WEIGHTS = (0.2126, 0.7152, 0.0722)


# --- sRGB transfer functions ------------------------------------------------

def srgb_to_linear(v: np.ndarray) -> np.ndarray:
    return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)


def linear_to_srgb(v: np.ndarray) -> np.ndarray:
    v = np.clip(v, 0.0, 1.0)
    return np.where(v <= 0.0031308, v * 12.92, 1.055 * np.power(v, 1 / 2.4) - 0.055)


# --- I/O ----------------------------------------------------------------------

def load_rgb(path: Path) -> tuple[np.ndarray, int, bytes | None]:
    """Return (float RGB array in 0..1, bit depth, exif bytes)."""
    if path.suffix.lower() in {".tif", ".tiff"}:
        arr = tifffile.imread(path)
        exif = None
    else:
        with Image.open(path) as im:
            exif = im.info.get("exif")
            arr = np.asarray(im.convert("RGB"))

    if arr.ndim == 2:  # already grayscale
        arr = np.stack([arr] * 3, axis=-1)
    arr = arr[..., :3]  # drop alpha if present

    if arr.dtype == np.uint16:
        return arr.astype(np.float64) / 65535.0, 16, exif
    if arr.dtype == np.uint8:
        return arr.astype(np.float64) / 255.0, 8, exif
    raise ValueError(f"Unsupported pixel type {arr.dtype}")


def save_gray(gray: np.ndarray, path: Path, bits: int, exif: bytes | None, quality: int) -> None:
    ext = path.suffix.lower()
    if ext in {".tif", ".tiff"}:
        if bits == 16:
            data = np.round(gray * 65535).astype(np.uint16)
        else:
            data = np.round(gray * 255).astype(np.uint8)
        tifffile.imwrite(path, data, photometric="minisblack", compression="zlib")
        return

    data = np.round(gray * 255).astype(np.uint8)
    img = Image.fromarray(data, mode="L")
    kwargs = {}
    if exif:
        kwargs["exif"] = exif
    if ext in {".jpg", ".jpeg"}:
        kwargs.update(quality=quality, subsampling=0)
    img.save(path, **kwargs)


# --- Conversion ---------------------------------------------------------------

def to_gray(rgb: np.ndarray, mode: str) -> np.ndarray:
    if mode == "luminance":
        # Proper luminance: linearize, weight, re-encode. Matches perceived
        # brightness of the original far better than a naive average.
        lin = srgb_to_linear(rgb)
        y = lin @ np.array(LUMA_WEIGHTS)
        return linear_to_srgb(y)
    if mode == "green":
        # Green channel only: usually the sharpest, least noisy channel on
        # scanners, and least affected by the color-negative orange-mask math.
        return rgb[..., 1]
    if mode == "average":
        return rgb.mean(axis=-1)
    raise ValueError(mode)


def auto_levels(gray: np.ndarray, low_pct: float, high_pct: float) -> np.ndarray:
    """Stretch so low_pct% of pixels clip to black and high_pct% to white."""
    lo, hi = np.percentile(gray, [low_pct, 100 - high_pct])
    if hi - lo < 1e-6:
        return gray
    return np.clip((gray - lo) / (hi - lo), 0.0, 1.0)


def convert_one(job: tuple) -> str:
    src, dst, mode, levels, low, high, out_format, quality = job
    rgb, bits, exif = load_rgb(src)
    gray = to_gray(rgb, mode)
    if levels:
        gray = auto_levels(gray, low, high)
    if out_format:
        dst = dst.with_suffix(out_format)
        if dst.suffix.lower() not in {".tif", ".tiff"}:
            bits = 8
    save_gray(gray, dst, bits, exif, quality)
    return f"{src.name} -> {dst}"


# --- CLI ----------------------------------------------------------------------

def collect_inputs(paths: list[Path]) -> list[Path]:
    files: list[Path] = []
    for p in paths:
        if p.is_dir():
            files.extend(sorted(f for f in p.iterdir() if f.suffix.lower() in EXTENSIONS))
        elif p.is_file():
            files.append(p)
        else:
            print(f"warning: {p} not found, skipping", file=sys.stderr)
    return files


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="+", type=Path, help="image files and/or folders of scans")
    ap.add_argument("-o", "--output", type=Path,
                    help="output folder (default: a 'bw' folder next to the inputs)")
    ap.add_argument("--mode", choices=["luminance", "green", "average"], default="luminance",
                    help="how to collapse RGB to gray (default: luminance)")
    ap.add_argument("--auto-levels", action="store_true",
                    help="stretch contrast so the darkest/lightest pixels hit black/white")
    ap.add_argument("--black-clip", type=float, default=0.05,
                    help="percent of pixels clipped to black with --auto-levels (default 0.05)")
    ap.add_argument("--white-clip", type=float, default=0.05,
                    help="percent of pixels clipped to white with --auto-levels (default 0.05)")
    ap.add_argument("--format", choices=["tif", "jpg", "png"],
                    help="output format (default: same as input)")
    ap.add_argument("--quality", type=int, default=100,
                    help="JPEG quality (default 100, matching the Pakon's own JPEGs)")
    ap.add_argument("--overwrite", action="store_true", help="replace existing output files")
    ap.add_argument("-j", "--jobs", type=int, default=None, help="parallel workers (default: all cores)")
    args = ap.parse_args()

    files = collect_inputs(args.inputs)
    if not files:
        print("No images found.", file=sys.stderr)
        return 1

    out_dir = args.output or (files[0].parent / "bw")
    out_dir.mkdir(parents=True, exist_ok=True)
    out_format = f".{args.format}" if args.format else None

    jobs = []
    for f in files:
        dst = out_dir / f.name
        if out_format:
            dst = dst.with_suffix(out_format)
        if dst.resolve() == f.resolve():
            print(f"skip {f.name}: output would overwrite the original", file=sys.stderr)
            continue
        if dst.exists() and not args.overwrite:
            print(f"skip {f.name}: {dst} exists (use --overwrite)")
            continue
        jobs.append((f, dst, args.mode, args.auto_levels, args.black_clip,
                     args.white_clip, out_format, args.quality))

    failures = 0
    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
        for job, result in zip(jobs, pool.map(_safe_convert, jobs)):
            if result.startswith("ERROR"):
                failures += 1
            print(result)

    print(f"\nDone: {len(jobs) - failures} converted, {failures} failed. Output: {out_dir}")
    return 1 if failures else 0


def _safe_convert(job: tuple) -> str:
    try:
        return convert_one(job)
    except Exception as e:  # keep the batch going
        return f"ERROR {job[0].name}: {e}"


if __name__ == "__main__":
    sys.exit(main())
