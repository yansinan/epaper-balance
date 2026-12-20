#!/usr/bin/env python3
"""Fetch the provider balance snapshot and show it on the 2.13" e-Paper HAT.

Data source for balances: external snapshot service (ai-balance-service on
this machine, http://127.0.0.1:4120/api/balance/snapshot), configured through
BALANCE_SERVICE_URL. The HR row (serverhome Headroom new-input compression
ratio) is fetched directly by this script from HEADROOM_STATS_URL; this repo
owns the e-ink display and display-only metrics.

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
HEADROOM_STATS_URL = os.environ.get(
    "HEADROOM_STATS_URL", "https://litellm.tail2e6efb.ts.net/headroom/stats"
)
HEADROOM_TIMEOUT = int(os.environ.get("HEADROOM_TIMEOUT", "20"))
DEFAULT_VERSION = os.environ.get("EPD_VERSION", "B_V3")
# Landscape canvas is rotated 180 (board sits upside-down in its case);
# portrait canvas maps 1:1 to the native panel axes when the board stands upright.
ROTATE = os.environ.get("EPD_ROTATE", "0" if LAYOUT == "portrait" else "180")
# A full 3-colour refresh costs ~28 s of BUSY wait, so Clear() on every frame
# doubles the update time (~62 s → ~34 s without it). Clear every N frames
# instead (default N=6 → one Clear per six actual refreshes; skipped ticks do
# not count).
CLEAR_EVERY = max(1, int(os.environ.get("EPD_CLEAR_EVERY", "6") or "6"))
FETCH_TIMEOUT = 60
COUNTER_FILE = Path(os.path.expanduser("~/.cache/epaper-balance/frame-count"))
STATE_FILE = Path(os.path.expanduser("~/.cache/epaper-balance/last-frame.json"))
# Refresh even when nothing changed after this long (e-paper burn-in rule: at
# least once per 24h). Set EPD_FORCE_REFRESH_SECONDS=0 to refresh every tick.
FORCE_REFRESH_SECONDS = int(os.environ.get("EPD_FORCE_REFRESH_SECONDS", str(24 * 3600)))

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
        f"{base_url.rstrip('/')}/api/balance/snapshot",
        headers={"accept": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def fetch_headroom(url: str = HEADROOM_STATS_URL, timeout: int = HEADROOM_TIMEOUT) -> dict:
    """Fetch Headroom's /stats directly and keep only the displayed metric.

    This is a display-side metric (not a balance), so the e-paper repo owns it;
    ai-balance-service does not know about Headroom. Failure only makes the HR
    row show "—", never blocks the balance frame.
    """
    try:
        request = urllib.request.Request(url, headers={"accept": "application/json"})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = json.load(response)
        value = (body.get("tokens") or {}).get("new_input_savings_percent")
        if not isinstance(value, (int, float)):
            raise ValueError("tokens.new_input_savings_percent missing")
        return {"status": "ok", "newInputSavingsPercent": float(value)}
    except Exception as error:  # noqa: BLE001 - HR row degrades to "—"
        print(f"HEADROOM_WARN {type(error).__name__}: {error}", flush=True)
        return {"status": "failed", "reason": f"{type(error).__name__}: {error}"}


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


def _should_clear() -> bool:
    """True every CLEAR_EVERY-th frame (and on the very first frame)."""
    if CLEAR_EVERY <= 1:
        return True
    try:
        count = int(COUNTER_FILE.read_text().strip() or "0")
    except (OSError, ValueError):
        count = 0
    count += 1
    try:
        COUNTER_FILE.parent.mkdir(parents=True, exist_ok=True)
        COUNTER_FILE.write_text(str(count))
    except OSError:
        return True
    return count == 1 or count % CLEAR_EVERY == 0


def show(black: Image.Image, red: Image.Image | None, version: str) -> None:
    module, two_buffer = load_driver(version)
    black = _rotated(black)
    red = _rotated(red)
    epd = module.EPD()
    epd.init()
    do_clear = _should_clear()
    if two_buffer:
        if do_clear:
            epd.Clear()
        red_plane = red if red is not None else Image.new("1", black.size, 255)
        epd.display(epd.getbuffer(black), epd.getbuffer(red_plane))
    else:
        if do_clear:
            epd.Clear(0xFF)
        epd.display(epd.getbuffer(black))
    time.sleep(2)  # let the panel settle before deep sleep
    epd.sleep()


def _frame_key(snapshot: dict | None, error: str | None) -> str:
    """Everything the panel draws except the clock: rows + warning levels."""
    if error is not None:
        return json.dumps({"error": error, "layout": LAYOUT}, ensure_ascii=False)
    from render import RENDER_REVISION, rows_from_snapshot  # noqa: PLC0415
    rows = rows_from_snapshot(snapshot or {})
    return json.dumps({"rows": rows, "layout": LAYOUT, "rev": RENDER_REVISION}, ensure_ascii=False)


def _boot_id() -> str:
    """Current boot ID; a reboot means the panel state is not trustworthy."""
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        return ""


def _is_unchanged(key: str) -> bool:
    """True if the panel already shows this exact frame and it is fresh enough."""
    if FORCE_REFRESH_SECONDS <= 0 or os.environ.get("EPD_FORCE") == "1":
        return False
    try:
        state = json.loads(STATE_FILE.read_text())
    except (OSError, ValueError):
        return False
    if state.get("key") != key:
        return False
    # After a reboot the e-paper may have been cleared/partially written (e.g.
    # power lost mid-refresh) or the snapshot service may have been down at
    # boot; never trust the persisted key across boots.
    if state.get("boot") != _boot_id():
        return False
    age = time.time() - float(state.get("ts", 0))
    return age < FORCE_REFRESH_SECONDS


def _save_frame_key(key: str) -> None:
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        STATE_FILE.write_text(json.dumps({"key": key, "ts": time.time(), "boot": _boot_id()}))
    except OSError:
        pass


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", choices=sorted(DRIVERS), default=DEFAULT_VERSION)
    parser.add_argument("--once", action="store_true", help="draw one frame and exit (default)")
    parser.add_argument("--preview", metavar="OUT.png", help="write the rendered PNG and exit")
    parser.add_argument("--force", action="store_true", help="refresh even if the frame is unchanged")
    parser.add_argument("--loop", type=int, metavar="SECONDS", help="keep refreshing in this process")
    args = parser.parse_args()

    while True:
        started = time.time()
        error_message: str | None = None
        snapshot: dict | None = None
        try:
            snapshot = fetch_snapshot(SERVICE_URL)
            snapshot["headroom"] = fetch_headroom()
            black_plane, red_plane = render_planes(snapshot)
        except Exception as error:  # noqa: BLE001 - error frame beats a crash loop
            error_message = f"{type(error).__name__}: {error}"
            black_plane, red_plane = render_error_plane(error_message), None
            print(f"ERROR {error_message}", flush=True)

        if args.preview:
            to_preview(black_plane, red_plane).save(args.preview)
            print(f"wrote {args.preview}", flush=True)
            return 0

        key = _frame_key(snapshot, error_message)
        if not (args.force or os.environ.get("EPD_FORCE") == "1") and _is_unchanged(key):
            print(f"unchanged, skip display at {time.strftime('%Y-%m-%d %H:%M:%S')}", flush=True)
        else:
            show(black_plane, red_plane, args.version)
            _save_frame_key(key)
            print(f"updated at {time.strftime('%Y-%m-%d %H:%M:%S')}", flush=True)

        if args.loop is None:
            return 0
        remaining = args.loop - (time.time() - started)
        if remaining > 0:
            time.sleep(remaining)


if __name__ == "__main__":
    raise SystemExit(main())
