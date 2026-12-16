// Pure display projection. No credential, request, persistence, or fallback path.
// Input: authenticated local snapshot or EXPLICIT synthetic Demo, never raw inventory.
function originSnapshot(snapshot, config, now = Date.now()) {
  const fail = () => { throw new TypeError("Invalid telemetry projection"); };
  const num = (n, max = Number.MAX_SAFE_INTEGER) =>
    Number.isFinite(n) && n >= 0 && n <= max ? n : null;
  const positive = (n, max = Number.MAX_SAFE_INTEGER) => {
    const v = num(n, max);
    return v !== null && v > 0 ? v : null;
  };
  const label = s => typeof s === "string" ? s.slice(0, 256).trim() : "";
  const iso = ms => new Date(ms).toISOString();
  const validTime = t => Number.isSafeInteger(t) && t > 0 && t < 8640000000000000;
  const demo = config?.mode === "demo";
  if ((!demo && config?.mode !== "live") || !validTime(snapshot?.timestamp)
      || !validTime(now) || !Array.isArray(snapshot.nodes) || snapshot.nodes.length > 50) fail();
  const timestamp = snapshot.timestamp;
  const ids = new Set();
  const history = rows => {
    if (!Array.isArray(rows) || rows.length > 673) fail();
    const from = timestamp - 21600000;
    let prior = null;
    const points = [];
    for (const row of rows) {
      if (!validTime(row?.t) || (prior && prior.t >= row.t)) fail();
      if (row.t < from || row.t > timestamp) continue;
      const aggregate = row.aggregate === true;
      const gapBefore = prior !== null && ((prior.aggregate === true) !== aggregate
        || row.t - prior.t > (demo || aggregate ? 450000 : 15000));
      // Archive RAM is a byte reading; historical machine capacity is unknown.
      // Never divide by current capacity or join aggregate and raw series.
      const cpu = num(row.cpu, 100), ram = aggregate ? null : num(row.memory, 100);
      points.push({at: iso(row.t), gapBefore, aggregate,
        status: cpu === null && ram === null ? "unknown" : "online",
        cpu_percent: cpu, ram_percent: ram, ram_used_bytes: num(row.memoryBytes),
        ram_total_bytes: null, tx_bytes_per_second: num(row.upload), rx_bytes_per_second: num(row.download)});
      prior = row;
    }
    return {from: iso(from), to: iso(timestamp), hours: 6, sampleIntervalSeconds:
      demo || points.some(p => p.aggregate) ? 300 : 10, points};
  };
  const nodes = snapshot.nodes.map((n, index) => {
    const id = n?.id;
    if (typeof id !== "string" || ids.has(id) ||
        !(demo ? /^star-(?:[1-9]|[1-4][0-9]|50)$/ : /^node-[0-9a-f]{16}$/).test(id)) fail();
    ids.add(id);
    const alias = Object.hasOwn(config.nodes || {}, id) ? config.nodes[id] : {};
    const name = label(alias.name) || (demo ? label(n.name) : "Node " + id.slice(5, 11)) || "Unnamed";
    const region = label(alias.region) || (demo ? label(n.region) : "");
    const code = label(alias.flag) || (demo ? label(n.flag) : "");
    const flag = /^[a-zA-Z]{2}$/.test(code) ? code.toUpperCase() : "";
    const wayfarer = alias.wayfarer === true || (demo && alias.wayfarer !== false && n.wayfarer === true);
    const type = label(alias.type) || (wayfarer ? "Wayfarer" : demo || alias.wayfarer === false ? "Permanent" : "Node");
    const updatedAt = validTime(n.updatedAt) ? n.updatedAt : null;
    let status = ["online", "offline"].includes(n.status) ? n.status : "unknown";
    if (demo && ["paused", "released"].includes(alias.status || n.status)) status = alias.status || n.status;
    if (status === "online" && (!updatedAt || now - updatedAt > 35000 || updatedAt > now + 5000
      || timestamp - updatedAt > 35000 || updatedAt > timestamp + 5000)) status = "stale";
    const current = status === "online";
    const read = (v, max) => current ? num(v, max) : null;
    const capacity = (total, used, pct) => {
      const total_bytes = positive(total);
      const used_percent = total_bytes ? read(pct, 100) : null;
      const used_bytes = used_percent === null ? null : demo
        ? Math.round(total_bytes * (used_percent / 100)) : read(used, total_bytes);
      return {total_bytes, used_percent, used_bytes};
    };
    const memory = {ram: capacity(n.memoryTotal, n.memoryBytes, n.memory)};
    const disk = [capacity(n.diskTotal, n.diskBytes, n.disk)];
    const cores = Number.isInteger(n.cores) && num(n.cores, 65536) ? n.cores : null;
    const os = label(n.os) || null, cpuName = label(n.cpuName) || null;
    const upload = read(n.upload), download = read(n.download), uptime = read(n.uptime);
    const remainingSeconds = demo && wayfarer ? read(n.remainingSeconds) : null;
    const isAscella = alias.isAscella === true;
    const packetLoss = alias.packetLoss === true || isAscella || n.packetLossEnabled === true;
    const quotaBytes = positive(alias.quotaBytes, 1e16) || positive(n.quotaBytes, 1e16)
      || (isAscella ? 2000000000000 : null);
    const quotaWarnPercent = positive(alias.quotaWarnPercent, 100) || positive(n.quotaWarnPercent, 100) || 80;
    const rawDir = alias.quotaDirection || n.quotaDirection;
    const quotaDirection = ["both", "tx", "rx"].includes(rawDir) ? rawDir : "both";
    const bandwidthUpBps = positive(alias.bandwidthUpBps, 1e15) || positive(n.bandwidthUpBps, 1e15);
    const bandwidthDownBps = positive(alias.bandwidthDownBps, 1e15) || positive(n.bandwidthDownBps, 1e15);
    const rawWarnMs = positive(alias.latencyWarnMs, 60000) || positive(n.latencyWarnMs, 60000);
    const rawHighMs = positive(alias.latencyHighMs, 60000) || positive(n.latencyHighMs, 60000);
    const latencyWarnMs = rawWarnMs && (!rawHighMs || rawWarnMs < rawHighMs) ? rawWarnMs : null;
    const latencyHighMs = rawHighMs && (!rawWarnMs || rawWarnMs < rawHighMs) ? rawHighMs : null;
    const rawMailState = typeof n.quotaMailState === "string" ? n.quotaMailState
      : (demo && typeof n.mailState === "string" ? n.mailState : "");
    const quotaMailState = ["", "idle", "pending", "sent", "failed", "unconfigured"].includes(rawMailState)
      ? rawMailState : "";
    const quotaMailAt = validTime(n.quotaMailAt) ? iso(n.quotaMailAt) : null;
    const calcUtil = (bytesPerSec, bwBps) => {
      if (!bwBps || bytesPerSec === null) return null;
      const raw = Math.min(999, bytesPerSec * 8 / bwBps * 100);
      const rounded = Math.round(raw * 10) / 10;
      const crossed = [80, 90, 100].find(t => raw < t && rounded >= t);
      return crossed === undefined ? rounded : Math.floor(raw * 10) / 10;
    };
    const txUtil = calcUtil(upload, bandwidthUpBps);
    const rxUtil = calcUtil(download, bandwidthDownBps);
    const latencyMs = read(n.latencyMs, 60000);
    const monthTx = read(n.monthUpload);
    const monthRx = read(n.monthDownload);
    return {
      id, name, type, region, flag, wayfarer, group: label(alias.group),
      order: Number.isSafeInteger(alias.order) ? alias.order : index,
      status, updatedAt, os, cpuName, cores, remainingSeconds,
      star: {id, name, type, region, status},
      system: {os, cpu_model: cpuName, logical_processors: cores},
      data_updated_at: updatedAt ? iso(updatedAt) : null,
      sample_age_seconds: updatedAt ? Math.max(0, Math.floor((now - updatedAt) / 1000)) : null,
      cpu: {usage_percent: read(n.cpu, 100)}, memory, disk,
      memoryTotal: memory.ram.total_bytes, diskTotal: disk[0].total_bytes,
      network: {
        rx_bytes_per_second: download, tx_bytes_per_second: upload,
        rx_bytes_total: read(n.downloadTotal) || null, tx_bytes_total: read(n.uploadTotal) || null,
        month_tx_bytes: monthTx, month_rx_bytes: monthRx,
        month_period: current && label(n.monthPeriod) ? label(n.monthPeriod) : null,
        month_partial: current && n.monthPartial === true,
        month_measured_at: current && validTime(n.monthMeasuredAt) ? iso(n.monthMeasuredAt) : null,
        latency_ms: latencyMs,
        latency_at: current && latencyMs !== null && validTime(n.latencyAt) ? iso(n.latencyAt) : null,
        loss_percent: packetLoss ? read(n.lossPercent, 100) : null,
        bandwidth_up_bps: bandwidthUpBps, bandwidth_down_bps: bandwidthDownBps,
        tx_util_percent: txUtil, rx_util_percent: rxUtil
      },
      packetLoss, probeLabel: label(alias.probeLabel) || label(n.probeLabel),
      mailLabel: label(alias.mailLabel) || label(n.mailLabel) || (isAscella ? "QQ 邮件" : ""),
      latency_warn_ms: latencyWarnMs, latency_high_ms: latencyHighMs,
      quota_bytes: quotaBytes, quota_warn_percent: quotaWarnPercent, quota_direction: quotaDirection,
      quota_mail_state: quotaBytes ? quotaMailState : "", quota_mail_at: quotaBytes ? quotaMailAt : null,
      upload, download, uptime, uptime_seconds: uptime, history: history(n.history)
    };
  });
  return {timestamp, nodes: nodes.sort((a, b) => a.order - b.order)};
}

  const shiftPalettes = {
    dark: [
      [[145, 172, 220], [193, 181, 228], [215, 183, 214]],
      [[193, 181, 228], [215, 183, 214], [231, 181, 109]],
      [[193, 165, 218], [219, 137, 170], [239, 108, 132]],
    ],
    light: [
      [[82, 111, 169], [128, 107, 178], [152, 98, 147]],
      [[128, 107, 178], [170, 129, 152], [150, 109, 45]],
      [[139, 102, 172], [186, 83, 127], [197, 63, 96]],
    ],
  };
  const metricValues = new WeakMap();
  const unavailableLabels = { stale: "数据过期", offline: "离线", unknown: "待有效采样" };
  function validPercent(value) {
    return Number.isFinite(value) && value >= 0 && value <= 100 ? value : null;
  }
  function capacityPercent(resource) {
    return resource && Number.isFinite(resource.total_bytes) && resource.total_bytes > 0
      ? validPercent(resource.used_percent)
      : null;
  }
  function spectralColors(percent, theme) {
    const [normal, warm, rose] = shiftPalettes[theme];
    const from = percent <= 85 ? normal : warm;
    const to = percent <= 85 ? warm : rose;
    const fraction = percent <= 85 ? Math.max(0, (percent - 70) / 15) : (percent - 85) / 15;
    return from.map((stop, index) => {
      const channels = stop.map((channel, indexOfChannel) =>
        ((channel + (to[index][indexOfChannel] - channel) * fraction) / 255).toFixed(8));
      return "color(srgb " + channels.join(" ") + ")";
    });
  }
  function lunarPath(percent) {
    const fraction = (percent - 80) / 20;
    const center = 50 + 28.8 * (1 - fraction);
    const radius = 26 + fraction;
    const left = center - radius;
    const right = center + radius;
    const arc = " 50A" + radius + " " + radius + " 0 1 0 ";
    return "M0 0H100V100H0Z M" + left + arc + right + arc + left + " 50Z";
  }
  function updateResourceMetric(metric, value, availability, note) {
    const percent = availability === "current" ? validPercent(value) : null;
    const label = metric.querySelector(".metric-label").textContent;
    const noteElement = metric.querySelector(".metric-note");
    if (noteElement.textContent !== note) noteElement.textContent = note;
    if (metricValues.has(metric) && metricValues.get(metric) === (percent ?? availability)
      && metric.dataset.label === label) return;
    metricValues.set(metric, percent ?? availability);
    metric.dataset.label = label;
    const signal = metric.querySelector(".signal");
    const number = metric.querySelector(".signal-number");
    const state = metric.querySelector(".metric-state");
    const lunar = metric.querySelector(".lunar-mark");
    const track = metric.querySelector(".resource-track");
    const fill = metric.querySelector(".resource-fill");
    if (percent === null) {
      const reason = unavailableLabels[availability] || unavailableLabels.unknown;
      metric.dataset.risk = availability === "current" ? "unknown" : availability;
      signal.title = reason;
      number.textContent = "—";
      number.setAttribute("aria-hidden", "true");
      state.textContent = reason;
      lunar.setAttribute("hidden", "");
      metric.removeAttribute("style");
      fill.style.width = "0%";
      track.setAttribute("aria-hidden", "true");
      for (const attribute of ["role", "aria-label", "aria-valuemin", "aria-valuemax", "aria-valuenow", "aria-valuetext"]) {
        track.removeAttribute(attribute);
      }
      return;
    }
    const risk = percent >= 90 ? "high" : percent >= 80 ? "warning" : "normal";
    const status = risk === "high" ? "高负载" : risk === "warning" ? "预警 · 接近满载" : "正常运行";
    const rounded = Number(percent.toFixed(1));
    const boundary = [80, 90, 100].find((threshold) => percent < threshold && rounded >= threshold);
    const display = (boundary === undefined ? rounded : boundary - 0.1).toFixed(1) + "%";
    metric.dataset.risk = risk;
    signal.title = status;
    number.textContent = display;
    number.removeAttribute("aria-hidden");
    state.textContent = "";
    lunar.toggleAttribute("hidden", risk === "normal");
    if (risk !== "normal") lunar.firstElementChild.setAttribute("d", lunarPath(percent));
    for (const theme of ["dark", "light"]) {
      const colors = spectralColors(percent, theme);
      metric.style.setProperty("--end-" + theme, colors[2]);
      metric.style.setProperty("--shift-" + theme,
        "linear-gradient(90deg in srgb, " + colors[0] + ", " + colors[1] + ", var(--end-" + theme + "))");
    }
    fill.style.width = percent + "%";
    track.removeAttribute("aria-hidden");
    track.setAttribute("role", "meter");
    track.setAttribute("aria-label", label);
    track.setAttribute("aria-valuemin", "0");
    track.setAttribute("aria-valuemax", "100");
    track.setAttribute("aria-valuenow", String(percent));
    track.setAttribute("aria-valuetext", percent + "%，" + status);
  }


  const $ = id => document.getElementById(id);
  const root = document.documentElement;
  const THEME_KEY = 'polaris.theme.v1';
  const systemTheme = matchMedia('(prefers-color-scheme: dark)');
  const params = new URLSearchParams(location.search);
  let manualTheme = false, busy = false, config, demo;
  function escapeHtml(value) {
    return String(value ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;");
  }
  function applyTheme(choice, persist) {
    const light = choice === "light";
    root.dataset.theme = choice;
    $("theme").setAttribute("aria-label", light ? "切换深色主题" : "切换浅色主题");
    $("theme-icon").setAttribute("href", light ? "#i-moon" : "#i-sun");
    $("theme-label").textContent = light ? "深色" : "浅色";
    $("footer-mode").textContent = (light ? "Lunar Day" : "Obsidian Night")
      + " · Astral Dream V1.0";
    if (persist) {
      manualTheme = true;
      try { sessionStorage.setItem(THEME_KEY, choice); } catch {}
    }
  }
  function initialTheme() {
    const queryTheme = new URLSearchParams(location.search).get("theme");
    if (queryTheme === "dark" || queryTheme === "light") {
      manualTheme = true;
      return queryTheme;
    }
    try {
      const saved = sessionStorage.getItem(THEME_KEY);
      if (saved === "dark" || saved === "light") {
        manualTheme = true;
        return saved;
      }
    } catch {}
    return systemTheme.matches ? "dark" : "light";
  }
  function finite(value) { return value !== null && value !== undefined && Number.isFinite(Number(value)); }
  function fmtBytes(value) {
    if (!finite(value)) return "—";
    const units = ["B","KiB","MiB","GiB","TiB"]; let n = Number(value); let i = 0;
    while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
    return n.toFixed(i === 0 ? 0 : 1) + " " + units[i];
  }
  function fmtMonthly(value) {
    if (!finite(value)) return "—";
    const n = Number(value);
    if (n >= 1e12) return (n / 1e12).toFixed(2) + " TB";
    if (n >= 1e9) return (n / 1e9).toFixed(n >= 1e11 ? 0 : 1) + " GB";
    if (n >= 1e6) return (n / 1e6).toFixed(1) + " MB";
    if (n >= 1e3) return (n / 1e3).toFixed(1) + " KB";
    return Math.round(n) + " B";
  }
  function fmtQuotaSize(value) {
    if (!finite(value) || Number(value) <= 0) return "—";
    const n = Number(value);
    if (n >= 1e12) return (n / 1e12).toFixed(2) + " TB";
    if (n >= 1e9) return (n / 1e9).toFixed(n >= 1e11 ? 0 : 1) + " GB";
    return fmtMonthly(n);
  }
  function fmtRate(value) { return finite(value) ? fmtBytes(value) + "/s" : "—"; }
  function fmtBandwidth(value) {
    if (!finite(value) || Number(value) <= 0) return "未提供";
    const units = [["Gbps", 1e9], ["Mbps", 1e6], ["Kbps", 1e3], ["bps", 1]];
    const selected = units.find((entry) => Number(value) >= entry[1]) || ["bps", 1];
    return String(Number((Number(value) / selected[1]).toFixed(1))) + " " + selected[0];
  }
  function fmtRunLimit(seconds) {
    if (!finite(seconds) || Number(seconds) <= 0) return "未提供";
    const total = Math.floor(Number(seconds));
    if (total >= 3600) return String(Number((total / 3600).toFixed(1))) + " h";
    if (total >= 60) return String(Number((total / 60).toFixed(1))) + " min";
    return total + " s";
  }
  function fmtPct(value) { return finite(value) ? Number(value).toFixed(1) + "%" : "—"; }
  function fmtDuration(seconds) {
    if (!finite(seconds)) return "—";
    let s = Math.max(0, Math.floor(Number(seconds)));
    const d = Math.floor(s / 86400); s %= 86400;
    const h = Math.floor(s / 3600); s %= 3600;
    const m = Math.floor(s / 60); s %= 60;
    return (d ? d + "d " : "") + h + "h " + m + "m " + s + "s";
  }
  function fmtTime(value) {
    if (!value) return "—";
    const date = new Date(value);
    return Number.isFinite(date.getTime()) ? date.toLocaleString() : "—";
  }
  function fmtTimeShort(value) {
    const at = new Date(value);
    return Number.isFinite(at.getTime()) ? at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "";
  }
  function capacityNote(resource) {
    return resource ? fmtBytes(resource.used_bytes) + " / " + fmtBytes(resource.total_bytes) : "";
  }
  function latencyFeedback(ms, warnMs, highMs, probeLabel) {
    const warn = finite(warnMs) && Number(warnMs) > 0 ? Number(warnMs) : 100;
    const high = finite(highMs) && Number(highMs) > warn ? Number(highMs) : Math.max(200, warn * 2);
    const prefix = probeLabel ? probeLabel + " · " : "";
    if (!finite(ms)) return { level: "missing", text: "未测得", title: prefix + "暂无有效往返时延 RTT 样本" };
    const n = Number(ms);
    const level = n >= high ? "high" : n >= warn ? "warning" : "normal";
    const desc = level === "high" ? "延迟严重（≥" + high + " ms）"
      : level === "warning" ? "延迟较高（≥" + warn + " ms）"
      : "延迟正常（<" + warn + " ms）";
    return { level, text: n.toFixed(1) + " ms", title: prefix + desc };
  }
  function lossFeedback(pct) {
    if (!finite(pct)) return { level: "missing", text: "未测得", title: "探测丢包率；暂无有效样本（与 TCP 重传率不同）" };
    const n = Number(pct);
    const level = n >= 5 ? "high" : n >= 1 ? "warning" : "normal";
    const desc = level === "high" ? "丢包严重（≥5%）" : level === "warning" ? "存在丢包（≥1%）" : "丢包正常";
    return { level, text: fmtPct(n), title: "探测丢包率：" + desc + "（与 TCP 重传率不同）" };
  }
  function rateFeedback(bytesPerSec, bandwidthBps, utilPercent, dirLabel) {
    if (!finite(bytesPerSec)) return { level: "normal", title: dirLabel + "速率暂无有效采样" };
    if (!finite(bandwidthBps) || Number(bandwidthBps) <= 0 || !finite(utilPercent)) {
      return { level: "normal", title: dirLabel + "实时速率（未配置可靠带宽上限）" };
    }
    const util = Number(utilPercent);
    const level = util >= 90 ? "high" : util >= 80 ? "warning" : "normal";
    const desc = level === "high" ? "接近满载" : level === "warning" ? "占用较高" : "正常";
    return {
      level,
      title: dirLabel + "占用 " + util.toFixed(1) + "% · " + desc + "（可用带宽 " + fmtBandwidth(bandwidthBps) + "）"
    };
  }
  function renderOs(system, prefix = "") {
    const os = system && typeof system.os === "string" ? system.os : "";
    const arch = system && typeof system.architecture === "string" ? system.architecture : "";
    $(prefix + "os-inline").textContent = [os, arch].filter(Boolean).join(" · ") || "—";
    const brand = /ubuntu/i.test(os) ? "ubuntu"
      : /debian/i.test(os) ? "debian" : /windows/i.test(os) ? "windows" : /linux/i.test(os) ? "linux" : "";
    const icon = $(prefix + "os-logo");
    icon.toggleAttribute("hidden", !brand);
    if (brand) icon.firstElementChild.setAttribute("href", "#os-" + brand);
    else icon.firstElementChild.removeAttribute("href");
  }
  $("theme").addEventListener("click", () => applyTheme(root.dataset.theme === "dark" ? "light" : "dark", true));
  systemTheme.addEventListener("change", (event) => {
    if (!manualTheme) applyTheme(event.matches ? "dark" : "light", false);
  });
  function bindDetails(button) {
    button.addEventListener("click", () => {
      const details = $(button.getAttribute("aria-controls"));
      details.hidden = !details.hidden;
      button.setAttribute("aria-expanded", String(!details.hidden));
      button.firstElementChild.textContent = details.hidden ? "详情" : "收起";
    });
  }
  
  function compactMinutes(value) {
    if (value > 0 && value < 1) return "<1m";
    const minutes = Math.floor(value);
    const hours = Math.floor(minutes / 60);
    return hours ? hours + "h " + String(minutes % 60).padStart(2, "0") + "m" : minutes + "m";
  }
  function setAxis(axis, number, percent, caption, role) {
    const value = axis.querySelector(".axis-number");
    value.classList.toggle("empty", percent === null);
    value.lastElementChild.textContent = number;
    const track = axis.querySelector(".axis-track");
    track.classList.toggle("empty", percent === null);
    track.firstElementChild.style.width = (percent ?? 0) + "%";
    if (percent === null) {
      for (const key of ["role", "aria-label", "aria-valuemin", "aria-valuemax", "aria-valuenow"]) track.removeAttribute(key);
    } else {
      track.setAttribute("role", role);
      track.setAttribute("aria-label", axis.querySelector(".axis-title").textContent.trim());
      track.setAttribute("aria-valuemin", "0");
      track.setAttribute("aria-valuemax", "100");
      track.setAttribute("aria-valuenow", String(percent));
    }
    axis.querySelector(".axis-sub").textContent = caption;
  }
  const historyTime = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Tokyo", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  });
  const historyDate = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Tokyo", month: "2-digit", day: "2-digit",
  });
  const sampleTime = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Tokyo", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
  });
  function bindCardHistory(card, id, read) {
    const panel = $(id + "-history");
    const button = card.querySelector(".history-toggle");
    let range = "6";
    let pinnedAt = null;
    const visible = { cpu: true, ram: true };

    function skeleton() {
      panel.innerHTML = '<div class="history-head"><span>资源变化趋势</span>'
        + '<div class="history-head-actions">'
        + '<button type="button" class="history-latest" hidden>回到最新</button>'
        + '<select aria-label="历史时间范围"><option value="1">1 小时</option>'
        + '<option value="3">3 小时</option><option value="6">6 小时</option>'
        + '</select></div></div><p class="history-notice" role="status" hidden></p>'
        + '<div class="history-plot" aria-busy="false"></div>';
      const select = panel.querySelector("select");
      select.value = range;
      select.addEventListener("change", () => {
        range = select.value;
        pinnedAt = null;
        void load();
      });
      panel.querySelector(".history-latest").addEventListener("click", () => {
        pinnedAt = null;
        void load();
      });
    }

    function empty(message) {
      const body = panel.querySelector(".history-plot");
      const latestBtn = panel.querySelector(".history-latest");
      if (latestBtn) latestBtn.hidden = true;
      body.innerHTML = '<div class="history-empty" role="status"></div>';
      body.firstElementChild.textContent = message;
    }

    function percentage(point, key) {
      if (point.status !== "online" && point.status !== "degraded") return null;
      if (key === "cpu") return validPercent(point.cpu_percent);
      if (Number.isFinite(point.ram_percent)) return validPercent(point.ram_percent);
      const used = point.ram_used_bytes;
      const total = point.ram_total_bytes;
      return Number.isFinite(used) && Number.isFinite(total) && total > 0
        ? validPercent(used / total * 100) : null;
    }

    function render(data) {
      const body = panel.querySelector(".history-plot");
      const notice = panel.querySelector(".history-notice");
      const latestBtn = panel.querySelector(".history-latest");
      notice.hidden = data.runUnavailable !== true;
      notice.textContent = notice.hidden ? "" : "最近运行记录暂不可用 · 已显示最近 6 小时";
      const minTime = Date.parse(data.from), maxTime = Date.parse(data.to);
      const points = Array.isArray(data?.points) ? data.points : [];
      const values = points.filter((point) => typeof point?.at === "string").map((point) => ({
        at: Date.parse(point.at),
        gap: point.gapBefore === true,
        cpu: percentage(point, "cpu"),
        ram: percentage(point, "ram"),
        ramBytes: finite(point.ram_used_bytes) ? Number(point.ram_used_bytes) : null,
      })).filter((point) => point.at >= minTime && point.at <= maxTime).sort((left, right) => left.at - right.at);
      const lastSample = values.findLast((point) => point.cpu !== null || point.ram !== null);
      if (!lastSample || maxTime <= minTime) {
        empty("暂无历史采样");
        return;
      }
      if (pinnedAt !== null && (pinnedAt < minTime || pinnedAt > maxTime)) pinnedAt = null;
      const X = 34, W = 354, Y = 126, H = 100;
      const span = maxTime - minTime;
      const x = (at) => X + (at - minTime) / span * W;
      const y = (value) => Y - value / 100 * H;
      const pct = (value) => value.toFixed(1) + "%";
      const color = (key, value) => "var(--chart-" + (value >= 90 ? "risk" : value >= 80 ? "warm" : key) + ")";
      const series = [
        { key: "cpu", name: "CPU", values: values.map((point) => point.cpu) },
        { key: "ram", name: "内存", values: values.map((point) => point.ram) },
      ];
      const stats = series.map((entry) => {
        const valid = entry.values.map((value, index) => ({ value, index }))
          .filter(({ value }) => value !== null);
        return {
          ...entry,
          avg: valid.reduce((sum, { value }) => sum + value, 0) / Math.max(1, valid.length),
          max: valid.length ? Math.max(...valid.map(({ value }) => value)) : null,
          index: valid.length ? valid.reduce((best, item) => item.value > best.value ? item : best).index : -1,
          count: valid.length,
        };
      });
      const interval = Number.isFinite(data.sampleIntervalSeconds) && data.sampleIntervalSeconds > 0
        ? data.sampleIntervalSeconds * 1000 : 0;
      function segments(key) {
        const result = [];
        let run = [];
        let previousAt = null;
        for (const point of values) {
          const value = point[key];
          const discontinuous = point.gap || (previousAt !== null && interval > 0 && point.at - previousAt > interval * 1.5);
          if (value === null || discontinuous) {
            if (run.length) result.push(run);
            run = [];
          }
          if (value !== null) run.push({ value, at: point.at });
          previousAt = point.at;
        }
        if (run.length) result.push(run);
        return result;
      }
      function line(run) {
        return run.map((point, index) => (index ? "L" : "M") + x(point.at).toFixed(2) + " " + y(point.value).toFixed(2)).join(" ");
      }
      const runs = Object.fromEntries(series.map((entry) => [entry.key, segments(entry.key)]));
      const defs = series.map(({ key }) =>
        '<linearGradient id="veil-' + id + '-' + key + '" gradientUnits="userSpaceOnUse" x1="0" y1="26" x2="0" y2="126">'
        + '<stop offset="0" stop-color="var(--chart-' + key + ')" stop-opacity=".22"/>'
        + '<stop offset="1" stop-color="var(--chart-' + key + ')" stop-opacity="0"/></linearGradient>'
        + '<linearGradient id="risk-' + id + '-' + key + '" gradientUnits="userSpaceOnUse" x1="0" y1="126" x2="0" y2="26">'
        + '<stop offset="0" stop-color="var(--chart-' + key + ')"/>'
        + '<stop offset=".79" stop-color="var(--chart-' + key + ')"/>'
        + '<stop offset=".85" stop-color="var(--chart-warm)"/>'
        + '<stop offset=".90" stop-color="var(--chart-risk)"/>'
        + '<stop offset="1" stop-color="var(--chart-risk)"/></linearGradient>').join("");
      const labels = [minTime, minTime + span / 2, maxTime];
      const activeSeries = series.filter((entry) => visible[entry.key]);
      const peaks = stats.filter((entry) => entry.index >= 0 && visible[entry.key]);
      const close = peaks.length === 2
        && Math.abs(x(values[peaks[0].index].at) - x(values[peaks[1].index].at)) < 55
        && Math.abs(y(peaks[0].max) - y(peaks[1].max)) < 20;
      body.innerHTML = '<div class="history-summary">' + stats.map((entry) =>
        '<div class="history-stat" data-series="' + entry.key + '" data-dim="' + String(!visible[entry.key]) + '">'
        + '<div class="history-stat-head" data-ink="var(--chart-' + entry.key + ')">' + entry.name + '</div>'
        + '<div class="history-stat-values"><div><small>平均</small><strong>' + (entry.count ? pct(entry.avg) : "—") + '</strong></div>'
        + '<div><small>峰值</small><strong data-ink="' + (entry.count ? color(entry.key, entry.max) : "var(--muted)") + '">'
        + (entry.count ? pct(entry.max) : "—") + '</strong></div></div></div>').join("")
        + '</div><div class="history-readout"><div><small>时间 · JST</small><time></time><span class="date"></span></div>'
        + '<div><small data-ink="var(--chart-cpu)">CPU</small><strong data-read="cpu"></strong></div>'
        + '<div><small data-ink="var(--chart-ram)">内存</small><strong data-read="ram"></strong></div></div>'
        + '<svg viewBox="0 0 400 150" tabindex="0" role="img" aria-label="实际资源历史趋势，CPU 实线，内存虚线，缺口未连接，可使用方向键或滑动查看"><defs>' + defs + '</defs>'
        + '<g class="chart-grid">' + [0, 25, 50, 75, 100].map((level) =>
          '<path d="M' + X + ' ' + y(level) + 'H388"/><text x="0" y="' + (y(level) + 3) + '">' + level + '%</text>').join("") + '</g>'
        + activeSeries.slice().reverse().map((entry) => runs[entry.key].filter((run) => run.length > 1).map((run) =>
          '<path d="' + line(run) + ' L' + x(run[run.length - 1].at).toFixed(2) + ' ' + Y + ' L'
          + x(run[0].at).toFixed(2) + ' ' + Y + ' Z" fill="url(#veil-' + id + '-' + entry.key + ')"/>').join("")).join("")
        + activeSeries.map((entry) => runs[entry.key].map((run) => run.length === 1
          ? '<circle class="history-point" cx="' + x(run[0].at) + '" cy="' + y(run[0].value) + '" r="2" fill="' + color(entry.key, run[0].value) + '"/>'
          : '<path class="chart-' + entry.key + '" data-stroke="url(#risk-' + id + '-' + entry.key + ')" d="' + line(run) + '"/>').join("")).join("")
        + peaks.map((entry, idx) => {
          const point = values[entry.index];
          const py = y(entry.max);
          const labelY = close && idx === 1 ? Math.min(122, py + 15) : Math.max(14, py - 8);
          const peakLabel = '<text class="history-peak" x="' + Math.max(48, Math.min(372, x(point.at)))
            + '" y="' + labelY + '" text-anchor="middle" fill="' + color(entry.key, entry.max) + '">' + pct(entry.max) + '</text>';
          return '<circle cx="' + x(point.at) + '" cy="' + py + '" r="3" fill="' + color(entry.key, entry.max)
            + '" class="history-point"/>' + peakLabel;
        }).join("")
        + '<g class="chart-label">' + labels.map((at, position) => {
          const text = historyDate.format(minTime) !== historyDate.format(maxTime)
            ? historyDate.format(at) + " " + historyTime.format(at) : historyTime.format(at);
          return '<text x="' + x(at) + '" y="143" text-anchor="' + ["start", "middle", "end"][position] + '">' + text + '</text>';
        }).join("") + '</g><path class="history-cursor" d=""/>'
        + '<circle class="history-point cursor-cpu" r="4"/><circle class="history-point cursor-ram" r="4"/></svg>'
        + '<input type="range" class="history-slider" min="0" max="' + span + '" step="1" aria-label="选择实际时间">'
        + '<div class="history-help cursor-help"></div>'
        + '<div class="history-legend">'
        + '<button type="button" class="legend-toggle" data-toggle="cpu" aria-pressed="' + String(visible.cpu) + '"><i class="cpu-line"></i>CPU</button>'
        + '<button type="button" class="legend-toggle" data-toggle="ram" aria-pressed="' + String(visible.ram) + '"><i class="ram-line"></i>内存</button>'
        + '<span class="history-hint">暖金 / 玫红：≥80% / ≥90%</span></div>';
      const svg = body.querySelector("svg");
      for (const e of body.querySelectorAll("[data-ink]")) e.style.color = e.dataset.ink;
      for (const e of body.querySelectorAll("[data-stroke]")) e.style.stroke = e.dataset.stroke;
      const readout = body.querySelector(".history-readout");
      const slider = body.querySelector(".history-slider");
      const time = body.querySelector("time");
      const date = body.querySelector(".date");
      const help = body.querySelector(".cursor-help");
      const tolerance = Math.min(150_000, Math.max(15_000, interval / 2));
      const keyboardStep = Math.max(1, Math.round(Math.min(60_000, interval || 60_000, span / 60)));
      let currentAt = pinnedAt ?? lastSample.at;

      function syncPinnedUi() {
        const isPinned = pinnedAt !== null;
        readout.dataset.pinned = String(isPinned);
        if (latestBtn) latestBtn.hidden = !isPinned;
      }

      function select(target, pin) {
        const at = Math.max(minTime, Math.min(maxTime, Math.round(target)));
        currentAt = at;
        if (pin === true) pinnedAt = Math.abs(at - lastSample.at) <= tolerance ? null : at;
        else if (pin === false) pinnedAt = null;
        syncPinnedUi();
        slider.value = at - minTime;
        time.textContent = historyTime.format(at);
        time.dateTime = new Date(at).toISOString();
        date.textContent = historyDate.format(at);
        const samples = [];
        for (const entry of series) {
          const run = runs[entry.key].find((segment) => at >= segment[0].at && at <= segment.at(-1).at);
          const near = run?.reduce((best, point) => Math.abs(point.at - at) < Math.abs(best.at - at) ? point : best);
          const sample = near && Math.abs(near.at - at) <= tolerance ? near : null;
          const value = sample?.value ?? null;
          const readEl = body.querySelector('[data-read="' + entry.key + '"]');
          const dot = svg.querySelector(".cursor-" + entry.key);
          if (value === null && entry.key === "ram") {
            const rawNear = values.reduce((best, point) =>
              !best || Math.abs(point.at - at) < Math.abs(best.at - at) ? point : best, null);
            const rawBytes = rawNear && Math.abs(rawNear.at - at) <= tolerance ? rawNear.ramBytes : null;
            readEl.textContent = rawBytes !== null ? fmtBytes(rawBytes) : "—";
            readEl.style.color = rawBytes !== null ? "var(--chart-ram)" : "var(--muted)";
            readEl.title = rawBytes !== null ? "历史内存总容量未知，仅展示实测占用字节数" : "";
            dot.style.display = "none";
          } else {
            readEl.textContent = value === null ? "—" : pct(value);
            readEl.style.color = value === null ? "var(--muted)" : color(entry.key, value);
            readEl.title = "";
            dot.style.display = sample && visible[entry.key] ? "" : "none";
            if (sample) {
              samples.push([entry.name, sample.at]);
              dot.setAttribute("cx", x(sample.at));
              dot.setAttribute("cy", y(value));
              dot.setAttribute("fill", color(entry.key, value));
            }
          }
        }
        svg.querySelector(".history-cursor").setAttribute("d", "M" + x(at) + " 19V126");
        const stamp = (t) => historyDate.format(t) + " " + sampleTime.format(t);
        const reading = !samples.length ? "该时刻无采样（断采）" : samples.length === 2 && samples[0][1] === samples[1][1]
          ? "资源采样 " + stamp(samples[0][1])
          : samples.map(([name, sampledAt]) => name + " 采样 " + stamp(sampledAt)).join(" · ");
        help.textContent = reading + (pinnedAt !== null ? " · 已锁定时间点" : " · 悬停预览 / 点击锁定 / 拖动游标");
        slider.setAttribute("aria-valuetext", stamp(at) + " JST，" + reading + "，CPU "
          + body.querySelector('[data-read="cpu"]').textContent + "，内存 " + body.querySelector('[data-read="ram"]').textContent);
      }

      function pointerTime(event) {
        const matrix = svg.getScreenCTM();
        if (!matrix) return null;
        const point = new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix.inverse());
        return minTime + Math.max(0, Math.min(W, point.x - X)) / W * span;
      }

      svg.addEventListener("pointerdown", (event) => {
        const t = pointerTime(event);
        if (t === null) return;
        select(t, true);
        if (event.pointerType !== "mouse") svg.setPointerCapture(event.pointerId);
      });
      svg.addEventListener("pointermove", (event) => {
        if (event.pointerType === "mouse") {
          const t = pointerTime(event);
          if (t !== null) select(t);
        } else if (svg.hasPointerCapture(event.pointerId)) {
          const t = pointerTime(event);
          if (t !== null) select(t, true);
        }
      });
      svg.addEventListener("pointerleave", (event) => {
        if (event.pointerType === "mouse") select(pinnedAt ?? lastSample.at);
      });
      function onKeyStep(event) {
        if (event.key === "Home") { event.preventDefault(); select(minTime, true); return; }
        if (event.key === "End") { event.preventDefault(); select(lastSample.at, false); return; }
        const direction = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[event.key];
        if (!direction) return;
        event.preventDefault();
        select(currentAt + direction * keyboardStep, true);
      }
      svg.addEventListener("keydown", onKeyStep);
      slider.addEventListener("input", () => select(minTime + Number(slider.value), true));
      slider.addEventListener("keydown", onKeyStep);
      for (const toggle of body.querySelectorAll(".legend-toggle")) {
        toggle.addEventListener("click", () => {
          const key = toggle.dataset.toggle;
          const other = key === "cpu" ? "ram" : "cpu";
          if (visible[key] && !visible[other]) return;
          visible[key] = !visible[key];
          render(data);
        });
      }
      select(currentAt);
    }

    function load() {
      const data = read();
      if (!data || !data.points.length) return empty("暂无历史采样");
      const from = Math.max(Date.parse(data.from), Date.parse(data.to) - Number(range) * 3600000);
      render({ ...data, from: new Date(from).toISOString() });
    }
    function close() {
      panel.hidden = true;
      pinnedAt = null;
      panel.replaceChildren();
      button.setAttribute("aria-expanded", "false");
    }
    button.addEventListener("click", () => {
      if (panel.hidden) {
        panel.hidden = false;
        button.setAttribute("aria-expanded", "true");
        skeleton();
        void load();
      } else close();
    });
    return () => { if (!panel.hidden) load(); };
  }
  function hardwareKind(star) {
    const type = star && typeof star.type === "string" ? star.type.toLowerCase() : "";
    if (type.includes("gpu")) return "gpu";
    if (type.includes("elastic")) return "elastic";
    if (type.includes("asset")) return "asset";
    return "vps";
  }
  function renderHardware(snapshot, grid) {
    const system = snapshot && snapshot.system && typeof snapshot.system === "object" ? snapshot.system : null;
    const ram = snapshot && snapshot.memory && snapshot.memory.ram;
    const disk = snapshot.disk[0];
    const kind = hardwareKind(snapshot && snapshot.star);
    const vcpu = system && finite(system.vcpu_count) && Number(system.vcpu_count) > 0 ? Math.floor(Number(system.vcpu_count)) : null;
    const logical = system && finite(system.logical_processors) && Number(system.logical_processors) > 0 ? Math.floor(Number(system.logical_processors)) : null;
    const cpuModel = system && typeof system.cpu_model === "string" && system.cpu_model.trim() ? system.cpu_model.trim() : null;
    const gpuModel = system && typeof system.gpu_model === "string" && system.gpu_model.trim() ? system.gpu_model.trim() : null;
    const cpuSpec = kind === "gpu"
      ? {
        icon: "cpu",
        value: cpuModel || "未提供",
        label: "CPU",
        title: cpuModel ? "操作系统识别的 CPU 型号" : "未取得可信的 CPU 型号",
      }
      : {
        icon: "cpu",
        value: vcpu !== null ? String(vcpu) : logical !== null ? String(logical) : "未提供",
        label: vcpu !== null ? "vCPU" : logical !== null ? "逻辑处理器" : "处理器",
        title: vcpu !== null ? "可信节点配置的 vCPU 数量"
          : logical !== null ? "操作系统调度可见的逻辑处理器数量，不等同于套餐 vCPU"
          : "未取得可信的处理器数量",
      };
    const ramSpec = {
      icon: "ram",
      value: ram && finite(ram.total_bytes) && Number(ram.total_bytes) > 0 ? fmtBytes(ram.total_bytes) : "未提供",
      label: "内存容量",
      title: "操作系统实际识别容量，非套餐标称值",
    };
    const diskSpec = {
      icon: "disk",
      value: disk && finite(disk.total_bytes) && Number(disk.total_bytes) > 0 ? fmtBytes(disk.total_bytes) : "未提供",
      label: kind === "vps" ? "磁盘容量" : "存储容量",
      title: disk ? "磁盘聚合容量" : "未取得磁盘容量",
    };
    let specs;
    if (kind === "gpu") {
      specs = [
        cpuSpec,
        ramSpec,
        {
          icon: "gpu",
          value: gpuModel || "未提供",
          label: "GPU",
          title: gpuModel ? "可信节点配置或系统识别的 GPU 型号" : "未取得可信的 GPU 型号",
        },
        {
          icon: "vram",
          value: system && finite(system.gpu_memory_bytes) && Number(system.gpu_memory_bytes) > 0
            ? fmtBytes(system.gpu_memory_bytes) : "未提供",
          label: "显存容量",
          title: "系统识别的显存容量",
        },
      ];
    } else if (kind === "elastic") {
      specs = [
        cpuSpec,
        ramSpec,
        diskSpec,
        {
          icon: "clock",
          value: system && finite(system.single_run_limit_seconds) && Number(system.single_run_limit_seconds) > 0
            ? fmtRunLimit(system.single_run_limit_seconds) : "未提供",
          label: "单次上限",
          sub: "理论能力",
          title: "可信节点配置的理论单次运行上限，非实时剩余生命周期",
        },
      ];
    } else if (kind === "asset") {
      specs = [
        cpuSpec,
        ramSpec,
        diskSpec,
        {
          icon: "bandwidth",
          value: fmtBandwidth(system && system.nominal_bandwidth_bps),
          label: "标称带宽",
          title: "套餐标称带宽，非实际网络速率，也不代表 VPN 或代理功能已经部署",
        },
      ];
    } else {
      specs = [cpuSpec, ramSpec, { ...diskSpec, label: "磁盘容量" }];
    }

    grid.style.setProperty("--spec-count", String(specs.length));
    grid.replaceChildren(...specs.map((spec) => {
      const tile = document.createElement("div");
      tile.className = "hardware-tile";
      tile.title = spec.title;
      tile.setAttribute("aria-label", spec.title + "：" + spec.value);
      tile.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-' + spec.icon + '"/></svg><strong>' + escapeHtml(spec.value) + '</strong><small>' + escapeHtml(spec.label) + '</small>'
        + (spec.sub ? '<span class="spec-sub">' + escapeHtml(spec.sub) + '</span>' : '');
      return tile;
    }));
  }
async function get(path) {
  const r=await fetch(path,{mode:'same-origin',cache:'no-store',redirect:'error',signal:AbortSignal.timeout(10000)});
  if(!r.ok) throw new Error('Unavailable');
  return r.json();
}

// Projection-only host. Local per-card IDs never contain upstream identifiers.
const labels = {online:'在线',offline:'离线',stale:'数据过期',unknown:'未知',degraded:'异常',paused:'已暂停',released:'已释放',stopped:'已关机'};
const quotaDirectionTitles = {both:'本月双向额度',tx:'本月上行额度',rx:'本月下行额度'};
const cards = new Map();
let nextCard = 0;
function mount(wayfarer) {
  const card = $(wayfarer ? 'wayfarer' : 'permanent').content.firstElementChild.cloneNode(true);
  const id = 'card-' + (++nextCard);
  const prefix = id + '-';
  for(const attr of ['id','aria-labelledby','aria-controls']) {
    for(const el of [card,...card.querySelectorAll('['+attr+']')]) {
      if (el.hasAttribute(attr)) el.setAttribute(attr,prefix+el.getAttribute(attr));
    }
  }
  $('nodes').append(card);
  const at = x => $(prefix+x);
  const write = (x,v) => {at(x).textContent=v};
  const put = (key,v) => {card.querySelector('[data-field="'+key+'"]').textContent=v};
  const inspect = (key,v) => {card.querySelector('[data-detail="'+key+'"]').textContent=v};
  const metric = key => card.querySelector('[data-resource="'+key+'"]');
  bindDetails(at(wayfarer?'details-toggle':'node-details-toggle'));
  let history;
  const redraw = bindCardHistory(card,id,()=>history);
  const enabled = new Set(config.metrics || ['cpu','ram','disk','network','uptime']);
  metric('cpu').hidden=!enabled.has('cpu');
  metric('ram').hidden=!enabled.has('ram');
  metric('disk').hidden=!enabled.has('disk');
  for(const row of card.querySelectorAll('.node-rows .node-row')) {
    if (row.id === prefix + 'loss-row') continue;
    row.hidden = !enabled.has(row.dataset.metric || 'network');
  }
  function renderQuotaMail(n, known) {
    const mailRow = at('quota-mail');
    const mailText = at('quota-notify');
    const provider = n.mailLabel || '邮件';
    const state = n.quota_mail_state;
    if (!state && !n.mailLabel) {
      mailRow.hidden = true;
      return;
    }
    mailRow.hidden = false;
    mailRow.dataset.mail = state || 'unknown';
    const suffix = demo ? '（示例）' : '';
    const sentTime = n.quota_mail_at ? ' · ' + fmtTimeShort(n.quota_mail_at) : '';
    if (state === 'sent') {
      mailText.textContent = provider + '提醒 · 已提交发送' + sentTime + suffix;
      mailRow.title = '已获 SMTP 服务器接收确认（仅预警通知，未限制网速或流量）';
    } else if (state === 'pending') {
      mailText.textContent = provider + '提醒 · 待发送' + suffix;
      mailRow.title = '已达预警线，正在提交邮件提醒（仅预警通知，未限制网速或流量）';
    } else if (state === 'failed') {
      mailText.textContent = provider + '提醒 · 发送失败（将重试）' + suffix;
      mailRow.title = '最近一次 SMTP 提交失败，将在冷却期后自动重试';
    } else if (state === 'unconfigured') {
      mailText.textContent = provider + '提醒 · 未配置发件通道';
      mailRow.title = '已达预警线，但当前未配置 SMTP 发件环境变量';
    } else if (state === 'idle' || known) {
      mailText.textContent = provider + '提醒 · 未触发';
      mailRow.title = '达到预警线时发送邮件提醒，不限制网速或流量';
    } else {
      mailText.textContent = provider + '提醒 · 状态未知';
      mailRow.title = '尚无有效月度用量样本，无法判断提醒状态';
    }
  }
  function render(n) {
    const status = Object.hasOwn(labels,n.status) ? n.status : 'unknown';
    const live = status === 'online' || status === 'degraded';
    const availability = live ? 'current' : status === 'stale' ? 'stale' : status==='offline'||status==='released' ? 'offline' : 'unknown';
    const badge = card.querySelector('.badge');
    badge.className = 'badge '+status;
    badge.lastElementChild.textContent = labels[status];
    card.querySelector('h2').textContent = n.name;
    const flag = at('country-flag');
    flag.hidden = !/^[A-Z]{2}$/.test(n.flag);
    flag.className='country-text';
    flag.textContent = flag.hidden?'':String.fromCodePoint(...Array.from(n.flag,c=>c.charCodeAt(0)+127397));
    if (!flag.hidden) flag.setAttribute('aria-label',n.flag);
    else flag.removeAttribute('aria-label');
    const subtitle = [wayfarer?'旅星':'',n.group,n.region].filter(Boolean).join(' · ');
    at('node-region').hidden=!subtitle;
    write('node-region',subtitle);
    const ram = n.memory.ram, disk = n.disk[0], net = n.network;
    renderOs(n.system,prefix);
    const atTime = fmtTimeShort(n.updatedAt);
    write(wayfarer?'age':'status-age',n.updatedAt && atTime?'采样 · '+atTime:'暂无样本');
    const txFb = rateFeedback(live ? net.tx_bytes_per_second : null, net.bandwidth_up_bps, net.tx_util_percent, '上行');
    const rxFb = rateFeedback(live ? net.rx_bytes_per_second : null, net.bandwidth_down_bps, net.rx_util_percent, '下行');
    for (const [channel, fb] of [['tx', txFb], ['rx', rxFb]]) {
      write(channel+'-rate-top', live?fmtRate(net[channel+'_bytes_per_second']):'—');
      const wrap = at(channel+'-rate-wrap');
      wrap.dataset.level = live ? fb.level : 'normal';
      wrap.title = fb.title;
      write(channel+'-total-top',fmtBytes(net[channel+'_bytes_total']));
    }
    const latFb = latencyFeedback(live ? net.latency_ms : null, n.latency_warn_ms, n.latency_high_ms, n.probeLabel);
    const latEl = at('latency-value');
    latEl.textContent = latFb.text;
    latEl.dataset.missing = String(latFb.level === 'missing');
    latEl.dataset.level = latFb.level;
    latEl.title = latFb.title;

    const lossRow = at('loss-row');
    const showLoss = enabled.has('network') && n.packetLoss === true;
    lossRow.hidden = !showLoss;
    const lossFb = lossFeedback(live ? net.loss_percent : null);
    if (showLoss) {
      const lossEl = at('loss-value');
      lossEl.textContent = lossFb.text;
      lossEl.dataset.missing = String(lossFb.level === 'missing');
      lossEl.dataset.level = lossFb.level;
      lossEl.title = lossFb.title;
    }

    const monthKnown = live && finite(net.month_tx_bytes) && finite(net.month_rx_bytes);
    write('tx-month', live ? fmtMonthly(net.month_tx_bytes) : '—');
    write('rx-month', live ? fmtMonthly(net.month_rx_bytes) : '—');
    const monthPair = at('month-traffic-pair');
    monthPair.dataset.missing = String(!monthKnown);
    monthPair.title = monthKnown
      ? (net.month_period ? '计费周期 ' + net.month_period : '计费周期') + (net.month_partial ? ' · 仅含已观测增量' : ' · 按计费周期统计')
      : '暂无本计费周期统计基线';

    if(!wayfarer){
      const block = at('quota-block');
      const hasQuota = enabled.has('network') && finite(n.quota_bytes) && Number(n.quota_bytes) > 0;
      block.hidden = !hasQuota;
      if(hasQuota){
        const dir = n.quota_direction || 'both';
        const limit = Number(n.quota_bytes);
        const warnPct = finite(n.quota_warn_percent) ? Number(n.quota_warn_percent) : 80;
        const used = !live ? null
          : dir === 'tx' ? (finite(net.month_tx_bytes) ? Number(net.month_tx_bytes) : null)
          : dir === 'rx' ? (finite(net.month_rx_bytes) ? Number(net.month_rx_bytes) : null)
          : (monthKnown ? Number(net.month_tx_bytes) + Number(net.month_rx_bytes) : null);
        const known = used !== null;
        const pct = known ? used / limit * 100 : null;
        const state = !known ? 'unknown' : pct >= 95 ? 'high' : pct >= warnPct ? 'warning' : 'normal';
        block.dataset.state = state;
        write('quota-title', quotaDirectionTitles[dir] || '本月流量额度');
        write('quota-used', (known ? fmtQuotaSize(used) : '—') + ' / ' + fmtQuotaSize(limit));
        const partialTag = net.month_partial ? '（部分时段）' : '';
        write('quota-state', !known ? '暂无有效用量'
          : state === 'high' ? fmtPct(pct) + ' · 接近额度上限' + partialTag
          : state === 'warning' ? fmtPct(pct) + ' · 已达提醒线' + partialTag
          : fmtPct(pct) + ' 已使用' + partialTag);
        write('quota-threshold', warnPct + '% · ' + fmtQuotaSize(limit * warnPct / 100) + ' 提醒');
        at('quota-fill').style.width = (known ? Math.min(100, pct) : 0) + '%';
        at('quota-marker').style.left = Math.max(0, Math.min(100, warnPct)) + '%';
        const track = at('quota-track');
        if(known) track.setAttribute('aria-valuenow', String(Math.min(100, pct)));
        else track.removeAttribute('aria-valuenow');
        track.setAttribute('aria-valuetext', known ? fmtPct(pct) : '暂无有效样本');
        renderQuotaMail(n, known);
      }
    }
    updateResourceMetric(metric('cpu'),n.cpu.usage_percent,availability,'');
    for(const [key,obj] of [['ram',ram],['disk',disk]]) {
      updateResourceMetric(metric(key),obj?.used_percent,availability,live && finite(obj?.used_bytes)?capacityNote(obj):'');
    }
    if(wayfarer) {
      card.querySelector('.star').classList.toggle('inactive',!live);
      put('vcpu',n.cores??'—');
      put('ram',fmtBytes(n.memoryTotal));
      put('storage',fmtBytes(n.diskTotal));
      put('uptime',live?fmtDuration(n.uptime):'—');
      inspect('product','旅星');
      inspect('region',n.region||'—');
      inspect('specs',demo?'Demo':'Komari');
      inspect('power',labels[status]);
      inspect('sample',fmtTime(n.updatedAt));
      const task = card.querySelector('.axis-task'), life = card.querySelector('.axis-life');
      setAxis(task,'未知',null,'未提供任务进度','progressbar');
      const remain=live && finite(n.remainingSeconds);
      const value=remain?compactMinutes(n.remainingSeconds/60):status==='released'?'已释放':status==='paused'?'未开启':'期限未知';
      life.dataset.fall = '0';
      setAxis(life,value,null,remain?'未提供总时限':labels[status],'meter');
    } else {
      renderHardware(n,at('hardware'));
      write('uptime-top',live?fmtDuration(n.uptime_seconds):'—');
      write('cpu-detail',live?fmtPct(n.cpu.usage_percent):'—');
      write('ram-detail',live?capacityNote(ram):'—');
      write('rx-rate',live?fmtRate(net.rx_bytes_per_second):'—');
      at('rx-rate').dataset.level = live ? rxFb.level : 'normal';
      at('rx-rate').title = rxFb.title;
      write('tx-rate',live?fmtRate(net.tx_bytes_per_second):'—');
      at('tx-rate').dataset.level = live ? txFb.level : 'normal';
      at('tx-rate').title = txFb.title;
      write('latency-detail', latFb.text);
      at('latency-detail').dataset.level = latFb.level;
      at('latency-detail').title = latFb.title;
      at('loss-detail-wrap').hidden = !showLoss;
      if (showLoss) {
        write('loss-detail', lossFb.text);
        at('loss-detail').dataset.level = lossFb.level;
        at('loss-detail').title = lossFb.title;
      }
      write('traffic-total',fmtBytes(net.rx_bytes_total)+' / '+fmtBytes(net.tx_bytes_total));
      const monthDetailEl = at('traffic-month');
      if (monthKnown) {
        monthDetailEl.textContent = fmtMonthly(net.month_tx_bytes) + ' / ' + fmtMonthly(net.month_rx_bytes);
        monthDetailEl.title = monthPair.title;
      } else {
        monthDetailEl.textContent = '不可用';
        monthDetailEl.title = '暂无本计费周期统计基线';
      }
      write('uptime',live?fmtDuration(n.uptime_seconds):'—');
      write('updated',fmtTime(n.updatedAt));
      write('reachable',demo?'Demo':'只读快照');
      write('disks',live?capacityNote(disk):'—');
      write('os',n.os||'—');
      write('cpu-model',n.cpuName||'—');
      write('cpu-topology',n.cores===null?'—':String(n.cores)+' / —');
      at('reasons').firstElementChild.textContent=labels[status];
      updateResourceMetric(metric('swap'),null,'unknown','');
    }
    history=n.history;
    if (!at('history').contains(document.activeElement)) redraw();
  }
  return {card,render,wayfarer};
}
function show(snapshot) {
  const {nodes}=originSnapshot(snapshot,config);
  const keep=new Set(nodes.map(n=>n.id));
  for (const [id,entry] of cards) if(!keep.has(id)) {entry.card.remove();cards.delete(id);}
  root.dataset.layout=nodes.length===1?'single':'multi';
  nodes.forEach((n,i)=>{
    let entry=cards.get(n.id);
    if(!entry || entry.wayfarer!==n.wayfarer) {
      entry?.card.remove();
      cards.set(n.id,entry=mount(n.wayfarer));
    }
    if ($('nodes').children[i]!==entry.card) $('nodes').insertBefore(entry.card,$('nodes').children[i]);
    entry.render(n);
  });
  $('snapshot-state').textContent=nodes.length?nodes.filter(n=>n.status==='online').length+' / '+nodes.length+' 在线':'暂无星体';
  $('notice').hidden=true;
}
async function refresh() {
  if(busy) return;
  busy=true;
  try {
    if(!config) {
      const opts=await get('./config.json');
      if(!['live','demo'].includes(opts.mode)) throw new Error('Unknown mode');
      demo=opts.mode==='demo';
      $('runtime-label').textContent=demo?'Demo · 合成数据':'Live · 只读';
      $('name').textContent=document.title=String(opts.name||'SEISAN Polaris').slice(0,64);
      config=opts;
    }
    show(demo?(await import('./demo.js')).demoSnapshot(params):await get('/api/snapshot'));
  } catch {
    cards.clear();
    $('nodes').replaceChildren();
    $('notice').hidden=false;
    $('notice').textContent=config?'只读快照不可用，请检查连接或访问权限。':'配置不可用。';
    $('snapshot-state').textContent='不可用';
  } finally {busy=false;}
}
applyTheme(initialTheme(),false);
const poll=()=>{if(!demo&&!document.hidden)refresh()};
document.addEventListener('visibilitychange',poll);
setInterval(poll,15000);
refresh();
