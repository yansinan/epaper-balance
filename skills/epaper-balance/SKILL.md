---
name: epaper-balance
description: Use when operating or changing the epaper-balance e-ink dashboard.
version: 1.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [epaper, eink, balance, litellm, pi-zero, systemd]
    related_skills: [waveshare-epaper-hat, litellm-gateway-ops]
---

# epaper-balance 项目技能

本仓库 `/home/dr/workspace-hermes/epaper-balance` 是一个**独立 git 仓库**（嵌套在 `workspace-hermes` 下，但自身有 `.git`，与 dsh-balance 仓库无文件混放；dsh-balance 只是外部依赖，部署时单独同步到 pi 的 `/home/dr/dsh-balance` 并只读挂载进容器）。远端 `origin = git@github.com:yansinan/epaper-balance.git`（main 分支）；commit/push 前须得到用户明确批准。本技能已通过 symlink `~/.hermes/skills/epaper-balance` → 仓库 `skills/epaper-balance/` 注册，直接改仓库里的 SKILL.md 即生效。

pi0wh 也在 tailnet 上（`100.66.66.79` / `pi0wh.tail2e6efb.ts.net`，Tailscale 1.106.6，按 pi0w 的官方 raspbian trixie 源安装）。

功能：pi0wh（Raspberry Pi Zero，192.168.1.79）上每 10 分钟读取 LiteLLM 各家账号余额，画到 Waveshare 2.13" 三色墨水屏（UC8151 212×104 老版 B HAT，`epd2in13b_V3` 驱动，黑+红双平面）。

## 架构（记住这个分工）

```
epaper-balance（此仓库，独立）
├─ balance-service/host-shim.mjs   最小 Node 宿主，挂 dsh-balance 的 /api/balance
├─ compose.yaml                    node:20-alpine 容器（arm/v6），端口 4120
├─ epaper/display.py               拉快照 → render → 刷屏（systemd timer 每 10min）
├─ epaper/render.py                PIL 渲染（默认竖屏 104×212，EPD_LAYOUT=landscape 可切横屏）
├─ epaper/waveshare_epd/           vendored 官方驱动
├─ systemd/epaper-balance.service  oneshot，带 SupplementaryGroups=gpio spi
├─ systemd/epaper-balance.timer    每 10 分钟
├─ scripts/deploy.sh               rsync 仓库 + dsh-balance 到 pi0wh，装 systemd
└─ skills/epaper-balance/          本技能
```

- 宿主 Python 独占 GPIO/SPI；容器只做 HTTP 取数。
- 数据源：pi0wh 上容器 `http://127.0.0.1:4120/api/balance/snapshot`（`?refresh=1` 跳缓存），上游为 LiteLLM 网关 `http://192.168.1.203/litellm/hermes`。
- 服务对局域网开放：`http://192.168.1.79:4120/healthz`。

## 常用操作

```sh
# 改完代码先做预览（不用刷屏）
rsync -a --delete epaper/ dr@192.168.1.79:/home/dr/epaper-balance/epaper/ --exclude waveshare_epd/__pycache__
ssh dr@192.168.1.79 'cd /home/dr/epaper-balance/epaper && python3 display.py --preview /tmp/p.png'
# 预览后把 png 取回本地放大看，或用 PIL 检查墨迹 bbox / 弱通道空白

# 立即刷一帧（走 systemd，确保 gpio 权限和 HOME/cwd 正确）
ssh dr@192.168.1.79 'sudo systemctl start epaper-balance.service; journalctl -u epaper-balance.service -n 5 --no-pager'

# 定时器
ssh dr@192.168.1.79 'systemctl status epaper-balance.timer; systemctl start epaper-balance.timer'
# 测试刷屏前务必 systemctl stop epaper-balance.timer，否则 10 分钟 tick 会覆盖测试图

# 完整部署（含 dsh-balance 同步、容器、systemd）
cd /home/dr/workspace-hermes/epaper-balance && ./scripts/deploy.sh
```

## 环境变量（display.py）

| 变量 | 默认 | 说明 |
|---|---|---|
| `EPD_VERSION` | `B_V3` | `B_V3`=UC8151 212×104 三色（BUSY 低有效）；`D`=同尺寸黑白；`V3/V4`=250×122 SSD1680 |
| `EPD_LAYOUT` | `portrait` | `portrait`=104×212 竖屏（设备立放）；`landscape`=212×104 横屏 |
| `EPD_ROTATE` | 竖屏 `0` / 横屏 `180` | 0/90/180/270，刷屏前对两平面做旋转 |
| `EPD_CLEAR_EVERY` | `6` | 每 N 次**实际刷屏**做一次 `Clear()`（第 1 次必清）；计数文件 `~/.cache/epaper-balance/frame-count`，`1`=每帧都清；跳过的帧不计数 |
| `EPD_MASK_WEAK` | `1` | 把弱通道 x24–29 / x79 / y88 在两平面强制写白（`0` 关闭） |
| `EPD_FORCE_REFRESH_SECONDS` | `86400` | 数值无变化时最多多久强制刷一次（墨水屏至少每日一刷）；`0`=每 tick 都刷 |
| `EPD_FORCE` | 未设 | `1` 等价于 `--force`，忽略“无变化跳过” |
| `BALANCE_SERVICE_URL` | `http://127.0.0.1:4120` | 快照服务地址 |

### 无变化跳过刷新（省屏闪）

- `display.py` 每次 tick 照常拉快照，用 `_frame_key()` 算指纹（`render.rows_from_snapshot()` 的 label/value/level + `LAYOUT` + `RENDER_REVISION`，不含时钟）。
- 与 `~/.cache/epaper-balance/last-frame.json` 相同且距上次实际刷新 < `EPD_FORCE_REFRESH_SECONDS` → 直接打印 `unchanged, skip display` 退出（实测 ~3.5s，不碰屏）；有变化才刷（~40s，跳过 Clear）。
- **改了任何视觉样式（字号/坐标/mask）必须把 `render.py` 的 `RENDER_REVISION` 加一**，否则指纹不变会永远跳过、屏幕停留在旧样式；`--force` 可临时强刷。
- 首帧或 state 文件缺失会正常刷新；`last-frame.json` 只在刷屏成功后写入。

## 面板物理缺陷与布局约束（不要“修好”它，绕开它）

这块旧 UC8151 面板（FPC `WFT0213CZ16`）有固定弱驱动通道（网格测试定位，2026-12-18）：

- **RAM X 23..29**：7 条源极列弱 → 横屏是一条 ~7px 横带；竖屏是 x=24..29 的竖带。
- **RAM X 79**：1 条源极列弱（横屏 y=24 线缺失；竖屏 x=79 竖线）。
- **RAM Y 88**：1 条栅极行弱（竖屏 y=88 横线）。

因此竖屏布局（`render.py` 常量）：
- `GUTTER_X=(24,30)`：x=24..29 必须保持空白（标签列 x≤23，数值从 x=31 起）。
- 左侧标签列：`P_LABEL_SIZE=11` 粗体、`P_LABEL_X=2`（墨迹 x3–22）；12px 的 `MM` 宽 24px 会占满 x0–23 并紧贴屏幕边缘被看漏，11px+右移 2px 才有左边距且仍不碰弱带。
- 标题：10px 粗体、anchor `ma` 画在 `(WIDTH//2, P_TITLE_Y)`（宽 44px → x30–74，左右各留 30px 真正居中，且不碰弱带）；分割线整宽 `(2,18)-(101,18)`，弱带自然断 6px。不要从 x=30 起画线（看起来像标题从中间起头）。
- `WEAK_ROW_Y=88`：落在 MM 与 SF 之间的空隙（`P_ROW_TOPS=[28,55,95,127,159]`）。
- 数值列宽 72px：16px 字 `93% MG` 占 67px 放得下；MM 两行用 13px。
- 改布局后必须程序化验证：`gutter 列墨迹 == 0`、`第 88 行墨迹 == 0`、ink bbox 在画布内。
- 该弱带在“全白相位”会逐渐消失、全刷结束仍留淡灰线 → 是弱驱动而非断线；实测连续 `Clear`×2 + `display`×2 与 mask 成纯白都不能消除它（最终帧线仍在），所以**不要**把它当可通过多刷/刷白修好的残影去反复重刷。用户接受它与文字轻微重叠（标签右移保证可读即可）。
- `_mask_weak_channels()` 把 x24–29、x79、y88 强制写成白色（黑白+红平面都做，`EPD_MASK_WEAK=0` 可关）：不向弱驱动列要黑，避免半驱动脏像素；代价是穿过 x79 的字少 1px 列（数值列如需完全避开需缩字号/重排）。
- 电压/寄存器排查结论：这块 8pin 模块**没有 MISO**，SPI 读寄存器（`0x81`/`0x82`/`0x00` 等）一律返回 0，不能读回当前 VCOM/默认值。UC8151D `0x82 VCOM_DC`：`-0.10V`（0x00）到 `-3.05V`（0x3F），每档 0.05V；社区结论是它主要在**寄存器 LUT 模式**下起作用，OTP 波形（本驱动 `0x00 0x0F`）下未必生效，且改了之后每次 `reset()` 就恢复——没有拍到对比确认前不要写进常态代码。

排查手法（详见全局技能 `waveshare-epaper-hat` 和其 `references/panel-defect-localization.md`）：
- 全黑帧：白带还在=死列，淡灰线=弱列；
- 网格图（白底+1px 边框+每 8px 横竖线）→ 用 PIL 数值剖面找缺线/暗带，别只看照片；
- 逻辑坐标换 RAM：横屏 `getbuffer` 把 canvas `(x,y)` 映到 RAM `X=y, Y=211−x`；竖屏 1:1；`EPD_ROTATE=180` 让逻辑行 r 落到 RAM X=103−r。

## 已知运维注意点

- 三色全刷波形本身无法压缩（约 28.6s），且**不支持局部刷新**（官方 `epd2in13b_V3` 只有全刷；Waveshare wiki 局部刷新只支持部分黑白屏；三色屏用自定义 LUT 有永久损伤风险，不要试）。实测 `init` 0.5s + `Clear` 28.3s + `display` 28.6s + `sleep` 4.1s：每帧 `Clear` 约 69s，跳过 `Clear` 每 6 次实际刷屏清一次后约 40s/帧。`TimeoutStartSec=120` 兜底 BUSY 卡死。
- systemd unit 必须有 `SupplementaryGroups=gpio spi`、`WorkingDirectory=/home/dr`、`Environment=HOME=/home/dr`，否则 gpiozero sysfs 导出报 `Errno 22`（手动 ssh 跑正常不代表 systemd 正常，务必用 `systemctl start` 验证）。
- `pgrep -f display.py` 经 ssh 会匹配自身命令行 → 用 `pgrep -f '[d]isplay.py'`。
- 凭据只在 pi 本地 `~/.config/balance-service/credentials.env`（600）+ `~/.dsh/qwen-console-cookie*`，不进仓库。
- `/spend/gemini` 当前网关未放行 → GM 行显示 `—`。
- pi0wh 无 CJK 字体，界面全 ASCII。
- 告警阈值沿用 dsh-balance：金额 <5 元 / 百分比 ≤20% 走红平面；<1 元 / 0% 红色加粗。
- `compose.yaml` 改动（如日志限额 `json-file max-size=1m max-file=2`）需要单独 scp 到 pi 的 `/home/dr/epaper-balance/compose.yaml` 并 `docker compose up -d` 重建才生效（`rsync epaper/` 不会同步它）。
- pi0wh 上的 qwen-quota-bridge 旁路实例在 `/home/dr/qwen-bridge-gateway/`（`qwen-bridge.service` + compose，绑 `100.66.66.79:4101`），生产仍在 x1 的 `100.66.66.249:4101`；迁机/引流见 `litellm-gateway-ops` 的 `references/provider-quota-and-budget-routing.md`。

## 修改后的验收顺序

1. `python3 display.py --preview out.png` → 数值检查 bbox 与弱通道空白（gutter/x79/y88 墨迹为 0）；
2. 若改了视觉样式 → 先 bump `render.RENDER_REVISION`，否则 skip 逻辑认为画面未变不会刷；
3. 停 timer → `systemctl start epaper-balance.service` → 看 journal 有 `updated at ...` 且 exit 0；再 `systemctl start epaper-balance.service` 一次应打印 `unchanged, skip display` 并 ~3s 退出；
4. 请用户拍照片确认方向/清晰；必要时用 `EPD_ROTATE` 调整；
5. 恢复 timer；清理临时图片/脚本（scratch 和 pi 的 /home/dr 下）。
