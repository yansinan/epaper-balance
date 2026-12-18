---
name: epaper-balance
description: Operate the Waveshare 2.13" e-Paper balance display (hardware driver, layout, systemd) on pi0wh.
version: 2.0.0
author: yansinan
license: MIT
metadata:
  hermes:
    tags: [epaper, eink, waveshare, pi-zero, systemd, quota]
    related_skills: [ai-balance-service, waveshare-epaper-hat]
---

# epaper-balance 项目技能

本仓库只负责 **e-Paper 驱动、渲染和获取 quota**（`epaper/` + `systemd/` + `scripts/deploy.sh`）。后端聚合/凭据/LiteLLM/容器全部在独立仓库 [`ai-balance-service`](https://github.com/yansinan/ai-balance-service)，不要在本仓库重新加入后端代码或 provider Key。

- 仓库：`git@github.com:yansinan/epaper-balance.git`（分支 `feat/epaper-only` 起为纯 EPaper）。
- 运行位置：pi0wh，`~dr@192.168.1.79`，部署目录 `/home/dr/epaper-balance`。
- 服务地址：`BALANCE_SERVICE_URL` 默认 `http://127.0.0.1:4120`，`display.py` 请求 `GET /quota` 后取 `providers` 字段。

## 架构

```
systemd timer (10min)
  → /home/dr/epaper-balance/epaper/display.py
      GET http://127.0.0.1:4120/quota
        → ai-balance-service (独立容器/仓库)
      → flatten providers → render_planes → UC8151 3-color → sleep
```

告警红色平面阈值沿用原 dsh-balance 渲染约定（金额 <5 元、百分比 ≤20% 红色；<1 元 / 0% 红色加粗）。

## 常用操作

```sh
# 本地预览（不刷屏）
python3 epaper/display.py --preview /tmp/preview.png
# 在 pi0wh 上立即刷一帧
ssh dr@192.168.1.79 'sudo systemctl start epaper-balance.service; journalctl -u epaper-balance.service -n 5 --no-pager'
# 只同步 EPaper 文件并装 timer（不碰 ai-balance-service）
./scripts/deploy.sh dr@192.168.1.79
```

测试刷屏前先 `systemctl stop epaper-balance.timer`，否则 10 分钟 tick 可能覆盖测试图。

## 面板与布局

- Waveshare 2.13" UC8151 212×104 三色旧版（`epd2in13b_V3`，BUSY 低有效）；全刷约 26–30s。
- 旧面板弱通道：RAM X 23..29、X 79、Y 88；竖屏 `GUTTER_X=(24,30)` 保持空白，`WEAK_ROW_Y=88` 放在 MM/SF 空隙。
- 默认 `EPD_LAYOUT=portrait`（104×212），横屏为 `landscape` + `EPD_ROTATE=180`。
- 驱动源码在 `epaper/waveshare_epd/`（MIT，vendored）。

## 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `BALANCE_SERVICE_URL` | `http://127.0.0.1:4120` | ai-balance-service 地址 |
| `EPD_VERSION` | `B_V3` | 面板驱动 |
| `EPD_LAYOUT` | `portrait` | `portrait` / `landscape` |
| `EPD_ROTATE` | 竖屏 0 / 横屏 180 | 0/90/180/270 |
| `EPD_CLEAR_EVERY` | `6` | 每 N 帧清底 |
| `EPD_FORCE_REFRESH_SECONDS` | `86400` | 强制刷新周期 |

## 部署边界

- `scripts/deploy.sh` 只 rsync `epaper/`、`systemd/`、README、skill 并安装 timer；不会部署/重启 ai-balance-service 容器，也不会写 provider 凭据。
- 后端服务排障去看 `ai-balance-service` 仓库及其 skill；本仓库不应出现 `balance-service/`、`compose.yaml`、`credentials.env`。
