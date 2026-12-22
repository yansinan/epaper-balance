#!/usr/bin/env python3
"""Render a dsh-balance snapshot onto the Waveshare 2.13" e-Paper (UC8151 3-color).

Board: old Waveshare 2.13" e-Paper HAT (B) with a UC8151/IL0373-family
212x104 three-color panel (epd2in13b_V3 driver). Two bit-planes are produced:
normal text goes on the black plane, warning values go on the red plane using
dsh-balance's own thresholds (wallet < 5 CNY, percent <= 20%).

Layouts (env EPD_LAYOUT):
  portrait   104x212, the default. The panel on this unit has 7 weak source
             channels at RAM X 23..29 (a horizontal band in landscape view),
             so the portrait layout keeps canvas columns x=24..29 empty as a
             fixed gutter between the label column (x 2..22) and the value
             column (x 31..102). RAM Y 88 (one weak gate row) is kept in the
             gap between the MM and SF blocks.
  landscape  212x104, the original layout (kept for reference / other panels).

Preview without touching the panel:
    python3 render.py snapshot.json preview.png
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

LAYOUT = os.environ.get("EPD_LAYOUT", "portrait").lower()
if LAYOUT not in ("portrait", "landscape"):
    LAYOUT = "portrait"
if LAYOUT == "portrait":
    WIDTH, HEIGHT = 104, 212
else:
    WIDTH, HEIGHT = 212, 104

# Weak channels measured on this panel (portrait canvas coordinates).
GUTTER_X = (24, 30)   # x 24..29: weak source channels, keep empty in portrait
WEAK_ROW_Y = 88       # weak gate row: keep in the block gap in portrait

FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT_REG = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"

SYMBOLS = {"CNY": "¥", "USD": "$"}

# landscape metrics
TITLE_FONT_SIZE = 11
ROW_FONT_SIZE = 13
ROW_STEP = 14
ROW_TOP = 16
LABEL_X = 3
VALUE_X = 32
RULE_Y = 14

# portrait metrics
P_MARGIN = 2
P_LABEL_X = 2      # left margin 2px; bold-11 MM (22px) spans x2..23, clear of gutter
P_VALUE_X = 31     # values start right of the gutter (x 24..29 empty)
P_TITLE_X = 30     # title lives in the right column; avoids the gutter too
P_TITLE_Y = 2
P_RULE_Y = 18
P_CLOCK_Y = 195
P_TITLE_SIZE = 10
RENDER_REVISION = "portrait-8"

# Portrait body region (between the rule at y=18 and the clock at y=195).
# Rows are laid out dynamically by _layout_portrait() to fit however many
# providers the upstream snapshot contains, split around the weak gate row
# y=88 so no glyph ever touches it.
P_ROWS_TOP = 22
P_ROWS_UP_BOTTOM = 86
P_ROWS_LOW_TOP = 91
P_ROWS_BOTTOM = 190

NORMAL, WARN, DANGER = 0, 1, 2
# Same thresholds as dsh-balance's client.js (MONEY_WARN/DANGER, PERCENT_WARN).
MONEY_WARN = 5.0
MONEY_DANGER = 1.0
PERCENT_WARN = 20.0
PREVIEW_RED = (190, 0, 0)


def _font(path: str, size: int):
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default()


def _money(amount, currency) -> str:
    try:
        value = float(amount)
    except (TypeError, ValueError):
        return "—"
    symbol = SYMBOLS.get(str(currency), f"{currency} ")
    return f"{symbol}{value:.2f}"


def _pct(value) -> str:
    if not isinstance(value, (int, float)):
        return "—"
    decimals = 1 if value < 10 else 0
    return f"{value:.{decimals}f}%"


def _percent_severity(value) -> int:
    if not isinstance(value, (int, float)):
        return NORMAL
    if value <= 0:
        return DANGER
    if value <= PERCENT_WARN:
        return WARN
    return NORMAL


def _money_severity(amount) -> int:
    try:
        value = float(amount)
    except (TypeError, ValueError):
        return NORMAL
    if value < MONEY_DANGER:
        return DANGER
    if value < MONEY_WARN:
        return WARN
    return NORMAL


PROVIDER_LABELS = {
    "deepseek": "DS",
    "minimax": "MM",
    "stepfun": "SF",
    "qwen": "QW",
    "free": "FR",
    "gemini": "GM",
}


def _label_for(provider_id: str) -> str:
    if provider_id in PROVIDER_LABELS:
        return PROVIDER_LABELS[provider_id]
    letters = "".join(ch for ch in str(provider_id) if ch.isalnum()).upper()
    return letters[:2] or "??"


def _failed_level(entry: dict) -> int:
    return DANGER if entry.get("status") == "failed" else NORMAL


def _provider_row(provider_id: str, entry: dict) -> tuple[str, int]:
    """Format one provider object from the snapshot into (value, severity)."""
    status = entry.get("status")

    if provider_id == "deepseek":
        if status == "ok" and entry.get("wallets"):
            wallet = entry["wallets"][0]
            return (
                _money(wallet.get("total"), wallet.get("currency", "CNY")),
                _money_severity(wallet.get("total")),
            )
        return "—", _failed_level(entry)

    if provider_id == "minimax":
        if status == "ok":
            if entry.get("kind") == "balance":
                return _money(entry.get("available"), entry.get("currency", "USD")), _money_severity(entry.get("available"))
            if entry.get("models"):
                model = entry["models"][0]
                session = (model.get("session") or {}).get("remainingPercent")
                weekly = (model.get("weekly") or {}).get("remainingPercent")
                return (
                    f"5h {_pct(session)}  W {_pct(weekly)}",
                    max(_percent_severity(session), _percent_severity(weekly)),
                )
        return "—", _failed_level(entry)

    if provider_id == "qwen":
        if status == "ok":
            remaining = entry.get("remainingPercent")
            if isinstance(remaining, (int, float)):
                text = _pct(remaining)
                if entry.get("account") == "mintgreen":
                    text += " MG"
                return text, _percent_severity(remaining)
        return "—", _failed_level(entry)

    # stepfun, free and any other percentage-based provider
    if status == "ok":
        remaining = entry.get("remainingPercent")
        if isinstance(remaining, (int, float)):
            return _pct(remaining), _percent_severity(remaining)
        # generic monetary fallback
        for key in ("remaining", "available", "total"):
            value = entry.get(key)
            if isinstance(value, (int, float)):
                return _money(value, entry.get("currency", "CNY")), _money_severity(value)
        if entry.get("wallets"):
            wallet = entry["wallets"][0]
            return (
                _money(wallet.get("total"), wallet.get("currency", "CNY")),
                _money_severity(wallet.get("total")),
            )
        if entry.get("models"):
            model = entry["models"][0]
            session = (model.get("session") or {}).get("remainingPercent")
            weekly = (model.get("weekly") or {}).get("remainingPercent")
            if isinstance(session, (int, float)) or isinstance(weekly, (int, float)):
                return (
                    f"5h {_pct(session)}  W {_pct(weekly)}",
                    max(_percent_severity(session), _percent_severity(weekly)),
                )
        return "—", NORMAL
    return "—", _failed_level(entry)


def rows_from_snapshot(snapshot: dict) -> list[tuple[str, str, int]]:
    """Derive one (label, value, severity) row per upstream provider, in the
    order the snapshot supplies them, then append the local HR metric row."""
    rows: list[tuple[str, str, int]] = []
    for provider_id, entry in snapshot.items():
        if provider_id in ("fetchedAt", "headroom"):
            continue
        if not isinstance(entry, dict):
            continue
        value, level = _provider_row(provider_id, entry)
        rows.append((_label_for(provider_id), value, level))

    # Headroom new-input compression ratio on serverhome (injected by display.py;
    # fall back to savingsPercent only if the new-input field is absent).
    hr = snapshot.get("headroom") or {}
    hr_value = hr.get("newInputSavingsPercent")
    if not isinstance(hr_value, (int, float)):
        hr_value = hr.get("savingsPercent")
    if hr.get("status") == "ok" and isinstance(hr_value, (int, float)):
        hr_text = _pct(hr_value)
        hr_level = NORMAL
    else:
        hr_text = "—"
        hr_level = DANGER if hr.get("status") == "failed" else NORMAL
    rows.append(("HR", hr_text, hr_level))

    return rows


def _fetched_clock(snapshot: dict) -> str:
    raw = snapshot.get("fetchedAt")
    if isinstance(raw, str):
        try:
            return datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone().strftime("%H:%M")
        except ValueError:
            pass
    return datetime.now().strftime("%H:%M")


def _draw_text(black_draw, red_draw, xy, text, font, level, anchor=None) -> None:
    kwargs = {"anchor": anchor} if anchor else {}
    if level == NORMAL:
        black_draw.text(xy, text, font=font, fill=0, **kwargs)
    elif level == WARN:
        red_draw.text(xy, text, font=font, fill=0, **kwargs)
    else:
        red_draw.text(xy, text, font=font, fill=0, **kwargs)


PORTRAIT_SCALES = (
    # (label_size, value_size, two_line_size, min_gap)
    (11, 16, 13, 3),
    (10, 15, 12, 2),
    (10, 14, 12, 2),
    (9, 13, 11, 2),
    (9, 12, 10, 1),
    (8, 11, 9, 1),
    (8, 10, 9, 1),
    (7, 9, 8, 1),
)


def _text_height(font) -> int:
    try:
        bbox = font.getbbox("Ag")
        return max(1, bbox[3] - bbox[1])
    except Exception:  # noqa: BLE001 - fall back for bitmap fonts
        return 10


def _spread_positions(indices, heights, top, bottom, min_gap):
    if not indices:
        return {}
    total_h = sum(heights[i] for i in indices)
    gaps = len(indices) - 1
    region_h = bottom - top + 1
    if gaps > 0:
        gap = min(10.0, max(float(min_gap), (region_h - total_h) / gaps))
        block = total_h + gap * gaps
        cur = top + max(0.0, (region_h - block) / 2)
        positions = {}
        for i in indices:
            positions[i] = int(round(cur))
            cur += heights[i] + gap
        return positions
    return {indices[0]: int(round(top + max(0.0, (region_h - total_h) / 2)))}


def _layout_portrait(rows):
    """Pick fonts and y positions to fit any row count, keeping row 88 empty."""
    n = len(rows)
    if n == 0:
        return [], {}
    splits = list(range(1, n)) if n > 1 else [1]
    for label_size, value_size, small_size, min_gap in PORTRAIT_SCALES:
        label_font = _font(FONT_BOLD, label_size)
        value_font = _font(FONT_REG, value_size)
        small_font = _font(FONT_REG, small_size)
        label_h = _text_height(label_font)
        value_h = _text_height(value_font)
        small_h = _text_height(small_font)
        heights = [2 * small_h + 2 if "  " in value else max(value_h, label_h) for _, value, _ in rows]
        for k in splits:
            up_need = sum(heights[:k]) + min_gap * max(0, k - 1)
            low_need = sum(heights[k:]) + min_gap * max(0, n - k - 1)
            if up_need > P_ROWS_UP_BOTTOM - P_ROWS_TOP + 1 or low_need > P_ROWS_BOTTOM - P_ROWS_LOW_TOP + 1:
                continue
            positions = {}
            positions.update(_spread_positions(list(range(0, k)), heights, P_ROWS_TOP, P_ROWS_UP_BOTTOM, min_gap))
            positions.update(_spread_positions(list(range(k, n)), heights, P_ROWS_LOW_TOP, P_ROWS_BOTTOM, min_gap))
            return [(positions[i], heights[i]) for i in range(n)], {
                "label": label_font,
                "value": value_font,
                "small": small_font,
                "small_h": small_h,
            }
    # Extreme row count: compact fallback with the smallest fonts, clipped to region.
    label_font = _font(FONT_BOLD, 7)
    value_font = _font(FONT_REG, 9)
    small_font = _font(FONT_REG, 8)
    heights = [max(_text_height(value_font), _text_height(label_font)) for _ in rows]
    positions = []
    y = P_ROWS_TOP
    for i, h in enumerate(heights):
        if y + h > P_ROWS_UP_BOTTOM and y <= P_ROWS_UP_BOTTOM:
            y = P_ROWS_LOW_TOP
        positions.append((min(y, P_ROWS_BOTTOM - h), h))
        y += h + 1
    return positions, {"label": label_font, "value": value_font, "small": small_font, "small_h": _text_height(small_font)}


def _render_portrait(snapshot: dict) -> tuple[Image.Image, Image.Image]:
    black = Image.new("1", (WIDTH, HEIGHT), 255)
    red = Image.new("1", (WIDTH, HEIGHT), 255)
    black_draw = ImageDraw.Draw(black)
    red_draw = ImageDraw.Draw(red)

    title_font = _font(FONT_BOLD, P_TITLE_SIZE)

    # Title centred on the full 104px canvas (bold 10 "LiteLLM" is 44px wide →
    # x 30..74, which stays clear of the x24..29 weak gutter).
    black_draw.text((WIDTH // 2, P_TITLE_Y), "LiteLLM", font=title_font, fill=0, anchor="ma")
    # Rule spans the whole width; the weak gutter leaves a natural 6px gap.
    black_draw.line([(P_MARGIN, P_RULE_Y), (WIDTH - P_MARGIN, P_RULE_Y)], fill=0, width=1)
    clock_font = _font(FONT_REG, 10)
    black_draw.text((WIDTH - P_MARGIN, P_CLOCK_Y), _fetched_clock(snapshot), font=clock_font, fill=0, anchor="ra")

    rows = rows_from_snapshot(snapshot)
    layout, fonts = _layout_portrait(rows)
    if not fonts:
        return black, red
    label_font = fonts["label"]
    value_font = fonts["value"]
    small_font = fonts["small"]
    small_h = fonts["small_h"]

    for (label, value, level), (top, height) in zip(rows, layout):
        black_draw.text((P_LABEL_X, top + height / 2), label, font=label_font, fill=0, anchor="lm")
        if "  " in value:
            # two lines, e.g. MM: "5h 93%  W 80%"
            first, second = value.split("  ", 1)
            y1 = top + small_h / 2
            y2 = top + small_h + 2 + small_h / 2
            _draw_text(black_draw, red_draw, (P_VALUE_X, y1), first.strip(), small_font, level, anchor="lm")
            _draw_text(black_draw, red_draw, (P_VALUE_X, y2), second.strip(), small_font, level, anchor="lm")
        else:
            _draw_text(black_draw, red_draw, (P_VALUE_X, top + height / 2), value, value_font, level, anchor="lm")

    return black, red


def _render_landscape(snapshot: dict) -> tuple[Image.Image, Image.Image]:
    black = Image.new("1", (WIDTH, HEIGHT), 255)
    red = Image.new("1", (WIDTH, HEIGHT), 255)
    black_draw = ImageDraw.Draw(black)
    red_draw = ImageDraw.Draw(red)

    rows = rows_from_snapshot(snapshot)
    n = max(1, len(rows))
    if n <= 6:
        row_size, step = ROW_FONT_SIZE, ROW_STEP
    else:
        step = max(9, (HEIGHT - ROW_TOP - 2) // n)
        row_size = max(8, step - 1)
    title_font = _font(FONT_BOLD, TITLE_FONT_SIZE)
    label_font = _font(FONT_BOLD, row_size)
    value_font = _font(FONT_REG, row_size)

    black_draw.text((LABEL_X, 1), "LiteLLM Balance", font=title_font, fill=0)
    black_draw.text((WIDTH - 3, 1), _fetched_clock(snapshot), font=title_font, fill=0, anchor="ra")
    black_draw.line([(2, RULE_Y), (WIDTH - 3, RULE_Y)], fill=0, width=1)

    for index, (label, value, level) in enumerate(rows):
        y = ROW_TOP + index * step
        black_draw.text((LABEL_X, y), label, font=label_font, fill=0)
        text = value.replace("  ", " ")
        if level == NORMAL:
            black_draw.text((VALUE_X, y), text, font=value_font, fill=0)
        elif level == WARN:
            red_draw.text((VALUE_X, y), text, font=value_font, fill=0)
        else:
            red_draw.text((VALUE_X, y), text, font=label_font, fill=0)

    return black, red


def _mask_weak_channels(image: Image.Image) -> Image.Image:
    """Force this panel's weak channels to white so they are never driven dark.

    Measured on this unit: RAM X 24..29 (7 weak source columns) and X 79,
    RAM Y 88. On a white background those channels can leave a faint grey
    stripe; keeping every pixel there pure white (never asking the weak
    drivers to turn dark) avoids that artifact and the half-written glyphs.
    """
    if os.environ.get("EPD_MASK_WEAK", "1") == "0" or LAYOUT != "portrait":
        return image
    draw = ImageDraw.Draw(image)
    draw.rectangle([GUTTER_X[0], 0, GUTTER_X[1] - 1, image.height - 1], fill=255)
    draw.line([(79, 0), (79, image.height - 1)], fill=255)
    draw.line([(0, WEAK_ROW_Y), (image.width - 1, WEAK_ROW_Y)], fill=255)
    return image


def render_planes(snapshot: dict) -> tuple[Image.Image, Image.Image]:
    """Draw all provider rows in the snapshot (+ HR) as 1-bit planes."""
    if LAYOUT == "portrait":
        black, red = _render_portrait(snapshot)
        return _mask_weak_channels(black), _mask_weak_channels(red)
    return _render_landscape(snapshot)


def render_error_plane(message: str) -> Image.Image:
    """Black plane frame saying the balance snapshot service could not be reached."""
    black = Image.new("1", (WIDTH, HEIGHT), 255)
    draw = ImageDraw.Draw(black)
    title_font = _font(FONT_BOLD, P_TITLE_SIZE if LAYOUT == "portrait" else TITLE_FONT_SIZE)
    body_font = _font(FONT_REG, 11 if LAYOUT == "portrait" else 12)

    top = P_TITLE_Y if LAYOUT == "portrait" else 1
    rule_y = P_RULE_Y if LAYOUT == "portrait" else RULE_Y
    margin = P_MARGIN if LAYOUT == "portrait" else LABEL_X

    draw.text((margin, top), "LiteLLM" if LAYOUT == "portrait" else "LiteLLM Balance", font=title_font, fill=0)
    draw.text((WIDTH - margin, top), datetime.now().strftime("%H:%M"), font=title_font, fill=0, anchor="ra")
    draw.line([(margin, rule_y), (WIDTH - margin, rule_y)], fill=0, width=1)

    y = rule_y + 12
    max_width = WIDTH - 2 * margin
    for line in ["snapshot service", "unreachable"] + message.splitlines()[:2]:
        words = line.split()
        current = ""
        wrapped = [] if words else [line]
        for word in words:
            candidate = f"{current} {word}".strip()
            if draw.textlength(candidate, font=body_font) <= max_width:
                current = candidate
            else:
                wrapped.append(current)
                current = word
        if current:
            wrapped.append(current)
        for piece in wrapped:
            if draw.textlength(piece, font=body_font) > max_width:
                piece = piece[: max(1, len(piece) // 2)]
            draw.text((margin, y), piece, font=body_font, fill=0)
            y += 15
            if y > HEIGHT - 14:
                break
        if y > HEIGHT - 14:
            break
    return black


def to_preview(black: Image.Image, red: Image.Image | None = None) -> Image.Image:
    """RGB composite for human inspection (red plane painted dark red)."""
    size = black.size
    rgb = Image.new("RGB", size, (255, 255, 255))

    def mask_of(plane: Image.Image) -> Image.Image:
        return plane.convert("L").point(lambda value: 255 if value < 128 else 0)

    if red is not None:
        rgb.paste(PREVIEW_RED, (0, 0), mask_of(red))
    rgb.paste((0, 0, 0), (0, 0), mask_of(black))
    return rgb


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        raise SystemExit(2)
    snapshot_path, out_path = Path(sys.argv[1]), Path(sys.argv[2])
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    black_plane, red_plane = render_planes(snapshot)
    to_preview(black_plane, red_plane).save(out_path)
    print(f"wrote {out_path} ({LAYOUT} {black_plane.size})")
