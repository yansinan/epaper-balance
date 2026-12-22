# epaper-balance

在 Waveshare 2.13inch e-Paper HAT（实测为 UC8151 系列 212×104 三色板，跑 `epd2in13b_V3` 驱动；黑平面画正文，红平面画告警值）上显示各家模型账号余额/额度。

**本仓库只负责墨水屏显示**（渲染 + 刷新 + systemd 定时 + 部署）。余额抓取、缓存、凭据与脱敏已经抽到独立的余额快照服务（pi0wh 上的 `ai-balance-service` 容器，`http://127.0.0.1:4120`，源码在 `/home/dr/ai-balance-service`），本仓库只消费它的 `/api/balance/snapshot`，不再包含任何 balance 逻辑、容器或凭据。
- 快照服务地址默认 `http://127.0.0.1:4120`，可用 `BALANCE_SERVICE_URL` 覆盖；余额服务的部署和运维（DeepSeek/MiniMax/StepFun/Qwen/Gemini 抓取逻辑）见它的仓库/技能，不在本仓库。
- 第 `HR` 行是**显示侧指标**：由 `display.py` 自己拉 serverhome Headroom 的 `/headroom/stats`（`HEADROOM_STATS_URL`，默认 `https://litellm.tail2e6efb.ts.net/headroom/stats`，超时 `HEADROOM_TIMEOUT` 默认 20s），取 `tokens.new_input_savings_percent` 注入 `snapshot["headroom"]` 供渲染；失败只让 HR 显示 `—`，不影响余额行。`ai-balance-service` 不包含 Headroom。
- **自适应 providers**：行不再写死；按快照里的 provider key 顺序逐个生成（`deepseek→DS, minimax→MM, stepfun→SF, qwen→QW, free→FR, gemini→GM`，未知 id 取前两个字母大写并用通用 formatter），最后附加 HR 行。上游增减 provider（例如新增 `free`）屏上自动跟随；行数变化时竖屏排版自动选字号/行距，始终避开 x24..29 与 y88。
- `epaper/display.py` 每 3 分钟拉快照 → 与上帧指纹比对（数值/告警等级/布局/渲染版本，不含时钟）→ **没变化就跳过、不碰屏**；有变化才 PIL 渲染并全刷 → 深睡。默认 **竖屏 104×212 布局**（`EPD_LAYOUT=portrait`），设备立起来放。
- 全刷不做逐帧 `Clear()`（省 ~28s）：每 6 次**实际刷屏**才清底一次（`EPD_CLEAR_EVERY=6`）；数值长期不变时每 24 小时强制刷一次（`EPD_FORCE_REFRESH_SECONDS=86400`），`--force` / `EPD_FORCE=1` 可随时强刷。

## 架构

```
epaper/display.py (pi0wh host, python3 + PIL + SPI/GPIO, systemd timer 3min)
   GET ${BALANCE_SERVICE_URL:-http://127.0.0.1:4120}/api/balance/snapshot
        │  只读快照 JSON（不含凭据逻辑）
        ▼
外部余额服务 ai-balance-service (独立 checkout: /home/dr/ai-balance-service)
        └─ 各家 provider 抓取、缓存、凭据、脱敏都由它负责
```

## 屏幕显示（竖屏 104×212）

```
LiteLLM
──────────
DS   ¥9.90
MM   5h 14%
     W 82%
SF   1.2%
QW   95% MG
FR   94%
GM   —
HR   25%
          01:07
```

竖屏排版是为了绕开这块旧面板的物理缺陷（见下节“面板弱通道”）：x=24..29 的弱带正好落在标签列(x2..23)与数值列(31..102)之间的空白竖缝里，y=88 的弱行落在 MM 与 SF 两块之间的空隙。`EPD_LAYOUT=landscape` 可切回旧版 212×104 横屏（默认 `EPD_ROTATE=180` 只对横屏生效，竖屏默认 0）。

排版参数：标题 `LiteLLM` 10px 粗体、按 104px 全宽居中（anchor `ma` 于 x=52，实际墨迹 x30..74，左右各留 30px，不碰弱带）；分割线整宽 x2..101（弱带自然断 6px）；标签列 11px 粗体、x=2（墨迹 x3..22），数值 16px（两行值 13px）。**行数与行位置由 `_layout_portrait()` 动态计算**：按快照里的行数从 `PORTRAIT_SCALES` 选能放下的最大字号，把行分成 y=22..86 与 y=91..190 两组（y=88 弱行留空），组内均匀分布；时钟固定在 y=195。实测 6/7/8/9 行都能排下且 row88/gutter 墨迹为 0。修改任何视觉样式后要把 `render.py` 的 `RENDER_REVISION` 加一，否则“无变化跳过”会认为画面未变。

- DS = DeepSeek 账户余额（CNY）
- MM = MiniMax Token Plan 5 小时 / 周窗口剩余
- SF = StepFun 订阅 Credits 剩余
- QW = Qwen Token Plan 剩余（MG = Mintgreen 备用账号）
- FR = Free 组免费额度剩余（`free` provider，`remainingPercent`）
- GM = Gemini 月度预算剩余（网关未挂 `/spend/gemini` 时显示 —）
- HR = serverhome Headroom 新输入压缩率（`display.py` 直接拉 `/headroom/stats` 取 `tokens.new_input_savings_percent`；总转发输入口径的 `savingsPercent` 不看、也不显示）

## 硬件与接线

Waveshare 2.13inch e-Paper HAT —— 这块板背面只印 `2.13inch e-Paper HAT`（无 V 号），实测是 **UC8151 系 212×104 三色老版**（FPC 型号 `WF10213C216`/WFT0213CZ16，`epd2in13b_V3` 驱动一次刷通，刷新时 BUSY 低约 26s）。
8PIN 直插 40PIN 排针（Pi Zero 需焊排针，或 8PIN 排线）：

| e-Paper | 树莓派 BCM GPIO | 40PIN 物理脚 |
|---|---|---|
| VCC | 3.3V | 1 |
| GND | GND | 6 |
| DIN | GPIO10 (MOSI) | 19 |
| CLK | GPIO11 (SCLK) | 23 |
| CS | GPIO8 (CE0) | 24 |
| DC | GPIO25 | 22 |
| RST | GPIO17 | 11 |
| BUSY | GPIO24 | 18 |

- SPI：`/boot/firmware/config.txt` 里 `dtparam=spi=on`（已启用），重启后存在 `/dev/spidev0.0`；`dtoverlay=nospi10` 只在 `[pi5]` 段，对 Pi Zero 无影响。
- 依赖：`python3-pil`、`python3-spidev`、`python3-gpiozero`、`fonts-dejavu-core`（apt），用户 `dr` 在 `spi`/`gpio` 组。
- 版本/驱动对应（`display.py` 的 `DRIVERS`，env `EPD_VERSION`）：
  - `B_V3`（默认）→ `epd2in13b_V3`：212×104 UC8151 三色（黑+红两平面），**BUSY 低有效**（`while busy==0` 等刷新结束），全刷 ~26s
  - `D` → `epd2in13d`：212×104 UC8151 黑白，BUSY 低有效
  - `V3`/`V4` → `epd2in13_V3/V4`：250×122 SSD1680，**BUSY 高有效**（`while busy==1`）
  - 踩过的坑：V4 驱动在板上表现为 init 卡死在复位后的 `ReadBusy`（因为 UC8151 空闲时 BUSY=1，被 SSD1680 驱动当成忙），`init_fast()` 能绕过但刷不出图——**BUSY 极性不匹配是版本判定信号**，不是接线问题。
- 驱动 `epaper/waveshare_epd/` vendored 自官方仓库 [waveshare/e-Paper](https://github.com/waveshare/e-Paper)（`RaspberryPi_JetsonNano/python/lib/waveshare_epd`，2026-12-17 经 jsdelivr 取 master：`epdconfig.py`、`epd2in13b_V3.py`、`epd2in13d.py`、`epd2in13_V3.py`、`epd2in13_V4.py`、`epd2in13.py`，MIT）。

## 面板弱通道（老面板物理缺陷，2026-12-18 网格测试定位）

这块二手老面板（FPC `WFT0213CZ16`）有固定的弱驱动通道，不是残影、不是渲染 bug：

- **RAM X 23..29**：7 条源极列驱动不足。横屏显示时是一条贯穿全宽的 ~7px 横带（在 Rotate180 布局里盖住 QW 行下半截）；竖屏显示时是 x=24..29 的竖向弱带。
- **RAM X 79**：1 条源极列弱（横屏时 y=24 那条线缺失）。
- **RAM Y 88**：1 条栅极行弱（竖屏时 y=88 行）。

定位方法：刷"白底+1px 外框+每 8px 横竖线"的网格图，照片用 PIL 取行/列亮度剖面数缺线和暗带（见 `docs/` 无独立脚本，命令记录在会话里）。实测三色全黑帧下弱带仍隐约可见（弱驱动而非断线）：弱列在浅底上写不上黑 -> 文字"被冲掉"，全黑时只是淡线。

因此布局约束（`render.py` 顶部常量）：
- 竖屏：`GUTTER_X=(24,30)` 保持空白；所有文字 x 范围避开 24..29（标签 ≤23，数值 ≥31，标题居中落在 30..74）。
- 竖屏：`WEAK_ROW_Y=88` 由 `_layout_portrait()` 保证落在上下两组行之间（`P_ROWS_TOP..P_ROWS_UP_BOTTOM` = 22..86，`P_ROWS_LOW_TOP..P_ROWS_BOTTOM` = 91..190）。
- `_mask_weak_channels()` 默认把 x24–29、x79、y88 在黑白/红两个平面**强制写白**（`EPD_MASK_WEAK=0` 可关），不向弱驱动列要黑；穿过 x79 的字会少 1px 列。
- 该弱带在全白相位会逐渐消失、全刷结束仍留淡灰线：实测 `Clear`×2 + `display`×2、以及 mask 成纯白都不能消除，所以不必反复重刷；竖屏里它与文字重叠可接受。
- 8pin 模块没有 MISO，SPI 读寄存器（`0x81`/`0x82` 等）恒为 0。VCOM 实验结论（2026-12-18）：写 `0x82=0x1E`（-1.60V）后红变淡、白变灰、弱线变深，`0x04`（-0.30V）观感与 -1.60V 相同、仍不如默认；不写 `0x82` 的 OTP 默认值最好。**不要写 `0x82`，保持默认**；每次 `reset()` 也会恢复默认。
- 若换一块完好面板，这两条约束可以直接删掉。

## 外部依赖：余额快照服务

本仓库不包含余额抓取逻辑。它读取 pi0wh 本机上独立部署的余额快照服务：

- 服务：`ai-balance-service`（独立 checkout `/home/dr/ai-balance-service`，容器 `ai-balance-service`，`restart: unless-stopped`，日志限额 `json-file max-size=1m max-file=2`）
- 地址：`http://127.0.0.1:4120`（LAN 上 `http://192.168.1.79:4120`），可用 `BALANCE_SERVICE_URL` 覆盖
- 接口：`GET /healthz`、`GET /api/balance/snapshot`（`?refresh=1` 跳缓存）
- 该服务的容器、凭据、provider 抓取与脱敏都不在本仓库；部署/运维它请走它自己的仓库与技能

## 部署（只部署墨水屏）

```sh
./scripts/deploy.sh                 # rsync epaper/ 到 dr@192.168.1.79 + 安装/启用 systemd timer
```

`deploy.sh` 只同步 `epaper/` 和 `systemd/` 两个 unit，不会动 pi0wh 上的余额服务（`/home/dr/ai-balance-service`）或其它文件。

## 文件

- `epaper/display.py` — 拉快照、无变化跳过、刷屏（`--preview out.png`、`--loop SECONDS`、`--force`）
- `epaper/render.py` — PIL 渲染（默认竖屏 104×212；`EPD_LAYOUT=landscape` 可切 212×104）
- `epaper/waveshare_epd/` — vendored 官方驱动
- `systemd/epaper-balance.service` + `.timer` — 每 3 分钟 tick 一次（无变化不刷）
- `scripts/deploy.sh` — 部署脚本（仅墨水屏 + systemd）

## 注意

- 墨水屏建议 ≥180s 刷新间隔；默认每 3 分钟 tick 一次（无变化时只拉快照比对、不刷屏，变化后最坏 3 分钟上屏），**数值没变就不刷**（打印 `unchanged, skip display`，约 7s 退出、CPU ~3s）；变化才刷，之后 `sleep()` 深睡。
- 开机/重启注意：pi0wh 无 RTC，开机早期时钟是 fake-hwclock 旧值；定时器用 `OnCalendar=*:0/3` + `OnBootSec=90s`（不用 `OnUnitActiveSec`，避免时钟跳变后 `NextElapse=infinity` 卡死），`service` 的 `ExecStartPre` 会等快照容器 `/healthz` 最多 90s，避免把启动中容器的全 `—` 快照刷上屏；`last-frame.json` 带 `boot_id`，重启后必刷一帧。pi0wh 的 journald 已设持久化（`/etc/systemd/journald.conf.d/99-persistent.conf`，30M 上限）以便排查。
- pi0wh 无中文字体，界面全 ASCII。
- 三色全刷波形约 28.6s 无法压缩，**不支持局部刷新**（官方 `epd2in13b_V3` 只有全刷；Waveshare wiki 局部刷新只支持部分黑白屏；自定义 LUT 有永久损伤风险，不要试）。实测 `init` 0.5s + `Clear` 28.3s + `display` 28.6s + `sleep` 4.1s：逐帧 Clear 约 69s；默认每 6 次实际刷屏才清底一次 → 约 40s/帧。systemd oneshot `TimeoutStartSec=240` 兜底 BUSY 卡死（含最多 90s 等快照服务就绪）。
- 环境变量：`EPD_CLEAR_EVERY`(6)、`EPD_MASK_WEAK`(1)、`EPD_FORCE_REFRESH_SECONDS`(86400)、`EPD_FORCE`(1=忽略跳过)、`EPD_LAYOUT`、`EPD_ROTATE`、`EPD_VERSION`、`BALANCE_SERVICE_URL`、`HEADROOM_STATS_URL`、`HEADROOM_TIMEOUT`(20)。跳过状态存 `~/.cache/epaper-balance/last-frame.json`，清底计数存 `frame-count`。
- 横屏布局时屏幕在壳里是倒装的：`EPD_ROTATE=180`（横屏默认）在刷屏前翻转两个平面；竖屏默认 0；`EPD_ROTATE` 支持 0/90/180/270。竖屏需把设备立起来放（实测照片确认正立）。
- 告警色用面板红平面：沿用 dsh-balance 阈值（DeepSeek/Gemini <5 元、百分比 ≤20% 显示红色；<1 元 / 0% 红色加粗）。
- `/spend/gemini` 经 nginx 403（余额服务侧需放行），修好后 GM 行自动出现金额。
- 4120 端口由外部余额服务绑定在 LAN 上（0.0.0.0），仅家庭内网可见；余额数据不是密钥，如不放心可在余额服务侧改绑定。
