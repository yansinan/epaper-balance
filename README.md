# epaper-balance

Waveshare 2.13" e-Paper dashboard for AI provider balances, running on pi0wh.

This repository is deliberately **e-Paper only**: hardware driver, layout/render,
systemd timer and the small quota-fetching client. The provider aggregation and
credential/service logic lives in the separate
[`ai-balance-service`](https://github.com/yansinan/ai-balance-service) repository.
No provider key, container, backend or `dsh-balance` code belongs here.

## Architecture

```
systemd epaper-balance.timer (every 10 min, pi0wh host)
  → epaper/display.py
      GET ${BALANCE_SERVICE_URL:-http://127.0.0.1:4120}/quota
        │  ai-balance-service runs on pi0wh:4120 (separate repo/container)
        │  and returns { schema, generatedAt, providers: {...} }
      → flatten providers → render_planes → UC8151 3-color refresh → deep sleep
```

`display.py` keeps `BALANCE_SERVICE_URL` configurable; the default targets the
local ai-balance-service compatibility service on pi0wh. It no longer talks to
LiteLLM or any provider directly, and this repo does not manage the backend
container.

## Display (portrait 104×212)

```
LiteLLM
──────────
DS   ¥9.90
MM   5h 14%
     W 82%
SF   1.2%
QW   95% MG
GM   —
          01:07
```

- DS = DeepSeek balance (CNY)
- MM = MiniMax Token Plan 5-hour / weekly remaining
- SF = StepFun subscription credits remaining
- QW = Qwen Token Plan remaining (`MG` = Mintgreen backup account)
- GM = Gemini monthly budget remaining (`—` when unavailable)
- `EPD_LAYOUT=landscape` switches back to 212×104 layout (`EPD_ROTATE=180` there only).

## Hardware and wiring

Waveshare 2.13inch e-Paper HAT — the back only says `2.13inch e-Paper HAT`
(no version); this unit is the UC8151 212×104 three-colour old version
(`epd2in13b_V3` driver). Full refresh takes about 26–30 s.

| e-Paper | Raspberry Pi BCM GPIO | 40-pin header |
|---|---|---|
| VCC | 3.3V | 1 |
| GND | GND | 6 |
| DIN | GPIO10 (MOSI) | 19 |
| CLK | GPIO11 (SCLK) | 23 |
| CS | GPIO8 (CE0) | 24 |
| DC | GPIO25 | 22 |
| RST | GPIO17 | 11 |
| BUSY | GPIO24 | 18 |

- SPI: `dtparam=spi=on` in `/boot/firmware/config.txt`.
- Packages: `python3-pil`, `python3-spidev`, `python3-gpiozero`, `fonts-dejavu-core`; user `dr` in `spi`/`gpio`.
- Deps: `epd2in13b_V3` is the default; `EPD_VERSION=D` / `V3` / `V4` are supported.
- Panel weak channels on this unit (physically fixed, not a rendering bug): RAM X 23..29, RAM X 79, RAM Y 88. Portrait layout keeps `GUTTER_X=(24,30)` empty and places `WEAK_ROW_Y=88` in the gap between the MM and SF blocks. Do not "fix" these; layout around them.

## Env / CLI

| Variable | Default | Meaning |
|---|---|---|
| `BALANCE_SERVICE_URL` | `http://127.0.0.1:4120` | ai-balance-service base URL |
| `EPD_VERSION` | `B_V3` | panel driver |
| `EPD_LAYOUT` | `portrait` | `portrait` or `landscape` |
| `EPD_ROTATE` | portrait `0`, landscape `180` | rotation before refresh |
| `EPD_CLEAR_EVERY` | `6` | clear every N frames |
| `EPD_FORCE_REFRESH_SECONDS` | `86400` | refresh even if unchanged |

```sh
# Preview without touching the panel
python3 epaper/display.py --preview /tmp/preview.png
# One refresh (systemd unit calls --once)
python3 epaper/display.py --once
```

## Deploy to pi0wh

`scripts/deploy.sh` only syncs the e-Paper files and installs the timer; it never
touches ai-balance-service or its container.

```sh
./scripts/deploy.sh                 # dr@192.168.1.79 -> /home/dr/epaper-balance
```

This repository is deployed as a plain directory on pi0wh (the frontend checkout
there is not required to be a git worktree); the service is deployed independently
from ai-balance-service.

## Files

- `epaper/display.py` — fetch `/quota`, flatten, render, panel refresh, systemd timer entry
- `epaper/render.py` — 104×212 portrait / 212×104 landscape renderer
- `epaper/waveshare_epd/` — vendored Waveshare drivers (MIT)
- `systemd/epaper-balance.service` + `.timer` — every 10 minutes
- `scripts/deploy.sh` — rsync epaper files + install timer
- `skills/epaper-balance/` — project skill for e-Paper operation
