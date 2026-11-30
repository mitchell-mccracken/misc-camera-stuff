# Pakon B&W converter
The Pakon is tuned for color negative film, so B&W scans come out with a warm tint. This script strips the tint and saves true single-channel grayscale files, so you don't have to convert each one in Apple Photos.

## Setup (once)
```bash
cd pakon_bw_converter
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Use
```bash
.venv/bin/python pakon_bw.py ~/Pictures/scans/roll_042            # writes to roll_042/bw/
.venv/bin/python pakon_bw.py ~/Pictures/scans/roll_042 -o ~/Desktop/roll_042_bw
.venv/bin/python pakon_bw.py ~/Pictures/scans/roll_042 --auto-levels --format jpg
```

Originals are never touched. Existing outputs are skipped unless you pass `--overwrite`.

## Options
| Option | What it does |
| --- | --- |
| `-o`, `--output` | Output folder. Defaults to a `bw/` folder inside the input folder. |
| `--overwrite` | Replace files already in the output folder. Without it, existing outputs are skipped. Use it to redo a roll with different settings. Originals are never overwritten either way. |
| `--mode luminance` (default) | Weighted luminance computed in linear light. Keeps the brightness you see in the original. |
| `--mode green` | Uses only the green channel. Often the sharpest, least grainy channel on scanners. Worth trying. |
| `--mode average` | Plain average of R, G and B. |
| `--auto-levels` | Stretches contrast so the darkest and lightest pixels hit pure black and white. Off by default. |
| `--black-clip` / `--white-clip` | Percent of pixels clipped with `--auto-levels` (default 0.05 each). |
| `--format tif\|jpg\|png` | Output format. Defaults to the input's format. 16-bit TIFFs stay 16-bit. |
| `--quality` | JPEG quality (default 100, which matches the Pakon's own JPEGs and is effectively lossless). Use 95 for files about half the size with a very small loss. |
| `-j N` | Number of parallel workers (default: all cores). |
