#!/usr/bin/env python3
"""Fetch the normalized quota snapshot and show it on the 2.13" e-Paper HAT.

Data source: ai-balance-service on this machine (separate repo/container),
default http://127.0.0.1:4120/quota.

Run once (designed for a systemd timer):
    python3 display.py --once
Preview the PNG without touching the panel:
    python3 display.py --preview preview.png

Environment:
    BALANCE_SERVICE_URL   default http://127.0.0.1:4120
    EPD_VERSION           B_V3 (default: 212x104 UC8151 3-color, 2.13" HAT (B) old/V3),
                          D (212x104 UC8151 B/W), V3/V4 (250x122 SSD1680)
    EPD_ROTATE            180 (default; the board sits upside-down in its case) or 0
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from render import LAYOUT, render_planes, render_error_plane, to_preview  # noqa: E402

SERVICE_URL = os.environ.get("BALANCE_SERVICE_URL", "http://127.0.0.1:4120")
DEFAULT_VERSION = os.environ.get("EPD_VERSION", "B_V3")
# Landscape canvas is rotated 180 (board sits upside-down in its case);
# portrait canvas maps 1:1 to the native panel axes when the board stands upright.
ROTATE = os.environ.get("EPD_ROTATE", "0" if LAYOUT == "portrait" else "180")
FETCH_TIMEOUT = 60

# version -> (driver module, two-buffer display(black, red)?)
DRIVERS = {
    "B_V3": ("epd2in13b_V3", True),
    "D": ("epd2in13d", False),
    "V3": ("epd2in13_V3", False),
    "V4": ("epd2in13_V4", False),
}


def load_driver(version: str):
    module_name, two_buffer = DRIVERS[version.upper()]
    return importlib.import_module(f"waveshare_epd.{module_name}"), two_buffer


def fetch_snapshot(base_url: str, timeout: int = FETCH_TIMEOUT) -> dict:
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/quota",
        headers={"accept": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.load(response)
    providers = payload.get("providers") if isinstance(payload, dict) else None
    return providers if isinstance(providers, dict) else payload


_TRANSPOSE = {
    "0": None,
    "90": Image.Transpose.ROTATE_90,
    "180": Image.Transpose.ROTATE_180,
    "270": Image.Transpose.ROTATE_270,
}


def _rotated(plane: Image.Image | None) -> Image.Image | None:
    if plane is None:
        return plane
    transpose = _TRANSPOSE.get(ROTATE)
    if transpose is None:
        return plane
    return plane.transpose(transpose)


def show(black: Image.Image, red: Image.Image | None, version: str) -> None:
    module, two_buffer = load_driver(version)
    black = _rotated(black)
    red = _rotated(red)
    epd = module.EPD()
    epd.init()
    # Clear first: the panel's previous image must be wiped before a full rewrite,
    # otherwise transitions can leave gray ghost bands.
    if two_buffer:
        epd.Clear()
        red_plane = red if red is not None else Image.new("1", black.size, 255)
        epd.display(epd.getbuffer(black), epd.getbuffer(red_plane))
    else:
        epd.Clear(0xFF)
        epd.display(epd.getbuffer(black))
    time.sleep(2)  # let the panel settle before deep sleep
    epd.sleep()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", choices=sorted(DRIVERS), default=DEFAULT_VERSION)
    parser.add_argument("--once", action="store_true", help="draw one frame and exit (default)")
    parser.add_argument("--preview", metavar="OUT.png", help="write the rendered PNG and exit")
    parser.add_argument("--loop", type=int, metavar="SECONDS", help="keep refreshing in this process")
    args = parser.parse_args()

    while True:
        started = time.time()
        try:
            snapshot = fetch_snapshot(SERVICE_URL)
            black_plane, red_plane = render_planes(snapshot)
        except Exception as error:  # noqa: BLE001 - error frame beats a crash loop
            message = f"{type(error).__name__}: {error}"
            black_plane, red_plane = render_error_plane(message), None
            print(f"ERROR {message}", flush=True)

        if args.preview:
            to_preview(black_plane, red_plane).save(args.preview)
            print(f"wrote {args.preview}", flush=True)
            return 0

        show(black_plane, red_plane, args.version)
        print(f"updated at {time.strftime('%Y-%m-%d %H:%M:%S')}", flush=True)

        if args.loop is None:
            return 0
        remaining = args.loop - (time.time() - started)
        if remaining > 0:
            time.sleep(remaining)


if __name__ == "__main__":
    raise SystemExit(main())
