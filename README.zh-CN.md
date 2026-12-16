# SEISAN Polaris · 星极

**ORIGIN · v0.1.0-beta.1（候选，未发布），私有审阅版。** [English](README.md)

这是从原版 Astral Dream 源码提取的只读面板。Komari 负责采集、存储和历史记录。星极展示资源压力、断采、旅星状态及历史曲线，不提供运维控制。首要验收问题不是一屏能塞几张卡片，而是它是否保留了原版的视觉和使用体验。

**先看演示。** 按下方命令生成并用本地浏览器打开 `Polaris-ORIGIN-Demo.html`。无需联网、账号或服务器。所有节点均为合成数据。切换深浅主题，展开历史，在窄屏下比较数值、环轨与留白。[设备验收](docs/DEVICES.md)

**从源码运行。** 用 Python 3.11 或更高版本，在解包目录执行 `python3 -B runtime/serve.py --open`。Windows 可用 `py -3 -B runtime/serve.py --open` 或 `.\deployment\open-polaris.ps1`。若需手动打开，请在地址栏输入 `http://127.0.0.1:8731/`（勿用 `localhost`）。确认显示 Demo，Ctrl+C 停止。要重新生成单文件，请在干净副本执行 `python3 -B deployment/export_offline.py Polaris-ORIGIN-Demo.html`，不要直接点开 web/index.html。

**接入前请确认边界。** 仅支持可信单人设备上已有的 Komari 1.6.2 回环访客只读数据。如后端端口为 25774，先关闭 Demo，再执行 `python3 -B runtime/serve.py --komari-port 25774 --open`（远程节点复用已有 SSH 隧道如 `ssh -N -L 8731:127.0.0.1:8731 <host>`）。根据提示设置独立的本地查看口令（16–256 个可打印 ASCII 字符，不含空格），用隔离浏览器配置登录同一地址，用户名为 `polaris`。禁止填写 Komari 凭据。核对真实读数，不把登录成功当作接入成功；接口不可读时停止，不放宽后端策略。无人打开页面时的自动流量预警可通过 `--policy` + `--check-once` 配合 `deployment/polaris-check.timer` 独立定时执行，详见 [运行与回退](docs/OPERATIONS.md)。

[运行与回退](docs/OPERATIONS.md) · [安全](docs/SECURITY.md) · [MIT 许可证](LICENSE) · [品牌图形与第三方声明](docs/NOTICE.md)。不要公开监听端口或将本版本用于生产部署。
