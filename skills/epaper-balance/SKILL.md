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

本仓库 `/home/dr/workspace-hermes/epaper-balance` 是一个**独立 git 仓库**（嵌套在 `workspace-hermes` 下，但自身有 `.git`）。**它只负责墨水屏显示**（渲染 + 刷新 + systemd 定时 + 部署）；余额抓取、缓存、凭据与脱敏已抽到 pi 上独立的 `ai-balance-service`（`/home/dr/ai-balance-service`，容器 `ai-balance-service`，`:4120`），本仓库不再包含 balance 逻辑/容器/凭据，只消费 `/api/balance/snapshot`。远端 `origin = git@github.com:yansinan/epaper-balance.git`（main 分支）；commit/push 前须得到用户明确批准。本技能已通过 symlink `~/.hermes/skills/epaper-balance` → 仓库 `skills/epaper-balance/` 注册，直接改仓库里的 SKILL.md 即生效。

pi0wh 也在 tailnet 上（`100.66.66.79` / `pi0wh.tail2e6efb.ts.net`，Tailscale 1.106.6，按 pi0w 的官方 raspbian trixie 源安装）。

功能：pi0wh（Raspberry Pi Zero，192.168.1.79）上每 3 分钟检查 LiteLLM 各家账号余额快照（无变化不刷屏），画到 Waveshare 2.13" 三色墨水屏（UC8151 212×104 老版 B HAT，`epd2in13b_V3` 驱动，黑+红双平面）。

## 架构（记住这个分工）

```
epaper-balance（此仓库，独立，只做墨水屏）
├─ epaper/display.py               拉快照 → render → 刷屏（systemd timer 每 3min）
├─ epaper/render.py                PIL 渲染（默认竖屏 104×212，EPD_LAYOUT=landscape 可切横屏）
├─ epaper/waveshare_epd/           vendored 官方驱动
├─ systemd/epaper-balance.service  oneshot，带 SupplementaryGroups=gpio spi
├─ systemd/epaper-balance.timer    每 3 分钟 tick（无变化跳过）
├─ scripts/deploy.sh               rsync epaper/ + 安装 systemd（不碰余额服务）
└─ skills/epaper-balance/          本技能
```

- 宿主 Python 独占 GPIO/SPI；余额服务是外部独立容器，不归本仓库部署。
- 数据源：`BALANCE_SERVICE_URL`，默认 `http://127.0.0.1:4120/api/balance/snapshot`（`?refresh=1` 跳缓存）；余额服务是 `ai-balance-service`（`/home/dr/ai-balance-service`，容器名 `ai-balance-service`，healthz: `{"ok":true,"service":"ai-balance-service",...}`）。
- **分工边界**：`ai-balance-service` 只做余额/配额聚合，**不要往里面加非余额指标**；纯显示侧指标（例如 Headroom 压缩率 HR 行）由本仓库 `display.py` 自己拉取并注入渲染用的 snapshot 副本（`snapshot["headroom"] = fetch_headroom()`）——用户明确要求过 headroom 属于 epaper，不属于 balance service。
- `deploy.sh` 只 rsync `epaper/` 和装 systemd，**不会**碰 pi 上的 `/home/dr/ai-balance-service`。

## 常用操作

```sh
# 改完代码先做预览（不用刷屏）
rsync -a --delete epaper/ dr@192.168.1.79:/home/dr/epaper-balance/epaper/ --exclude waveshare_epd/__pycache__
ssh dr@192.168.1.79 'cd /home/dr/epaper-balance/epaper && python3 display.py --preview /home/dr/p.png'
# 预览后把 png 取回本地放大看，或用 PIL 检查墨迹 bbox / 弱通道空白；用完删除 /home/dr/p.png

# 立即刷一帧（走 systemd，确保 gpio 权限和 HOME/cwd 正确）
ssh dr@192.168.1.79 'sudo systemctl start epaper-balance.service; journalctl -u epaper-balance.service -n 5 --no-pager'

# 定时器
ssh dr@192.168.1.79 'systemctl status epaper-balance.timer; systemctl start epaper-balance.timer'
# 测试刷屏前务必 systemctl stop epaper-balance.timer，否则 3 分钟 tick 会覆盖测试图

# 完整部署（只部署墨水屏 epaper/ + systemd，不碰余额服务）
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
| `HEADROOM_STATS_URL` | `https://litellm.tail2e6efb.ts.net/headroom/stats` | HR 行数据源；`display.py` 自己拉，取 `tokens.new_input_savings_percent`（新输入压缩率，不是总转发口径的 `savings_percent`）；失败只打 `HEADROOM_WARN` 并让 HR 显示 `—` |
| `HEADROOM_TIMEOUT` | `20` | 拉 Headroom stats 的超时秒数（pi Zero 上 Python urllib 实测可用；`/headroom/stats` 约 64KB） |

### 无变化跳过刷新（省屏闪）

- `display.py` 每次 tick 照常拉快照，用 `_frame_key()` 算指纹（`render.rows_from_snapshot()` 的 label/value/level + `LAYOUT` + `RENDER_REVISION`，不含时钟）。
- 与 `~/.cache/epaper-balance/last-frame.json` 相同且距上次实际刷新 < `EPD_FORCE_REFRESH_SECONDS` → 直接打印 `unchanged, skip display` 退出（实测 ~3.5s，不碰屏）；有变化才刷（~40s，跳过 Clear）。
- **改了任何视觉样式（字号/坐标/mask）必须把 `render.py` 的 `RENDER_REVISION` 加一**，否则指纹不变会永远跳过、屏幕停留在旧样式；`--force` 可临时强刷。
- 首帧或 state 文件缺失会正常刷新；`last-frame.json` 只在刷屏成功后写入。
- **排查“屏幕很久没更新/数值变了却没刷”**：先 `journalctl -u epaper-balance.service` 看是否 `unchanged, skip display`，再把 `last-frame.json` 里的 rows 和 `curl http://127.0.0.1:4120/api/balance/snapshot` 比——rows 完全一致就是正确跳过（显示用四舍五入后的字符串，如 72.4%→72%，亚精度变化本来不改变画面）。最坏延迟 = 检测到变化后的下一次 tick；timer 现为 3 分钟（此前 10 分钟 + 跳过会让屏幕距上次刷新最长达 ~20 分钟，用户因此要求改 3 分钟）。
- **某一行偶发 `—` 不是渲染故障**：上游单 provider 一次 `fetch failed` 就会让该行按 `status: failed` 显示红色 `—`，下一 tick（≤3 分钟）会恢复；先用 `curl http://127.0.0.1:4120/api/balance/snapshot` 看当前 `status`，不要改 render.py。排查/验证时不要用 `?refresh=1` 循环压 pi0wh：它绕过所有缓存并让 6 个 provider 同时直连上游，在 Zero 上会制造 `litellm:fetch failed`，把正常服务打成假故障；验证普通路径用不带 `refresh` 的快照即可。

## 面板物理缺陷与布局约束（不要“修好”它，绕开它）

这块旧 UC8151 面板（FPC `WFT0213CZ16`）有固定弱驱动通道（网格测试定位，2026-12-18）：

- **RAM X 23..29**：7 条源极列弱 → 横屏是一条 ~7px 横带；竖屏是 x=24..29 的竖带。
- **RAM X 79**：1 条源极列弱（横屏 y=24 线缺失；竖屏 x=79 竖线）。
- **RAM Y 88**：1 条栅极行弱（竖屏 y=88 横线）。

因此竖屏布局（`render.py` 常量）：
- `GUTTER_X=(24,30)`：x=24..29 必须保持空白（标签列 x≤23，数值从 x=31 起）。
- 左侧标签列：`P_LABEL_X=2` 粗体（默认 11px，行数多时随 `PORTRAIT_SCALES` 自动缩小；墨迹约 x3–22）；12px 的 `MM` 宽 24px 会占满 x0–23 并紧贴屏幕边缘被看漏，11px+右移 2px 才有左边距且仍不碰弱带。
- 标题：10px 粗体、anchor `ma` 画在 `(WIDTH//2, P_TITLE_Y)`（宽 44px → x30–74，左右各留 30px 真正居中，且不碰弱带）；分割线整宽 `(2,18)-(101,18)`，弱带自然断 6px。不要从 x=30 起画线（看起来像标题从中间起头）。
- `WEAK_ROW_Y=88`：`_layout_portrait()` 把行分成 22..86 与 91..190 两段，永远留空 y=88；6/7/8/9 行均实测 row88/gutter 墨迹为 0。
- 自适应行：`rows_from_snapshot()` 按快照 key 顺序生成行（`PROVIDER_LABELS`: deepseek→DS, minimax→MM, stepfun→SF, qwen→QW, free→FR, gemini→GM；未知 id 取前两个字母大写），通用 formatter 依次尝试 `remainingPercent`→`remaining/available/total`→`wallets`→`models/session+weekly`，最后追加 HR 行。**新增 provider 时不必改 epaper**（想更好看可往 `PROVIDER_LABELS` 加两字母标签）。
- 数值列宽 72px：16px 字 `93% MG` 占 67px 放得下；两行值（含 `"  "` 的值，如 MM）用 13px；行数多时 `PORTRAIT_SCALES` 自动缩小字号并按段均匀分布（行间距至少 min_gap，最大 10px）。
- 改布局后必须程序化验证：`gutter 列墨迹 == 0`、`第 88 行墨迹 == 0`、ink bbox 在画布内。
- 该弱带在“全白相位”会逐渐消失、全刷结束仍留淡灰线 → 是弱驱动而非断线；实测连续 `Clear`×2 + `display`×2 与 mask 成纯白都不能消除它（最终帧线仍在），所以**不要**把它当可通过多刷/刷白修好的残影去反复重刷。用户接受它与文字轻微重叠（标签右移保证可读即可）。
- `_mask_weak_channels()` 把 x24–29、x79、y88 强制写成白色（黑白+红平面都做，`EPD_MASK_WEAK=0` 可关）：不向弱驱动列要黑，避免半驱动脏像素；代价是穿过 x79 的字少 1px 列（数值列如需完全避开需缩字号/重排）。
- 电压/寄存器实验结论（2026-12-18，用户目视对比）：这块 8pin 模块**没有 MISO**，SPI 读寄存器（`0x81`/`0x82` 等）恒为 0，读不回当前 VCOM/默认值。写 `0x82=0x1E`（-1.60V）→ 红变淡、白变灰、弱线变深；`0x04`（-0.30V）观感与 -1.60V 相同、仍不如默认；不写 `0x82` 的默认帧最好。**结论：不要写 `0x82`，保持 OTP 默认**；`reset()` 也会恢复默认。

排查手法（详见全局技能 `waveshare-epaper-hat` 和其 `references/panel-defect-localization.md`）：
- 全黑帧：白带还在=死列，淡灰线=弱列；
- 网格图（白底+1px 边框+每 8px 横竖线）→ 用 PIL 数值剖面找缺线/暗带，别只看照片；
- 逻辑坐标换 RAM：横屏 `getbuffer` 把 canvas `(x,y)` 映到 RAM `X=y, Y=211−x`；竖屏 1:1；`EPD_ROTATE=180` 让逻辑行 r 落到 RAM X=103−r。

## 已知运维注意点

- 三色全刷波形本身无法压缩（约 28.6s），且**不支持局部刷新**（官方 `epd2in13b_V3` 只有全刷；Waveshare wiki 局部刷新只支持部分黑白屏；三色屏用自定义 LUT 有永久损伤风险，不要试）。实测 `init` 0.5s + `Clear` 28.3s + `display` 28.6s + `sleep` 4.1s：每帧 `Clear` 约 69s，跳过 `Clear` 每 6 次实际刷屏清一次后约 40s/帧。`TimeoutStartSec=240` 兜底 BUSY 卡死。
- **开机时序坑（2026-12-20 实锤）**：pi0wh 无 RTC，开机先用 fake-hwclock 旧时间、NTP 到位才拨正；Docker 里的快照容器开机要 1 分钟以上才就绪。若定时器在开机 45s 就触发，`display.py` 会取到全 provider failed 的快照（返回 200 但全是 `—`）并把它当成正常帧刷屏；随后时钟跳变还可能让 `OnUnitActiveSec` 定时器卡在 `NextElapse=infinity`（永不再触发）。现修法：
  - `epaper-balance.service` 增加 `ExecStartPre` 循环等 `http://127.0.0.1:4120/healthz`（最多 90s，超时也继续）；
  - 定时器改用 `OnCalendar=*:0/3`（外加 `OnBootSec=90s`），不再用 `OnUnitActiveSec`/`Persistent`；
  - `last-frame.json` 记录 `boot_id`，`_is_unchanged()` 在 boot_id 变化时强制返回 False → **每次重启后必刷一帧**（防屏在断电/半刷后留白却被旧指纹跳过）。
- systemd unit 必须有 `SupplementaryGroups=gpio spi`、`WorkingDirectory=/home/dr`、`Environment=HOME=/home/dr`，否则 gpiozero sysfs 导出报 `Errno 22`（手动 ssh 跑正常不代表 systemd 正常，务必用 `systemctl start` 验证）。
- `pgrep -f display.py` 经 ssh 会匹配自身命令行 → 用 `pgrep -f '[d]isplay.py'`。
- 余额服务的凭据/容器/抓取逻辑都不归本仓库（独立 `ai-balance-service`）；本仓库不需要任何凭据，不要重新加回 compose / credentials / host-shim。
- 部署脚本只 rsync 本仓库负责的 `epaper/` 并安装 systemd 单元，**不要**对 pi 的 `/home/dr/epaper-balance/` 做整目录 `rsync --delete`——那会删掉仓库外文件，也别碰 `/home/dr/ai-balance-service`。
- 本仓库的优化优先级是**缩短刷新耗时 / 减少无谓闪烁**（无变化跳过 + 每 6 次实际刷屏才清底，已上线），不是增加显示花样；任何改动后按“修改后的验收顺序”走预览 + systemd 实测。
- 改 timer 周期（如 10min→3min）后必须 `sudo systemctl daemon-reload && sudo systemctl restart epaper-balance.timer`；`enable --now` 对已 active 的 timer 不重排周期（脚本 `deploy.sh` 已改为 restart）。改完必须核对 **`systemctl list-timers epaper-balance.timer` 的 NEXT 不是 `-`**，以及 `systemctl show epaper-balance.timer -p NextElapseUSecMonotonic` 不是 `infinity`——timer 可能 `ActiveState=active` 却再也不触发（旧 `OnUnitActiveSec` 遇时钟跳变的坑）；timer 刚 restart 时若 OnBootSec 已过期会立刻触发一次、服务跑完后再接上 `OnCalendar=*:0/3`，所以 NEXT 要在服务结束后再看。
- **Raspberry Pi 持久化 journal 的坑**：Raspberry Pi OS 自带 `/usr/lib/systemd/journald.conf.d/40-rpi-volatile-storage.conf` 把 `Storage=volatile`，所以掉电/重启后上一轮日志全丢。要留证据：写 `/etc/systemd/journald.conf.d/99-persistent.conf`（`[Journal]` + `Storage=persistent` + `SystemMaxUse=30M`），`mkdir -p /var/log/journal/$(cat /etc/machine-id)`、`systemd-tmpfiles --create --prefix /var/log/journal`、`systemctl restart systemd-journald`，然后 **`journalctl --flush`**（否则仍只写 `/run/log/journal`，`journalctl --header` 的 File path 还是 /run），确认 File path 变成 `/var/log/journal/...`。
- **屏幕空白/显示错误帧先分清“整机断电 / WiFi 出网断 / 余额服务 503”**：`ai-balance-service` 在所有 provider 都失败时按设计返回 **HTTP 503**（`server.mjs`: `anyOk ? 200 : 503`），`display.py` 会把它渲染成错误帧；同一错误帧之后每 3 分钟会打印 `ERROR HTTPError: HTTP Error 503` + `unchanged, skip display`。先看 `journalctl -b -1 -u epaper-balance.service`：若整夜仍有每 3 分钟的 tick，说明 **pi 本身活着、是出网断了**（rtl8192cu USB WiFi 会静默卡死：NetworkManager 整夜无断线日志，关联看着还在但 route/IP 丢失，tailscale 之后报 `network is unreachable` / `Rebind; defIf="", ips=[]`），不是 display/render 的 bug；真正断电则 journal 在断电点直接停止。不要用“ping 不通 = 整机没电”下结论；恢复后先读持久化 journal 再动手。三色屏双稳态保留最后一帧，空白多为 `Clear()` 后、`display()` 前掉电/卡死。
- **pi0wh WiFi 防卡死（rtl8192cu）**：已装 `/usr/local/sbin/wifi-watchdog.sh` + `wifi-watchdog.timer`（每 2 分钟 ping 网关 `192.168.1.1`；失败→`nmcli device disconnect wlan0` + `nmcli connection up Kino`，仍失败→`modprobe -r rtl8192cu && modprobe rtl8192cu` 再连；日志 `journalctl -u wifi-watchdog.service`）。NetworkManager 连接 `Kino` 设 `802-11-wireless.powersave 2`（disable）与 `connection.autoconnect-retries 0`（forever）。已排除 USB 自动挂起（wifi 设备 `power/control=on`）与欠压（`vcgencmd get_throttled=0x0`）。检查：`systemctl list-timers wifi-watchdog.timer`、`nmcli -f 802-11-wireless.powersave,connection.autoconnect-retries connection show Kino`。
- 余额服务（不是“余额头像”）：pi0wh 是主（`/home/dr/ai-balance-service`，容器 `ai-balance-service`，`node:20-alpine`），x1tablet 是 nginx `ai_balance_pool` 的 backup（`~/workspace/ai-balance-service`，注意其 git 工作分支是 `feat/ai-balance-service`，不是 `main`）；x1 的 `.env` 开着 `BALANCE_ACCESS_LOG=1` 用于计数，详见 `litellm-gateway-ops` 的 `references/provider-quota-and-budget-routing.md`。
- `/spend/gemini` 当前网关未放行 → GM 行显示 `—`（由余额服务侧修复后自动显示）。
- pi0wh 无 CJK 字体，界面全 ASCII。
- 告警阈值沿用 dsh-balance：金额 <5 元 / 百分比 ≤20% 走红平面；<1 元 / 0% 红色加粗。

## 修改后的验收顺序

1. `python3 display.py --preview out.png` → 数值检查 bbox 与弱通道空白（gutter/x79/y88 墨迹为 0）；
2. 若改了视觉样式 → 先 bump `render.RENDER_REVISION`，否则 skip 逻辑认为画面未变不会刷；
3. 停 timer → `systemctl start epaper-balance.service` → 看 journal 有 `updated at ...` 且 exit 0；再 `systemctl start epaper-balance.service` 一次应打印 `unchanged, skip display` 并 ~3s 退出；
4. 请用户拍照片确认方向/清晰；必要时用 `EPD_ROTATE` 调整；
5. 恢复 timer；清理临时图片/脚本（scratch 和 pi 的 /home/dr 下）。
