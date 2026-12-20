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
P_LABEL_SIZE = 11
P_VALUE_SIZE = 16
P_MM_VALUE_SIZE = 13
P_ROW_TOPS = [23, 49, 93, 118, 143, 168]  # DS, MM | row 88 in gap | SF, QW, GM, HR
# Bump whenever the visual style changes (fonts, positions, masks) so the
# skip-if-unchanged logic in display.py knows the on-panel frame is stale.
RENDER_REVISION = "portrait-6"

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


def rows_from_snapshot(snapshot: dict) -> list[tuple[str, str, int]]:
    """One (label, value, severity) row per provider, mirroring dsh-balance."""
    rows: list[tuple[str, str, int]] = []

    # DeepSeek: account balance in CNY (wallets array)
    ds = snapshot.get("deepseek") or {}
    ds_text, ds_level = "—", NORMAL
    if ds.get("status") == "ok" and ds.get("wallets"):
        wallet = ds["wallets"][0]
        ds_text = _money(wallet.get("total"), wallet.get("currency", "CNY"))
        ds_level = _money_severity(wallet.get("total"))
    elif ds.get("status") == "failed":
        ds_level = DANGER
    rows.append(("DS", ds_text, ds_level))

    # MiniMax: 5h + weekly Token Plan windows, or a pay-as-you-go balance
    mm = snapshot.get("minimax") or {}
    mm_text, mm_level = "—", NORMAL
    if mm.get("status") == "ok":
        if mm.get("kind") == "balance":
            mm_text = _money(mm.get("available"), mm.get("currency", "USD"))
        elif mm.get("models"):
            model = mm["models"][0]
            session = (model.get("session") or {}).get("remainingPercent")
            weekly = (model.get("weekly") or {}).get("remainingPercent")
            mm_text = f"5h {_pct(session)}  W {_pct(weekly)}"
            mm_level = max(_percent_severity(session), _percent_severity(weekly))
    elif mm.get("status") == "failed":
        mm_level = DANGER
    rows.append(("MM", mm_text, mm_level))

    # StepFun: subscription credits remaining
    sf = snapshot.get("stepfun") or {}
    if sf.get("status") == "ok":
        sf_text = _pct(sf.get("remainingPercent"))
        sf_level = _percent_severity(sf.get("remainingPercent"))
    else:
        sf_text = "—"
        sf_level = DANGER if sf.get("status") == "failed" else NORMAL
    rows.append(("SF", sf_text, sf_level))

    # Qwen: Token Plan windows (min of 5h/week/month); mark the Mintgreen account
    qw = snapshot.get("qwen") or {}
    if qw.get("status") == "ok":
        qw_text = _pct(qw.get("remainingPercent"))
        qw_level = _percent_severity(qw.get("remainingPercent"))
        if qw.get("account") == "mintgreen":
            qw_text += " MG"
    else:
        qw_text = "—"
        qw_level = DANGER if qw.get("status") == "failed" else NORMAL
    rows.append(("QW", qw_text, qw_level))

    # Gemini: month budget remaining (no provider balance endpoint exists)
    gm = snapshot.get("gemini") or {}
    if gm.get("status") == "ok":
        gm_text = _money(gm.get("remaining"), gm.get("currency", "CNY"))
        gm_level = _money_severity(gm.get("remaining"))
    else:
        gm_text = "—"
        gm_level = DANGER if gm.get("status") == "failed" else NORMAL
    rows.append(("GM", gm_text, gm_level))

    # Headroom new-input compression ratio on serverhome (newInputSavingsPercent);
    # fall back to the overall savingsPercent only if the new-input field is absent.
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


def _draw_text(black_draw, red_draw, xy, text, font, level) -> None:
    if level == NORMAL:
        black_draw.text(xy, text, font=font, fill=0)
    elif level == WARN:
        red_draw.text(xy, text, font=font, fill=0)
    else:
        red_draw.text(xy, text, font=font, fill=0)


def _render_portrait(snapshot: dict) -> tuple[Image.Image, Image.Image]:
    black = Image.new("1", (WIDTH, HEIGHT), 255)
    red = Image.new("1", (WIDTH, HEIGHT), 255)
    black_draw = ImageDraw.Draw(black)
    red_draw = ImageDraw.Draw(red)

    title_font = _font(FONT_BOLD, P_TITLE_SIZE)
    label_font = _font(FONT_BOLD, P_LABEL_SIZE)
    value_font = _font(FONT_REG, P_VALUE_SIZE)
    mm_font = _font(FONT_REG, P_MM_VALUE_SIZE)

    # Title centred on the full 104px canvas (bold 10 "LiteLLM" is 44px wide →
    # x 30..74, which stays clear of the x24..29 weak gutter).
    black_draw.text((WIDTH // 2, P_TITLE_Y), "LiteLLM", font=title_font, fill=0, anchor="ma")
    # Rule spans the whole width; the weak gutter leaves a natural 6px gap.
    black_draw.line([(P_MARGIN, P_RULE_Y), (WIDTH - P_MARGIN, P_RULE_Y)], fill=0, width=1)
    clock_font = _font(FONT_REG, 10)
    black_draw.text((WIDTH - P_MARGIN, P_CLOCK_Y), _fetched_clock(snapshot), font=clock_font, fill=0, anchor="ra")

    for index, (label, value, level) in enumerate(rows_from_snapshot(snapshot)):
        top = P_ROW_TOPS[index]
        black_draw.text((P_LABEL_X, top + 6), label, font=label_font, fill=0)
        if label == "MM" and " " in value:
            # two windows: "5h 93%  W 80%" -> one window per line
            first, second = value.split("  ", 1) if "  " in value else value.rsplit(" ", 1)
            _draw_text(black_draw, red_draw, (P_VALUE_X, top + 1), first.strip(), mm_font, level)
            _draw_text(black_draw, red_draw, (P_VALUE_X, top + 16), second.strip(), mm_font, level)
        else:
            _draw_text(black_draw, red_draw, (P_VALUE_X, top + 1), value, value_font, level)

    return black, red


def _render_landscape(snapshot: dict) -> tuple[Image.Image, Image.Image]:
    black = Image.new("1", (WIDTH, HEIGHT), 255)
    red = Image.new("1", (WIDTH, HEIGHT), 255)
    black_draw = ImageDraw.Draw(black)
    red_draw = ImageDraw.Draw(red)

    title_font = _font(FONT_BOLD, TITLE_FONT_SIZE)
    label_font = _font(FONT_BOLD, ROW_FONT_SIZE)
    value_font = _font(FONT_REG, ROW_FONT_SIZE)

    black_draw.text((LABEL_X, 1), "LiteLLM Balance", font=title_font, fill=0)
    black_draw.text((WIDTH - 3, 1), _fetched_clock(snapshot), font=title_font, fill=0, anchor="ra")
    black_draw.line([(2, RULE_Y), (WIDTH - 3, RULE_Y)], fill=0, width=1)

    for index, (label, value, level) in enumerate(rows_from_snapshot(snapshot)):
        y = ROW_TOP + index * ROW_STEP
        black_draw.text((LABEL_X, y), label, font=label_font, fill=0)
        if level == NORMAL:
            black_draw.text((VALUE_X, y), value, font=value_font, fill=0)
        elif level == WARN:
            red_draw.text((VALUE_X, y), value, font=value_font, fill=0)
        else:
            red_draw.text((VALUE_X, y), value, font=label_font, fill=0)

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
    """Draw the 5-provider board as 1-bit (black plane, red plane) images."""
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
