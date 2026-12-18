# epaper-balance

在 Waveshare 2.13inch e-Paper HAT（实测为 UC8151 系列 212×104 三色板，跑 `epd2in13b_V3` 驱动；黑平面画正文，红平面画告警值）上显示各家模型账号余额/额度。

- 数据抓取**原样复用** [dsh-balance](https://github.com/yansinan/dsh-balance)：网关优先，回落本地 key、Qwen cookie / Mintgreen 备用账号 / `bl` CLI、MiniMax 平台探测、缓存与脱敏，全部来自它的 `index.js`，本仓库不重写任何 provider 逻辑。
- 本仓库只加 `balance-service/host-shim.mjs`：给 dsh-balance 的 cordis 插件补一个最小宿主上下文，把它的 `/api/balance` 路由挂到普通 `node:http` 上，跑在 pi0wh 的 `node:20-alpine` 容器里（arm/v6）。
- 服务常驻 pi0wh（`http://192.168.1.79:4120`），以后所有客户端都可以直接拉 `/api/balance/snapshot`。
- `epaper/display.py` 每 10 分钟拉快照 → 与上帧指纹比对（数值/告警等级/布局/渲染版本，不含时钟）→ **没变化就跳过、不碰屏**；有变化才 PIL 渲染并全刷 → 深睡。默认 **竖屏 104×212 布局**（`EPD_LAYOUT=portrait`），设备立起来放。
- 全刷不做逐帧 `Clear()`（省 ~28s）：每 6 次**实际刷屏**才清底一次（`EPD_CLEAR_EVERY=6`）；数值长期不变时每 24 小时强制刷一次（`EPD_FORCE_REFRESH_SECONDS=86400`），`--force` / `EPD_FORCE=1` 可随时强刷。

## 架构

```
epaper/display.py (pi0wh host, python3 + GPIO, systemd timer 10min)
   GET http://127.0.0.1:4120/api/balance/snapshot
        │
balance-service 容器 (node:20-alpine, pi0wh :4120)
   host-shim.mjs ← import dsh-balance/index.js（原样）
        │  gateway 优先，失败回落本地凭据
LiteLLM gateway http://192.168.1.203/litellm/hermes
        ├─ /balance/deepseek
        ├─ /quota/minimax
        ├─ /quota/stepfun
        ├─ /quota/qwen
        └─ /spend/gemini  (当前 nginx 403，显示 —)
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
GM   —
          01:07
```

竖屏排版是为了绕开这块旧面板的物理缺陷（见下节“面板弱通道”）：x=24..29 的弱带正好落在标签列(x2..23)与数值列(31..102)之间的空白竖缝里，y=88 的弱行落在 MM 与 SF 两块之间的空隙。`EPD_LAYOUT=landscape` 可切回旧版 212×104 横屏（默认 `EPD_ROTATE=180` 只对横屏生效，竖屏默认 0）。

排版参数：标题 `LiteLLM` 10px 粗体、按 104px 全宽居中（anchor `ma` 于 x=52，实际墨迹 x30..74，左右各留 30px，不碰弱带）；分割线整宽 x2..101（弱带自然断 6px）；标签 DS/MM/SF/QW/GM 为 11px 粗体、x=2（墨迹 x3..22，左边留 3px 不被屏幕边缘裁字）；数值 16px（MM 两行 13px）。修改任何视觉样式后要把 `render.py` 的 `RENDER_REVISION` 加一，否则“无变化跳过”会认为画面未变。

- DS = DeepSeek 账户余额（CNY）
- MM = MiniMax Token Plan 5 小时 / 周窗口剩余
- SF = StepFun 订阅 Credits 剩余
- QW = Qwen Token Plan 剩余（MG = Mintgreen 备用账号）
- GM = Gemini 月度预算剩余（网关未挂 `/spend/gemini` 时显示 —）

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
- 竖屏：`WEAK_ROW_Y=88` 落在 MM 与 SF 两个 block 之间的空隙（`P_ROW_TOPS=[28,55,95,127,159]`）。
- `_mask_weak_channels()` 默认把 x24–29、x79、y88 在黑白/红两个平面**强制写白**（`EPD_MASK_WEAK=0` 可关），不向弱驱动列要黑；穿过 x79 的字会少 1px 列。
- 该弱带在全白相位会逐渐消失、全刷结束仍留淡灰线：实测 `Clear`×2 + `display`×2、以及 mask 成纯白都不能消除，所以不必反复重刷；竖屏里它与文字重叠可接受。
- 8pin 模块没有 MISO，SPI 读寄存器（`0x81`/`0x82` 等）恒为 0。UC8151D `0x82 VCOM_DC` 每档 0.05V（-0.10..-3.05V），但社区资料称主要在寄存器 LUT 模式生效，OTP 波形（本驱动 `0x00 0x0F`）下未必有效，且 `reset()` 即恢复默认——实验帧需拍照对比后再决定是否常态化。
- 若换一块完好面板，这两条约束可以直接删掉。

## Docker（pi0wh / ARMv6）

Docker 官方包已不支持 ARMv6，所以用 Raspbian trixie 自带的 armhf 包：

```sh
sudo apt-get install -y docker.io docker-compose
sudo usermod -aG docker dr        # 重新登录后免 sudo
sudo systemctl enable --now docker
docker pull node:20-alpine        # 官方镜像带 linux/arm/v6
```

容器不自定义镜像：`node:20-alpine` 直接挂载 `balance-service/`（shim）和 `/home/dr/dsh-balance`（index.js）运行。

## 部署

```sh
./scripts/deploy.sh                 # rsync 到 dr@192.168.1.79 + docker compose up + 装 timer
```

凭据（本地回退；网关优先，可全空）：
- `~/.config/balance-service/credentials.env`（chmod 600），参考 `balance-service/credentials.env.example`
- Qwen cookie 文件 `~/.dsh/qwen-console-cookie`、`~/.dsh/qwen-console-cookie-mintgreen`
- `deploy.sh` 只创建空占位文件，真实值需手动放（从持有凭据的机器 scp）。

## 接口

- `GET http://192.168.1.79:4120/healthz` → `{"ok":true,"routes":["/api/balance"]}`
- `GET http://192.168.1.79:4120/api/balance/snapshot` → dsh-balance 快照 JSON
- `GET .../api/balance/snapshot?refresh=1` → 跳过 60s 缓存

## 文件

- `compose.yaml` — `node:20-alpine` 运行 balance-service
- `balance-service/host-shim.mjs` — dsh-balance 宿主 shim（只提供 ctx + HTTP 外壳）
- `epaper/display.py` — 取快照 + 刷屏（`--preview out.png`、`--loop SECONDS`、`--force` 忽略无变化跳过）
- `epaper/render.py` — 渲染（默认竖屏 104×212；`EPD_LAYOUT=landscape` 可切 212×104）
- `epaper/waveshare_epd/` — 官方驱动
- `systemd/epaper-balance.service` + `.timer` — 每 10 分钟刷一次
- `scripts/deploy.sh` — 部署脚本

## 注意

- 墨水屏建议 ≥180s 刷新间隔；默认每 10 分钟 tick 一次，但**数值没变就不刷**（打印 `unchanged, skip display`，约 3s 退出）；变化才刷，之后 `sleep()` 深睡。
- pi0wh 无中文字体，界面全 ASCII。
- 三色全刷波形约 28.6s 无法压缩，**不支持局部刷新**（官方 `epd2in13b_V3` 只有全刷；Waveshare wiki 局部刷新只支持部分黑白屏；自定义 LUT 有永久损伤风险，不要试）。实测 `init` 0.5s + `Clear` 28.3s + `display` 28.6s + `sleep` 4.1s：逐帧 Clear 约 69s；默认每 6 次实际刷屏才清底一次 → 约 40s/帧。systemd oneshot `TimeoutStartSec=120` 兜底 BUSY 卡死。
- 环境变量：`EPD_CLEAR_EVERY`(6)、`EPD_MASK_WEAK`(1)、`EPD_FORCE_REFRESH_SECONDS`(86400)、`EPD_FORCE`(1=忽略跳过)、`EPD_LAYOUT`、`EPD_ROTATE`、`EPD_VERSION`、`BALANCE_SERVICE_URL`。跳过状态存 `~/.cache/epaper-balance/last-frame.json`，清底计数存 `frame-count`。
- 横屏布局时屏幕在壳里是倒装的：`EPD_ROTATE=180`（横屏默认）在刷屏前翻转两个平面；竖屏默认 0；`EPD_ROTATE` 支持 0/90/180/270。竖屏需把设备立起来放（实测照片确认正立）。
- 告警色用面板红平面：沿用 dsh-balance 阈值（DeepSeek/Gemini <5 元、百分比 ≤20% 显示红色；<1 元 / 0% 红色加粗）。
- dsh-balance 升到 v1.9.0：新增 `gateway/quota_all.py`（LiteLLM 里挂 `/quota/all` 一次返回各家原始响应，别名 `/quota`，nginx 60s 共享缓存）和无前缀额度端点；`/quota/all` 与 `/spend/gemini` 需重启 serverhome 的 LiteLLM 后才会出现。
- `/spend/gemini` 经 nginx 403（serverhome 侧需加 location 放行），修好后 GM 行自动出现金额。
- 4120 端口绑定在 LAN 上（0.0.0.0），仅家庭内网可见；余额数据不是密钥，但如不放心可改 compose 的 ports 绑定。
