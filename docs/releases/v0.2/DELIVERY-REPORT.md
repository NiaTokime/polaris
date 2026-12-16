# SEISAN Polaris · V0.2 交付与验收报告

- **分支 / PR**：`feat/polaris-v0.2` → `main`（PR #1）
- **视觉基准**：保留原版 `Astral Dream V1.0` 视觉语言与轻量化单文件架构（Python 3.11+ 标准库，无数据库、无微服务、无第三方依赖、无付费服务）
- **开源与隐私边界**：MIT 通用功能与彼方专属配置分离；本报告、截图、配置模板与测试结果均已清除个人邮箱、私网/公网 IP、主机名与本地路径。

---

## 一、V0.2 建设与收尾核查结果

### 1. 无人打开面板时的自动流量预警（防重复发信）
- **系统定时独立触发（推荐）**：`runtime/serve.py --komari-port <port> --policy <policy.json> --check-once` 配合 [polaris-check.service](../../../deployment/polaris-check.service) + [polaris-check.timer](../../../deployment/polaris-check.timer)（或 `cron`）每 5 分钟独立运行，无需打开浏览器、不开启监听端口、不需面板口令。达到 80%（彼方 `1.60 TB / 2.00 TB`）时同步执行 SMTP 发信并将真实接收凭据（`accepted`）原子写入 `web/` 之外的 `state_file`。
- **常驻面板后台轮询**：当 `serve.py --komari-port ... --policy ...` 以本地服务运行（[polaris.service](../../../deployment/polaris.service)）时，默认每 60 秒后台轮询一次（`--poll-interval 60`，`0` 可关闭），无人打开页面也能持续累计月度流量并触发预警。
- **跨进程去重防重发**：每次持久化与发信判定前均合并磁盘上的 `accepted` 回执，按 `(node_id, billing_period)` 严格去重；已证实 `1.599 TB` 不触发、`1.600 TB` 触发一次、后续 `1.65 TB` 及并发陈旧实例均不重复发信，且**绝不限速或限流**。

### 2. 实际带宽配置与速率变色逻辑
- **独立判断，不虚构满载**：上行（`bandwidthUpBps`）与下行（`bandwidthDownBps`）分别依据显式配置的可靠带宽上限计算占比；某方向未配置可靠带宽上限时，仅以默认色展示实时速率（`tx_util_percent` / `rx_util_percent = null`），绝不依据网卡标称或假设上限虚构满载状态。
- **色彩体系一致**：沿用 CPU / 内存 / 磁盘的语义色（正常 = 默认色，较高 `≥80%` = 暖黄色 `--warm`，接近满载 `≥90%` = 异常红色 `--risk`），并加入了与资源条一致的边界防进位保护（`79.96%` 保持 `79.9%` 不提前变黄，`89.96%` 保持 `89.9%` 不提前变红）。

### 3. 真实采集与缺失显式不可用
- **延迟与丢包率**：直接读取 Komari 1.6.2 只读访客 RPC（`public:getPublicPingTasks`、`public:getPingMetricStats`、回退 `common:getRecords(type="ping")`）及可选私有 `--policy` 本地 ICMP；采样超时窗口收紧至 5 分钟，Windows ICMP 遇到 DNS 解析失败时显式返回未知而非虚假 `100%` 丢包；无有效采样一律显示 `未测得`。
- **月度上下行流量**：按实际计费周期（`cycle_day` + 时区 + 可选账单 `seed`）累计 Komari 真实接口增量；无有效基线时显示 `—` / `不可用` / `暂无有效用量`；仅覆盖部分时段或发生重启计数归零时显式标注 `（部分时段）`。
- **历史趋势**：实时模式禁用 `demo.js`（返回 404）且上游失败时返回 503，绝不降级到合成数据；归档内存仅有字节读数无历史总容量时不推算虚假百分比，读数区直接展示实测字节数；支持 `1 / 3 / 6 小时` 切换、`CPU / 内存` 图例显隐、悬停预览 + 点击锁定（刷新不丢失）与键盘导航。

### 4. 访问入口便利性（复用现有基础设施）
- 新增 `--open` 参数与 Windows 快捷脚本 [open-polaris.ps1](../../../deployment/open-polaris.ps1)：若本机 `127.0.0.1:8731`（含已有 SSH 隧道转发）已可达则直接打开浏览器，否则本地拉起并自动打开准确地址（避免手输 `localhost` 触发 Host 校验 403）。
- 新增 `POLARIS_PASSWORD_FILE` 支持与 [polaris.service](../../../deployment/polaris.service)，便于复用现有 Linux `systemd`、SSH 隧道或 Tailscale 链路，不新增公网监听端口、反代或数据库。

---

## 二、验收截图（合成 Demo 脱敏验证 · 桌面端 & 移动端 · 深浅色主题）

| 场景 | 截图 |
|---|---|
| 桌面端深色主题（`1280×900` · 正常态 + 历史趋势展开 + 详情） | ![桌面端深色主题](screenshots/desktop-dark.png) |
| 桌面端浅色主题（`1280×900` · 80% 预警 + 独立速率色 + 延迟分级） | ![桌面端浅色主题 80% 预警](screenshots/desktop-light-warning.png) |
| 移动端深色主题（`390×844` · 80% 预警 + 丢包率 + 月度额度） | ![移动端深色主题 80% 预警](screenshots/mobile-dark-warning.png) |
| 移动端浅色主题（`390×844` · 缺失 / 数据过期显式未知） | ![移动端浅色主题缺失态](screenshots/mobile-light-missing.png) |

---

## 三、最终测试结果

完整机器可读记录见 [test-results.json](test-results.json)。

| 检查项 | 验证级别 | 结果 |
|---|---|---|
| `deployment/smoke.py`（干净副本启动、资产哈希、路径隔离） | `ISOLATED PASS` | 5/5 资产通过，`/runtime/serve.py` 返回 404 |
| `deployment/export_offline.py`（严格 sha256 CSP 离线单文件） | `ISOLATED PASS` | 通过 |
| `tests/test_dawn_security.py`（只读方法白名单、防泄露、断采保护） | `ISOLATED PASS` | 13/13 通过 |
| `runtime/test_serve.py`（含无人值守 `--check-once`、1.60 TB 精准触发、跨进程去重、后台轮询、口令文件边界、Windows DNS 失败安全返回） | `ISOLATED PASS` | 25/25 通过 |
| `tests/origin_contract.mjs`（含带宽占比 79.96%/89.96% 边界与无上限 `null` 校验） | `ISOLATED PASS` | 10/10 通过 |
| `web/app.js` / `web/demo.js` ESM 语法检查 & `deployment/*` 配置/脚本语法检查 | `ISOLATED PASS` | 全部通过 |
| 桌面端 `1280×900` + 移动端 `390×844` 深浅色实机浏览器验证 | `REAL PASS`（本地回环 Demo） | 4/4 场景通过，0 控制台/CSP 错误，0 横向溢出 |
| 生产环境真实 Komari + QQ SMTP 端到端实发 | `NOT VERIFIED` | 暂未发布生产；生产部署前需按 `deployment/ascella.policy.example.json` 配置真实 `node-<16hex>`、账单 `seed` 及 SMTP 环境变量后做单次实测 |
