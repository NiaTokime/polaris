"""SEISAN Polaris · local-only dashboard, Python 3.11+, no third-party packages."""
import argparse
import base64
import calendar
import datetime as dt
from email.message import EmailMessage
import getpass
import hashlib
import hmac
import http.client
import http.server
import json
import os
import pathlib
import platform
import re
import smtplib
import ssl
import statistics
import subprocess
import sys
import threading
import time
import webbrowser

WEB = pathlib.Path(__file__).resolve().parents[1] / "web"
FILES = {"index.html": "text/html", "config.json": "application/json",
         "polaris.css": "text/css", "app.js": "text/javascript", "demo.js": "text/javascript"}
LIMIT = 4 * 1024**2
UUID = re.compile("[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")
NODE_KEY = re.compile("node-[a-f0-9]{16}")
STAR_KEY = re.compile("star-(?:[1-9]|[1-4][0-9]|50)")
PING_TARGET = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9.:_-]{0,127}")
ENV_NAME = re.compile(r"[A-Z][A-Z0-9_]{0,63}")
TZ_OFFSET = re.compile(r"(?:UTC|([+-])(\d\d):(\d\d))")
HOST = "127.0.0.1"
QUOTA_DIRECTIONS = ("both", "tx", "rx")
MAIL_STATES = ("", "idle", "pending", "sent", "failed", "unconfigured")


def unique_keys(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON field")
    return obj


def number(value, maximum=2**53 - 1):
    if type(value) in (int, float) and 0 <= value <= maximum:
        return value
    return None


def positive_number(value, maximum=2**53 - 1):
    v = number(value, maximum)
    return v if v is not None and v > 0 else None


def percent(used, total):
    total = number(total)
    if total and number(used, total) is not None:
        return round(100 * used / total, 3)
    return None


def display_config(raw, live):
    """Fail closed on stray fields. Config labels are intentionally viewer-readable."""
    if len(raw) > 65536:
        raise ValueError("configuration too large")
    obj = json.loads(raw, object_pairs_hook=unique_keys)
    if (not isinstance(obj, dict) or
            obj.keys() - {"mode", "name", "subtitle", "accent", "motion", "metrics", "nodes"}):
        raise ValueError("invalid display configuration")
    aliases = obj.get("nodes", {})
    if not isinstance(aliases, dict) or len(aliases) > 50:
        raise ValueError("invalid overrides")
    if not live and (obj.get("mode") == "live" or any(k.startswith("node-") for k in aliases)):
        # Never publish a live project's labels when restarted without --komari-port.
        return {"mode": "demo", "nodes": {}, "name": "SEISAN Polaris"}
    obj["mode"] = "live" if live else "demo"
    metrics = obj.get("metrics", [])
    if (type(obj.get("motion", True)) is not bool or
            not re.fullmatch("#[0-9A-Fa-f]{6}", obj.get("accent", "#91ACDC")) or
            not isinstance(metrics, list) or len(set(metrics)) != len(metrics) or
            set(metrics) - {"cpu", "ram", "disk", "network", "uptime"}):
        raise ValueError("invalid display options")

    def labels(item, keys, limit=256):
        for k in keys:
            if k in item and (not isinstance(item[k], str) or len(item[k]) > limit
                              or any(not c.isprintable() for c in item[k])):
                raise ValueError("invalid display label")

    labels(obj, ("name", "subtitle"))
    obj["nodes"] = {}
    fields = {
        "name", "type", "region", "flag", "group", "order", "wayfarer", "status",
        "isAscella", "packetLoss", "quotaBytes", "quotaWarnPercent", "quotaDirection",
        "bandwidthUpBps", "bandwidthDownBps", "latencyWarnMs", "latencyHighMs",
        "probeLabel", "mailLabel",
    }
    for key, node_cfg in aliases.items():
        is_live = bool(NODE_KEY.fullmatch(key))
        if not is_live and not STAR_KEY.fullmatch(key):
            raise ValueError("invalid alias")
        if is_live != live:
            continue
        if (not isinstance(node_cfg, dict) or node_cfg.keys() - fields or
                not re.fullmatch("[A-Za-z]{2}", node_cfg.get("flag", "XX")) or
                type(node_cfg.get("wayfarer", False)) is not bool or
                type(node_cfg.get("isAscella", False)) is not bool or
                type(node_cfg.get("packetLoss", False)) is not bool or
                node_cfg.get("status", "paused") not in ("paused", "released") or
                node_cfg.get("quotaDirection", "both") not in QUOTA_DIRECTIONS or
                type(node_cfg.get("order", 0)) is not int or abs(node_cfg.get("order", 0)) > 2**31):
            raise ValueError("invalid alias options")
        if "quotaBytes" in node_cfg and (type(node_cfg["quotaBytes"]) is not int
                                         or not 1 <= node_cfg["quotaBytes"] <= 10**16):
            raise ValueError("invalid quotaBytes")
        if "quotaWarnPercent" in node_cfg:
            qwp = positive_number(node_cfg["quotaWarnPercent"], 100)
            if qwp is None or qwp < 1:
                raise ValueError("invalid quotaWarnPercent")
        for bw_key in ("bandwidthUpBps", "bandwidthDownBps"):
            if bw_key in node_cfg and positive_number(node_cfg[bw_key], 10**15) is None:
                raise ValueError("invalid bandwidth limit")
        warn_ms = positive_number(node_cfg["latencyWarnMs"], 60_000) if "latencyWarnMs" in node_cfg else None
        high_ms = positive_number(node_cfg["latencyHighMs"], 60_000) if "latencyHighMs" in node_cfg else None
        if ("latencyWarnMs" in node_cfg and warn_ms is None) or ("latencyHighMs" in node_cfg and high_ms is None):
            raise ValueError("invalid latency thresholds")
        if warn_ms is not None and high_ms is not None and warn_ms >= high_ms:
            raise ValueError("latencyWarnMs must be less than latencyHighMs")
        labels(node_cfg, ("name", "type", "region", "group"))
        labels(node_cfg, ("probeLabel", "mailLabel"), limit=64)
        obj["nodes"][key] = node_cfg
    return obj


def _inside_dir(path, directory):
    try:
        path.resolve().relative_to(directory.resolve())
        return True
    except ValueError:
        return False


def parse_tz_offset(raw):
    if raw is None or raw == "UTC":
        return dt.timezone.utc
    if not isinstance(raw, str):
        raise ValueError("invalid timezone")
    m = TZ_OFFSET.fullmatch(raw)
    if not m:
        raise ValueError("invalid timezone")
    if m.group(1) is None:
        return dt.timezone.utc
    hours, minutes = int(m.group(2)), int(m.group(3))
    if hours > 14 or minutes >= 60:
        raise ValueError("invalid timezone offset")
    delta = dt.timedelta(hours=hours, minutes=minutes)
    return dt.timezone(delta if m.group(1) == "+" else -delta)


def billing_period(now_ms, cycle_day=1, tz=dt.timezone.utc):
    """Return (period_id, start_iso, end_iso) bound to the actual billing cycle."""
    now_dt = dt.datetime.fromtimestamp(now_ms / 1000, tz=tz)
    year, month = now_dt.year, now_dt.month
    last_day = calendar.monthrange(year, month)[1]
    anchor_day = min(cycle_day, last_day)
    if now_dt.day >= anchor_day:
        start_y, start_m = year, month
    else:
        start_y, start_m = (year - 1, 12) if month == 1 else (year, month - 1)
    start_day = min(cycle_day, calendar.monthrange(start_y, start_m)[1])
    end_y, end_m = (start_y + 1, 1) if start_m == 12 else (start_y, start_m + 1)
    end_day = min(cycle_day, calendar.monthrange(end_y, end_m)[1])
    start_dt = dt.datetime(start_y, start_m, start_day, 0, 0, 0, tzinfo=tz)
    end_dt = dt.datetime(end_y, end_m, end_day, 0, 0, 0, tzinfo=tz)
    period = f"{start_y:04d}-{start_m:02d}" if cycle_day == 1 else f"{start_y:04d}-{start_m:02d}-{start_day:02d}"
    return period, start_dt.isoformat(), end_dt.isoformat()


def load_policy(path):
    """Load private server-side policy (never served via HTTP, never inside web/)."""
    policy_path = pathlib.Path(path).resolve()
    if policy_path.is_symlink() or not policy_path.is_file():
        raise ValueError("policy must be a regular file")
    if _inside_dir(policy_path, WEB):
        raise ValueError("policy file must not be placed inside web/")
    raw = policy_path.read_bytes()
    if len(raw) > 65536:
        raise ValueError("policy file too large")
    obj = json.loads(raw, object_pairs_hook=unique_keys)
    if not isinstance(obj, dict) or obj.keys() - {"state_file", "mail", "nodes"}:
        raise ValueError("invalid policy root")
    state_file = obj.get("state_file")
    if state_file is not None:
        if not isinstance(state_file, str) or not state_file.strip():
            raise ValueError("invalid state_file")
        sp = pathlib.Path(state_file)
        if not sp.is_absolute():
            sp = (policy_path.parent / sp).resolve()
        if _inside_dir(sp, WEB):
            raise ValueError("state_file must not be placed inside web/")
        state_file = sp
    mail_in = obj.get("mail", {})
    if not isinstance(mail_in, dict) or mail_in.keys() - {
            "enabled", "provider_label", "smtp_host", "smtp_port",
            "from_env", "user_env", "password_env", "to_env", "retry_seconds"}:
        raise ValueError("invalid mail policy")
    mail_enabled = mail_in.get("enabled", False)
    if type(mail_enabled) is not bool:
        raise ValueError("invalid mail.enabled")
    smtp_host = mail_in.get("smtp_host", "smtp.qq.com")
    smtp_port = mail_in.get("smtp_port", 465)
    retry_seconds = mail_in.get("retry_seconds", 300)
    provider_label = mail_in.get("provider_label", "QQ 邮件")
    if (not isinstance(smtp_host, str) or not PING_TARGET.fullmatch(smtp_host) or
            type(smtp_port) is not int or not 1 <= smtp_port <= 65535 or
            type(retry_seconds) is not int or not 60 <= retry_seconds <= 86400 or
            not isinstance(provider_label, str) or len(provider_label) > 32 or
            any(not c.isprintable() for c in provider_label)):
        raise ValueError("invalid mail transport options")
    env_keys = {}
    for field, default_name in (("from_env", "POLARIS_SMTP_FROM"),
                                ("user_env", "POLARIS_SMTP_USER"),
                                ("password_env", "POLARIS_SMTP_PASSWORD"),
                                ("to_env", "POLARIS_MAIL_TO")):
        val = mail_in.get(field, default_name)
        if not isinstance(val, str) or not ENV_NAME.fullmatch(val):
            raise ValueError(f"invalid mail.{field}")
        env_keys[field] = val
    mail_cfg = dict(enabled=mail_enabled, provider_label=provider_label,
                    smtp_host=smtp_host, smtp_port=smtp_port,
                    retry_seconds=retry_seconds, **env_keys)

    nodes_in = obj.get("nodes", {})
    if not isinstance(nodes_in, dict) or len(nodes_in) > 50:
        raise ValueError("invalid policy nodes")
    node_fields = {
        "label", "ping_task_id", "ping_target", "ping_count", "packet_loss",
        "latency_warn_ms", "latency_high_ms", "bandwidth_up_bps", "bandwidth_down_bps",
        "billing", "quota", "probe_label",
    }
    nodes_out = {}
    for nid, ncfg in nodes_in.items():
        if not NODE_KEY.fullmatch(nid) or not isinstance(ncfg, dict) or ncfg.keys() - node_fields:
            raise ValueError("invalid policy node entry")
        if "label" in ncfg and (not isinstance(ncfg["label"], str) or len(ncfg["label"]) > 64
                                or any(not c.isprintable() for c in ncfg["label"])):
            raise ValueError("invalid node label")
        if "probe_label" in ncfg and (not isinstance(ncfg["probe_label"], str) or len(ncfg["probe_label"]) > 64
                                      or any(not c.isprintable() for c in ncfg["probe_label"])):
            raise ValueError("invalid probe_label")
        if "ping_task_id" in ncfg and (type(ncfg["ping_task_id"]) is not int or ncfg["ping_task_id"] < 0):
            raise ValueError("invalid ping_task_id")
        if "ping_target" in ncfg and (not isinstance(ncfg["ping_target"], str)
                                      or not PING_TARGET.fullmatch(ncfg["ping_target"])):
            raise ValueError("invalid ping_target")
        if "ping_count" in ncfg and (type(ncfg["ping_count"]) is not int or not 1 <= ncfg["ping_count"] <= 20):
            raise ValueError("invalid ping_count")
        if type(ncfg.get("packet_loss", False)) is not bool:
            raise ValueError("invalid packet_loss")
        warn_ms = positive_number(ncfg["latency_warn_ms"], 60_000) if "latency_warn_ms" in ncfg else None
        high_ms = positive_number(ncfg["latency_high_ms"], 60_000) if "latency_high_ms" in ncfg else None
        if ("latency_warn_ms" in ncfg and warn_ms is None) or ("latency_high_ms" in ncfg and high_ms is None):
            raise ValueError("invalid policy latency thresholds")
        if warn_ms is not None and high_ms is not None and warn_ms >= high_ms:
            raise ValueError("latency_warn_ms must be less than latency_high_ms")
        for bw_key in ("bandwidth_up_bps", "bandwidth_down_bps"):
            if bw_key in ncfg and positive_number(ncfg[bw_key], 10**15) is None:
                raise ValueError(f"invalid {bw_key}")

        billing = None
        if "billing" in ncfg:
            b = ncfg["billing"]
            if not isinstance(b, dict) or b.keys() - {"cycle_day", "timezone", "seed"}:
                raise ValueError("invalid billing config")
            cycle_day = b.get("cycle_day", 1)
            if type(cycle_day) is not int or not 1 <= cycle_day <= 28:
                raise ValueError("invalid billing.cycle_day")
            tz = parse_tz_offset(b.get("timezone", "UTC"))
            seed = None
            if "seed" in b and b["seed"] is not None:
                sd = b["seed"]
                if not isinstance(sd, dict) or sd.keys() - {"period", "tx_bytes", "rx_bytes"}:
                    raise ValueError("invalid billing.seed")
                period = sd.get("period")
                if not isinstance(period, str) or not re.fullmatch(r"\d{4}-\d{2}(?:-\d{2})?", period):
                    raise ValueError("invalid billing.seed.period")
                tx_b, rx_b = sd.get("tx_bytes"), sd.get("rx_bytes")
                if type(tx_b) is not int or tx_b < 0 or type(rx_b) is not int or rx_b < 0:
                    raise ValueError("invalid billing.seed bytes")
                seed = {"period": period, "tx_bytes": tx_b, "rx_bytes": rx_b}
            billing = {"cycle_day": cycle_day, "tz": tz, "seed": seed}

        quota = None
        if "quota" in ncfg:
            q = ncfg["quota"]
            if not isinstance(q, dict) or q.keys() - {"limit_bytes", "direction", "warn_percent", "mail_alert"}:
                raise ValueError("invalid quota config")
            limit_bytes = q.get("limit_bytes")
            direction = q.get("direction", "both")
            warn_pct = positive_number(q.get("warn_percent", 80), 100)
            mail_alert = q.get("mail_alert", False)
            if (type(limit_bytes) is not int or not 1 <= limit_bytes <= 10**16 or
                    direction not in QUOTA_DIRECTIONS or
                    warn_pct is None or warn_pct < 1 or
                    type(mail_alert) is not bool):
                raise ValueError("invalid quota options")
            quota = {"limit_bytes": limit_bytes, "direction": direction,
                     "warn_percent": warn_pct, "mail_alert": mail_alert}

        nodes_out[nid] = {
            "label": ncfg.get("label", nid[:11]),
            "probe_label": ncfg.get("probe_label"),
            "ping_task_id": ncfg.get("ping_task_id"),
            "ping_target": ncfg.get("ping_target"),
            "ping_count": ncfg.get("ping_count", 10 if ncfg.get("packet_loss") else 4),
            "packet_loss": ncfg.get("packet_loss", False),
            "latency_warn_ms": warn_ms,
            "latency_high_ms": high_ms,
            "bandwidth_up_bps": ncfg.get("bandwidth_up_bps"),
            "bandwidth_down_bps": ncfg.get("bandwidth_down_bps"),
            "billing": billing,
            "quota": quota,
        }
    return {"state_file": state_file, "mail": mail_cfg, "nodes": nodes_out}


def timestamp(raw, now):
    if not isinstance(raw, str) or not re.fullmatch(
            r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?(?:Z|[+-]\d\d:\d\d)", raw):
        raise ValueError("invalid time")
    # Normalize Go's UTC nanosecond precision for Python 3.10.
    raw = re.sub(r"\.(\d+)", lambda m: "." + m[1][:6].ljust(6, "0"), raw)
    ms = int(dt.datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp() * 1000)
    if not 0 < ms <= now + 5_000:
        raise ValueError("clock skew")
    return ms


def _parse_any_time(raw, now):
    """Parse either RFC3339 string or Unix epoch seconds/ms; return None if invalid."""
    if isinstance(raw, str):
        try:
            return timestamp(raw, now)
        except ValueError:
            return None
    if type(raw) in (int, float) and raw > 0:
        ms = int(raw * 1000) if raw < 10**11 else int(raw)
        if 0 < ms <= now + 5_000:
            return ms
    return None


def history(uid, recent, now):
    if not isinstance(recent, list) or len(recent) > 600:
        raise ValueError("invalid recent reports")
    points = {}
    for row in recent:
        if row.get("uuid") != uid:
            raise ValueError("cross-node sample")
        t = timestamp(row.get("updated_at"), now)
        if t < now - 65_000:
            continue
        net, mem = row.get("network", {}), row.get("ram", {})
        points[t] = dict(t=t, cpu=number(row.get("cpu", {}).get("usage"), 100),
                         memory=percent(mem.get("used"), mem.get("total")), memoryBytes=number(mem.get("used")),
                         upload=number(net.get("up")), download=number(net.get("down")))
    return [points[t] for t in sorted(points)]


def node(info, latest, recent, now):
    uid = info["uuid"]
    if latest and latest.get("client") != uid:
        raise ValueError("cross-node report")
    key = hashlib.sha256(uid.encode("ascii")).hexdigest()[:16]
    t = timestamp(latest["time"], now) if latest else None
    state = {True: "online", False: "offline"}
    online = latest.get("online")
    status = state[online] if type(online) is bool else "unknown"
    current = latest if status == "online" and t and now - t <= 35_000 else {}
    ram = number(latest.get("ram_total")) or number(info.get("mem_total")) or None
    disk = number(latest.get("disk_total")) or number(info.get("disk_total")) or None
    # Never forward hostnames, remarks, tags, UUIDs, IPs, credentials or arbitrary text.
    region = str(info.get("region", ""))
    flag = None
    if re.fullmatch("[🇦-🇿]{2}", region):
        flag = "".join(chr(ord(s) - ord("🇦") + 65) for s in region)
    elif re.fullmatch("[A-Z]{2}", region):
        flag = region
    model = str(info.get("cpu_name", ""))
    # Do not pass arbitrary inventory text, DNS names, serial numbers or address-like suffixes.
    if not re.fullmatch(
            r"(?:AMD (?:EPYC [0-9A-Z]{4,6}|Ryzen [3579] [0-9]{4}[A-Z]{0,4})"
            r"(?: [0-9]{1,3}-Core Processor)?|Apple M[1-9](?: Pro| Max| Ultra)?|"
            r"Intel(?:\(R\))? (?:Xeon|Core)(?:\(TM\)|\(R\))?"
            r"(?: Platinum| Gold| Silver| Bronze| CPU)? (?:E[357]-|i[3579]-)?[0-9]{3,5}[A-Z]{0,4}"
            r"(?: v[1-9])?(?: CPU)?(?: @ [0-9]\.[0-9]{1,2}GHz)?|"
            r"(?:Ampere Altra|Neoverse|ARM Cortex)[ -][A-Z][0-9]{1,3})", model):
        model = None
    platform_match = re.match(
        r"^(Ubuntu|Debian|CentOS|Alpine|Fedora|Windows|macOS|Linux|Arch Linux|FreeBSD|Rocky Linux)\b",
        str(info.get("os", "")))
    return dict(id="node-" + key, name="Node " + key[:6], status=status, updatedAt=t,
                cpu=number(current.get("cpu"), 100), memory=percent(current.get("ram"), current.get("ram_total")),
                disk=percent(current.get("disk"), current.get("disk_total")),
                upload=number(current.get("net_out")), download=number(current.get("net_in")),
                # 1.6.2 returns 0 even if a reporter omitted both counters.
                # Never present ambiguous cumulative zeros as measured totals.
                uploadTotal=number(current.get("net_total_up")) or None,
                downloadTotal=number(current.get("net_total_down")) or None,
                memoryBytes=number(current.get("ram"), ram) if ram else None,
                diskBytes=number(current.get("disk"), disk) if disk else None,
                uptime=number(current.get("uptime")), region=flag, flag=flag,
                cpuName=model, os=platform_match[1] if platform_match else None,
                cores=number(info.get("cpu_cores"), 65536) or None,
                memoryTotal=ram, diskTotal=disk, history=history(uid, recent, now))


def request(port, batch=None):
    # Two fixed resources. No proxy resolution, redirects, client-supplied URLs or auth.
    c = http.client.HTTPConnection(HOST, port, timeout=2)
    try:
        if batch is None:
            c.request("GET", "/api/nodes")
        else:
            c.request("POST", "/api/rpc2", json.dumps(batch).encode(),
                      {"Content-Type": "application/json", "Origin": f"http://{HOST}:{port}"})
        r = c.getresponse()
        if r.status != 200 or r.headers.get_content_type() != "application/json":
            raise ValueError("backend unavailable")
        data = r.read(LIMIT + 1)
        if len(data) > LIMIT:
            raise ValueError("response too large")
        return json.loads(data, object_pairs_hook=unique_keys)
    finally:
        c.close()


METRICS = {"cpu.usage": "cpu", "memory.used": "memoryBytes", "net.in.rate": "download", "net.out.rate": "upload"}


def parse_archive(result, ids, now):
    # Komari historical capacity is not recorded: keep RAM as bytes, never
    # normalize older RAM readings with today's (possibly resized) machine.
    series = result["series"]
    rows = {uid: {} for uid in ids}
    seen = set()
    for item in series:
        uid, key = item["entity_id"], item["metric_key"]
        vals = item["points"] or []
        if (uid not in rows or key not in METRICS or (uid, key) in seen or
                len(vals) > 73 or item.get("interval_seconds") != 300 or
                item.get("downsample_algorithm") != "avg"):
            raise ValueError("invalid archive series")
        seen.add((uid, key))
        for point in vals:
            t = timestamp(point["time"], now)
            if now - 21600000 <= t <= now:
                row = rows[uid].setdefault(t, dict(t=t, aggregate=True, cpu=None, memoryBytes=None,
                                                  download=None, upload=None))
                row[METRICS[key]] = number(point.get("value"), 100 if key == "cpu.usage" else 2**53 - 1)
    if len(seen) != len(ids) * len(METRICS):
        raise ValueError("incomplete archive")
    return {uid: [records[t] for t in sorted(records)] for uid, records in rows.items()}


def parse_ping_metric_stats(result, now, max_age_ms=300_000):
    """Parse Komari public:getPingMetricStats payload into (latency_ms, loss_percent, measured_at)."""
    if not isinstance(result, dict):
        return None, None, None
    stats = result.get("stats")
    if not isinstance(stats, list) or not stats:
        return None, None, None
    chosen = None
    chosen_ts = -1
    for slot in stats:
        if not isinstance(slot, dict):
            continue
        ts = _parse_any_time(slot.get("window_start") or slot.get("timestamp") or slot.get("time"), now)
        if ts is not None and now - ts > max_age_ms:
            continue
        lat = None
        for k in ("latest_ms", "latest", "average_ms", "avg"):
            v = number(slot.get(k), 60_000)
            if v is not None:
                lat = round(float(v), 2)
                break
        loss = None
        for k in ("loss_percent", "loss"):
            v = number(slot.get(k), 100)
            if v is not None:
                loss = round(float(v), 2)
                break
        if lat is None and loss is None:
            continue
        rank = ts if ts is not None else 0
        if rank >= chosen_ts:
            chosen = (lat, loss, ts)
            chosen_ts = rank
    return chosen if chosen else (None, None, None)


def parse_ping_records(result, task_id, now, max_age_ms=300_000):
    """Parse Komari common:getRecords(type='ping') payload into (latency_ms, loss_percent, measured_at)."""
    if not isinstance(result, dict):
        return None, None, None
    records = result.get("records")
    if not isinstance(records, list) or not records:
        return None, None, None
    valid_ms = []
    total = 0
    lost = 0
    latest_ts = None
    for row in records:
        if not isinstance(row, dict):
            continue
        if task_id is not None and row.get("task_id") != task_id:
            continue
        ts = _parse_any_time(row.get("time"), now)
        if ts is None or now - ts > max_age_ms:
            continue
        val = row.get("value")
        if type(val) not in (int, float):
            continue
        total += 1
        if latest_ts is None or ts > latest_ts:
            latest_ts = ts
        if val < 0:
            lost += 1
        elif val <= 60_000:
            valid_ms.append(float(val))
    if not total:
        return None, None, None
    latency = round(statistics.median(valid_ms), 2) if valid_ms else None
    loss = round(100.0 * lost / total, 2)
    return latency, loss, latest_ts


def select_ping_task(tasks, uid, preferred_task_id=None):
    if not isinstance(tasks, list):
        return None
    if preferred_task_id is not None:
        for t in tasks:
            if isinstance(t, dict) and t.get("id") == preferred_task_id:
                return t
        return None
    for t in tasks:
        if not isinstance(t, dict) or type(t.get("id")) is not int:
            continue
        clients = t.get("clients")
        if not clients or (isinstance(clients, list) and uid in clients):
            return t
    return None


def probe_icmp(target, count=4):
    """Optional local ICMP fallback when configured in private policy (never shell=True)."""
    if not target or not PING_TARGET.fullmatch(target) or not 1 <= count <= 20:
        return None, None, None
    is_windows = platform.system().lower().startswith("win")
    cmd = (["ping", "-n", str(count), "-w", "1000", target] if is_windows
           else ["ping", "-n", "-c", str(count), "-i", "0.2", "-W", "1", target])
    env = {**os.environ, "LC_ALL": "C"}
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=max(5, count + 2), env=env)
    except (OSError, subprocess.TimeoutExpired):
        return None, None, None
    out = proc.stdout or ""
    if proc.returncode not in (0, 1):
        return None, None, None
    replies = [float(x) for x in re.findall(r"(?:time|时间)[=<]\s*([0-9.]+)\s*ms", out, re.I)]
    sent = count
    if is_windows:
        if not re.search(rf"(?:Sent|已发送)\s*=\s*{count}\b", out, re.I):
            return None, None, None
    elif f"{count} packets transmitted" not in out:
        return None, None, None
    now_ms = int(time.time() * 1000)
    latency = round(statistics.median(replies), 2) if replies else None
    loss = round(max(0.0, min(100.0, 100.0 * (sent - len(replies)) / sent)), 2)
    return latency, loss, now_ms


def fetch_komari_ping(port, ids, policy_nodes, now):
    """Best-effort read-only Komari ping fetch. Returns {uid: (latency_ms, loss_pct, measured_at)}."""
    out = {uid: (None, None, None) for uid in ids}
    try:
        replies = request(port, [dict(jsonrpc="2.0", id=0, method="public:getPublicPingTasks", params={})])
    except (ValueError, OSError, http.client.HTTPException, KeyError, TypeError):
        return out
    if not isinstance(replies, list) or len(replies) != 1:
        return out
    r0 = replies[0]
    if not isinstance(r0, dict) or r0.get("jsonrpc") != "2.0" or "error" in r0:
        return out
    tasks = r0.get("result")
    if not isinstance(tasks, list) or not tasks:
        return out
    chosen = {}
    batch = []
    for uid in ids:
        nid = "node-" + hashlib.sha256(uid.encode("ascii")).hexdigest()[:16]
        pref = (policy_nodes.get(nid) or {}).get("ping_task_id")
        task = select_ping_task(tasks, uid, pref)
        if task is not None:
            chosen[uid] = task["id"]
            batch.append(dict(jsonrpc="2.0", id=len(batch), method="public:getPingMetricStats",
                              params=dict(entity_id=uid, task_id=task["id"], hours=1)))
    if not batch:
        return out
    try:
        stat_replies = request(port, batch)
    except (ValueError, OSError, http.client.HTTPException, KeyError, TypeError):
        return out
    if not isinstance(stat_replies, list):
        return out
    by_id = {r.get("id"): r for r in stat_replies if isinstance(r, dict) and type(r.get("id")) is int}
    fallback_uids = []
    for idx, uid in enumerate(chosen):
        rep = by_id.get(idx)
        if rep and "error" not in rep:
            lat, loss, ts = parse_ping_metric_stats(rep.get("result"), now)
            if lat is not None or loss is not None:
                out[uid] = (lat, loss, ts)
                continue
        fallback_uids.append(uid)
    if fallback_uids:
        fb_batch = [dict(jsonrpc="2.0", id=i, method="common:getRecords",
                         params=dict(type="ping", uuid=uid, hours=1, maxCount=60))
                    for i, uid in enumerate(fallback_uids)]
        try:
            fb_replies = request(port, fb_batch)
        except (ValueError, OSError, http.client.HTTPException, KeyError, TypeError):
            return out
        if isinstance(fb_replies, list):
            fb_by_id = {r.get("id"): r for r in fb_replies if isinstance(r, dict) and type(r.get("id")) is int}
            for i, uid in enumerate(fallback_uids):
                rep = fb_by_id.get(i)
                if rep and "error" not in rep:
                    out[uid] = parse_ping_records(rep.get("result"), chosen[uid], now)
    return out


class PolicyRuntime:
    """Manages billing-period monthly counters and verified SMTP quota alerts (no throttling)."""

    def __init__(self, policy, mailer=None, prober=None, sync_mail=False):
        self.policy = policy or {"state_file": None, "mail": {"enabled": False}, "nodes": {}}
        self.state_file = self.policy.get("state_file")
        self.mail_cfg = self.policy.get("mail", {"enabled": False})
        self.nodes = self.policy.get("nodes", {})
        self.mailer = mailer or self._send_smtp
        self.prober = prober or probe_icmp
        self.sync_mail = bool(sync_mail)
        self.lock = threading.Lock()
        self.in_flight = set()
        self.state = self._load_state()

    def _merge_persisted_mail_receipts(self):
        """Reload persisted SMTP acceptance receipts to prevent cross-process duplicate mail."""
        if not self.state_file:
            return
        disk = self._load_state()
        disk_mail = disk.get("mail")
        if not isinstance(disk_mail, dict):
            return
        cur_mail = self.state.setdefault("mail", {})
        for k, v in disk_mail.items():
            if isinstance(v, dict) and v.get("status") == "accepted":
                cur_mail[k] = v

    def _load_state(self):
        if not self.state_file:
            return {"monthly": {}, "mail": {}}
        try:
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("monthly", {})
                data.setdefault("mail", {})
                return data
        except (OSError, ValueError):
            pass
        return {"monthly": {}, "mail": {}}

    def _save_state(self):
        if not self.state_file:
            return
        self._merge_persisted_mail_receipts()
        try:
            self.state_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.state_file.with_name(f".{self.state_file.name}.tmp.{os.getpid()}")
            tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=2), encoding="utf-8")
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            os.replace(tmp, self.state_file)
        except OSError:
            pass

    def _mail_env(self):
        if not self.mail_cfg.get("enabled"):
            return None
        from_addr = os.environ.get(self.mail_cfg["from_env"], "").strip()
        user = os.environ.get(self.mail_cfg["user_env"], "").strip()
        password = os.environ.get(self.mail_cfg["password_env"], "")
        to_addr = os.environ.get(self.mail_cfg["to_env"], "").strip()
        if not (from_addr and user and password and to_addr):
            return None
        return dict(host=self.mail_cfg["smtp_host"], port=self.mail_cfg["smtp_port"],
                    from_addr=from_addr, user=user, password=password, to_addr=to_addr)

    @staticmethod
    def _send_smtp(env, subject, body):
        msg = EmailMessage()
        msg["From"] = env["from_addr"]
        msg["To"] = env["to_addr"]
        msg["Subject"] = subject
        msg.set_content(body)
        with smtplib.SMTP_SSL(env["host"], env["port"], context=ssl.create_default_context(), timeout=10) as conn:
            conn.login(env["user"], env["password"])
            refused = conn.send_message(msg)
            if refused:
                raise RuntimeError("recipient refused")

    def _quota_used(self, direction, tx_bytes, rx_bytes):
        if direction == "tx":
            return tx_bytes
        if direction == "rx":
            return rx_bytes
        if tx_bytes is None or rx_bytes is None:
            return None
        return tx_bytes + rx_bytes

    def update_node(self, item, now_ms):
        nid = item["id"]
        ncfg = self.nodes.get(nid)
        if not ncfg:
            return item

        if ncfg.get("bandwidth_up_bps") is not None:
            item["bandwidthUpBps"] = ncfg["bandwidth_up_bps"]
        if ncfg.get("bandwidth_down_bps") is not None:
            item["bandwidthDownBps"] = ncfg["bandwidth_down_bps"]
        if ncfg.get("latency_warn_ms") is not None:
            item["latencyWarnMs"] = ncfg["latency_warn_ms"]
        if ncfg.get("latency_high_ms") is not None:
            item["latencyHighMs"] = ncfg["latency_high_ms"]
        if ncfg.get("probe_label"):
            item["probeLabel"] = ncfg["probe_label"]
        if ncfg.get("packet_loss"):
            item["packetLossEnabled"] = True

        billing = ncfg.get("billing")
        quota = ncfg.get("quota")
        dirty = False
        month_tx = None
        month_rx = None
        month_period = None
        month_partial = False
        month_measured_at = None

        if billing or (quota and self.state_file):
            cycle_day = billing["cycle_day"] if billing else 1
            tz = billing["tz"] if billing else dt.timezone.utc
            seed = billing["seed"] if billing else None
            period, _, _ = billing_period(now_ms, cycle_day, tz)
            month_period = period
            with self.lock:
                monthly = self.state.setdefault("monthly", {})
                bucket = monthly.get(nid)
                if not isinstance(bucket, dict) or bucket.get("period") != period:
                    prev_ts = bucket.get("measured_at") if isinstance(bucket, dict) else None
                    recent_rollover = isinstance(prev_ts, int) and 0 <= now_ms - prev_ts <= 3600_000
                    bucket = {
                        "period": period, "tx_bytes": 0, "rx_bytes": 0,
                        "partial": not recent_rollover, "sample_count": 0,
                        "measured_at": None, "seed": None,
                    }
                    if recent_rollover and isinstance(monthly.get(nid), dict):
                        if "last_tx" in monthly[nid]:
                            bucket["last_tx"] = monthly[nid]["last_tx"]
                        if "last_rx" in monthly[nid]:
                            bucket["last_rx"] = monthly[nid]["last_rx"]
                    monthly[nid] = bucket
                    dirty = True

                if seed and seed["period"] == period and bucket.get("seed") != seed:
                    bucket["seed"] = dict(seed)
                    bucket["tx_bytes"] = seed["tx_bytes"]
                    bucket["rx_bytes"] = seed["rx_bytes"]
                    bucket["partial"] = False
                    bucket["measured_at"] = bucket.get("measured_at") or now_ms
                    dirty = True

                tx_total = item.get("uploadTotal")
                rx_total = item.get("downloadTotal")
                sample_at = item.get("updatedAt") or now_ms
                if (item.get("status") == "online" and
                        tx_total is not None and rx_total is not None):
                    if "last_tx" in bucket and "last_rx" in bucket:
                        if tx_total < bucket["last_tx"] or rx_total < bucket["last_rx"]:
                            bucket["partial"] = True
                        else:
                            bucket["tx_bytes"] += tx_total - bucket["last_tx"]
                            bucket["rx_bytes"] += rx_total - bucket["last_rx"]
                        bucket["sample_count"] = int(bucket.get("sample_count", 0)) + 1
                    else:
                        bucket["sample_count"] = max(1, int(bucket.get("sample_count", 0)))
                    bucket["last_tx"] = tx_total
                    bucket["last_rx"] = rx_total
                    bucket["measured_at"] = sample_at
                    dirty = True

                has_reliable_baseline = bucket.get("seed") is not None or (
                    self.state_file is not None and bucket.get("sample_count", 0) >= 2)
                if has_reliable_baseline:
                    month_tx = int(bucket["tx_bytes"])
                    month_rx = int(bucket["rx_bytes"])
                    month_partial = bool(bucket.get("partial", False))
                    month_measured_at = bucket.get("measured_at")
                if dirty:
                    self._save_state()

        item["monthUpload"] = month_tx
        item["monthDownload"] = month_rx
        item["monthPeriod"] = month_period
        item["monthPartial"] = month_partial
        item["monthMeasuredAt"] = month_measured_at

        if quota:
            limit_bytes = quota["limit_bytes"]
            direction = quota["direction"]
            warn_pct = quota["warn_percent"]
            item["quotaBytes"] = limit_bytes
            item["quotaDirection"] = direction
            item["quotaWarnPercent"] = warn_pct
            item["mailLabel"] = self.mail_cfg.get("provider_label", "QQ 邮件")
            used = self._quota_used(direction, month_tx, month_rx)
            mail_state, mail_at = self._evaluate_quota_mail(
                nid, ncfg.get("label", nid[:11]), month_period,
                used, limit_bytes, warn_pct, month_partial,
                quota.get("mail_alert", False), now_ms)
            item["quotaMailState"] = mail_state
            item["quotaMailAt"] = mail_at
        return item

    def _evaluate_quota_mail(self, nid, label, period, used, limit_bytes,
                             warn_pct, partial, alert_enabled, now_ms):
        if not alert_enabled:
            return "", None
        if used is None or not period:
            return "", None
        event_key = f"{nid}:{period}"
        reached = used * 100 >= limit_bytes * warn_pct
        with self.lock:
            self._merge_persisted_mail_receipts()
            rec = self.state.setdefault("mail", {}).get(event_key)
            if isinstance(rec, dict) and rec.get("status") == "accepted":
                return "sent", rec.get("accepted_at")
            if not reached:
                return "idle", None
            env = self._mail_env()
            if env is None:
                return "unconfigured", None
            if event_key in self.in_flight:
                return "pending", None
            if isinstance(rec, dict) and now_ms < int(rec.get("next_retry_at", 0)):
                return "failed", rec.get("last_attempt_at")
            self.in_flight.add(event_key)
            self.state["mail"][event_key] = {
                "status": "pending", "period": period, "last_attempt_at": now_ms,
                "next_retry_at": now_ms + self.mail_cfg.get("retry_seconds", 300) * 1000,
            }
            self._save_state()

        ratio = used / limit_bytes
        subject = f"【SEISAN Polaris】{label} 本月流量已达 {ratio:.1%} · {period}"
        partial_note = "注：本周期计数仅覆盖已观测时段。\n" if partial else ""
        body = (
            f"节点：{label}\n"
            f"计费周期：{period}\n"
            f"当前用量：{used / 1e12:.2f} TB / {limit_bytes / 1e12:.2f} TB（{ratio:.1%}）\n"
            f"预警阈值：{warn_pct:g}%\n"
            f"{partial_note}"
            "本次仅作流量预警通知，未对网络速度或流量进行任何限制。\n"
        )
        if self.sync_mail:
            self._deliver_async(event_key, period, env, subject, body)
            with self.lock:
                settled = self.state.get("mail", {}).get(event_key, {})
                if settled.get("status") == "accepted":
                    return "sent", settled.get("accepted_at")
                return "failed", settled.get("last_attempt_at")
        threading.Thread(
            target=self._deliver_async,
            args=(event_key, period, env, subject, body),
            daemon=True,
        ).start()
        return "pending", now_ms

    def _deliver_async(self, event_key, period, env, subject, body):
        now_ms = int(time.time() * 1000)
        try:
            self.mailer(env, subject, body)
            with self.lock:
                self.state.setdefault("mail", {})[event_key] = {
                    "status": "accepted", "period": period,
                    "accepted_at": now_ms, "last_attempt_at": now_ms,
                }
                self._save_state()
        except Exception as exc:
            retry_ms = self.mail_cfg.get("retry_seconds", 300) * 1000
            with self.lock:
                self.state.setdefault("mail", {})[event_key] = {
                    "status": "failed", "period": period,
                    "last_attempt_at": now_ms, "next_retry_at": now_ms + retry_ms,
                    "error": type(exc).__name__,
                }
                self._save_state()
        finally:
            with self.lock:
                self.in_flight.discard(event_key)


def snapshot(port, cache=None, policy_runtime=None):
    inventory = request(port)
    nodes = inventory["data"]
    if inventory["status"] != "success" or not isinstance(nodes, list) or len(nodes) > 50:
        raise ValueError("invalid or oversized inventory")
    ids = [n["uuid"] for n in nodes]
    if len(set(ids)) != len(ids) or any(not UUID.fullmatch(x) for x in ids):
        raise ValueError("invalid node IDs")
    if any(n.get("hidden") is not False for n in nodes):
        raise ValueError("visibility not confirmed")
    if not ids:
        return {"timestamp": int(time.time() * 1000), "nodes": []}
    batch = [dict(jsonrpc="2.0", id=0, method="common:getNodesLatestStatus", params={"uuids": ids})]
    batch.extend(dict(jsonrpc="2.0", id=i, method="public:getClientRecentRecords", params={"uuid": uid})
                 for i, uid in enumerate(ids, 1))
    cache = {} if cache is None else cache
    refresh = cache.get("ids") != ids or time.monotonic() >= cache.get("until", 0)
    if refresh:
        batch.append(dict(jsonrpc="2.0", id=len(batch), method="public:queryMetrics",
                          params=dict(entity_ids=ids, metric_keys=list(METRICS), hours=6,
                                      max_points=72, fill_empty=False, aggregation="avg")))
    replies = request(port, batch)
    if not isinstance(replies, list) or len(replies) != len(batch):
        raise ValueError("expected one result per request")
    results = {r["id"]: r["result"] for r in replies
               if type(r.get("id")) is int and r.get("jsonrpc") == "2.0" and "error" not in r}
    if set(results) != set(range(len(batch))) or not isinstance(results[0], dict):
        raise ValueError("invalid batch")
    now = int(time.time() * 1000)
    if refresh:
        cache.update(ids=ids, until=time.monotonic() + 300, archive=parse_archive(results[len(batch) - 1], ids, now))

    # Best-effort network latency / loss collection (Komari public ping RPC, plus optional policy ICMP).
    policy_nodes = policy_runtime.nodes if policy_runtime else {}
    if cache.get("ping_ids") != ids or time.monotonic() >= cache.get("ping_until", 0):
        ping_map = fetch_komari_ping(port, ids, policy_nodes, now)
        if policy_runtime:
            for uid in ids:
                nid = "node-" + hashlib.sha256(uid.encode("ascii")).hexdigest()[:16]
                ncfg = policy_nodes.get(nid)
                if ncfg and ncfg.get("ping_target") and ping_map[uid][0] is None:
                    ping_map[uid] = policy_runtime.prober(ncfg["ping_target"], ncfg.get("ping_count", 4))
        cache.update(ping_ids=ids, ping_until=time.monotonic() + 60, ping=ping_map)
    ping_data = cache.get("ping", {})

    output = []
    for i, n in enumerate(nodes, 1):
        uid = n["uuid"]
        item = node(n, results[0].get(uid, {}), results[i], now)
        # Keep geography out of the wire projection; use intentional display overrides only.
        item["region"] = item["flag"] = None
        lat, loss, lat_at = ping_data.get(uid, (None, None, None))
        is_current = item["status"] == "online" and item["updatedAt"] and now - item["updatedAt"] <= 35_000
        item["latencyMs"] = lat if is_current else None
        item["latencyAt"] = lat_at if is_current and lat is not None else None
        item["lossPercent"] = loss if is_current else None
        if policy_runtime:
            item = policy_runtime.update_node(item, now)
        before = item["history"][0]["t"] if item["history"] else now
        past = [r for r in cache["archive"][uid] if now - 21600000 <= r["t"] < before]
        item["history"] = past + item["history"]
        output.append(item)
    return dict(timestamp=now, nodes=output)


def check_once(komari_port, policy, mailer=None, prober=None):
    """One-shot unattended telemetry & quota check for systemd timers or cron (no HTTP server)."""
    rt = PolicyRuntime(policy, mailer=mailer, prober=prober, sync_mail=True)
    snap = snapshot(komari_port, {}, rt)
    return {
        "timestamp": snap["timestamp"],
        "nodes": [
            {
                "id": n["id"],
                "status": n["status"],
                "latencyMs": n.get("latencyMs"),
                "lossPercent": n.get("lossPercent"),
                "monthPeriod": n.get("monthPeriod"),
                "monthUpload": n.get("monthUpload"),
                "monthDownload": n.get("monthDownload"),
                "monthPartial": n.get("monthPartial", False),
                "quotaBytes": n.get("quotaBytes"),
                "quotaMailState": n.get("quotaMailState", ""),
                "quotaMailAt": n.get("quotaMailAt"),
            }
            for n in snap["nodes"]
        ],
    }


def read_password_file(path):
    p = pathlib.Path(path).resolve()
    if p.is_symlink() or not p.is_file() or _inside_dir(p, WEB):
        raise ValueError("password file must be a regular file outside web/")
    raw = p.read_bytes()
    if len(raw) > 512:
        raise ValueError("password file too large")
    return raw.decode("ascii").strip()


class Dashboard(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port, upstream=None, password=None, policy=None, poll_interval=0):
        self.upstream = upstream
        self.lock = threading.Lock()
        self.history_cache = {}
        self.policy_runtime = PolicyRuntime(policy) if policy else None
        self.slots = threading.BoundedSemaphore(16)
        self.next_sample = 0
        self.cached = None
        self._stop_poll = threading.Event()
        self._poller = None
        if upstream:
            if not password or not re.fullmatch("[!-~]{16,256}", password):
                raise ValueError("set an independent 16–256 character printable ASCII password (no spaces)")
            header = b"Basic " + base64.b64encode(("polaris:" + password).encode())
            self.digest = hashlib.sha256(header).digest()
        super().__init__((HOST, port), Handler)
        self.origin = f"http://{HOST}:{self.server_port}"
        if upstream and self.policy_runtime and poll_interval and poll_interval > 0:
            self._poller = threading.Thread(target=self._poll_loop, args=(poll_interval,), daemon=True)
            self._poller.start()

    def _poll_loop(self, interval):
        while not self._stop_poll.is_set():
            self.sample()
            if self._stop_poll.wait(interval):
                break

    def server_close(self):
        self._stop_poll.set()
        if self._poller and self._poller.is_alive():
            self._poller.join(timeout=2)
        super().server_close()

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def sample(self):
        with self.lock:
            if time.monotonic() >= self.next_sample:
                self.cached = None
                try:
                    self.cached = json.dumps(
                        snapshot(self.upstream, self.history_cache, self.policy_runtime),
                        allow_nan=False,
                    ).encode()
                except (ValueError, OSError, http.client.HTTPException, KeyError, TypeError,
                        AttributeError, RecursionError, OverflowError):
                    pass  # No secret-bearing exception text, no stale success or demo fallback.
                self.next_sample = time.monotonic() + 3
            return self.cached

    def handle_error(self, request, client_address):
        pass


class Handler(http.server.BaseHTTPRequestHandler):
    timeout = 6

    def log_message(self, *args):
        pass

    def reply(self, code, data=b"", mime="text/plain"):
        self.send_response_only(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; "
                         "form-action 'none'; connect-src 'self'; img-src 'self' data:")
        if code == 401:
            self.send_header("WWW-Authenticate", 'Basic realm="Polaris local"')
        self.end_headers()
        self.wfile.write(data)

    def send_error(self, code, message=None, explain=None):
        # Avoid echoing request fragments or server fingerprints on protocol errors.
        self.close_connection = True
        self.reply(405 if code == 501 else code)

    def do_GET(self):
        s = self.server
        if ("Transfer-Encoding" in self.headers or
                self.headers.get_all("Content-Length", ["0"]) != ["0"]):
            return self.reply(400)
        if self.headers.get_all("Host") != [s.origin[7:]]:
            return self.reply(403)
        if self.headers.get_all("Origin", [s.origin]) != [s.origin] or self.headers.get_all(
                "Sec-Fetch-Site", ["none"]) not in (["none"], ["same-origin"]):
            return self.reply(403)
        if s.upstream:
            supplied = self.headers.get_all("Authorization", [])
            if len(supplied) != 1 or not hmac.compare_digest(
                    s.digest, hashlib.sha256(supplied[0].encode("latin1")).digest()):
                return self.reply(401)
        path = self.path.partition("?")[0]
        if path == "/api/snapshot" and s.upstream:
            data = s.sample()
            return self.reply(200, data, "application/json") if data else self.reply(503)
        name = "index.html" if path == "/" else path[1:]
        if name not in FILES or not path.startswith("/") or (s.upstream and name == "demo.js"):
            return self.reply(404)
        asset = WEB / name
        if asset.is_symlink() or not asset.is_file():
            return self.reply(404)
        try:
            if name == "config.json":
                with asset.open("rb") as file:
                    obj = display_config(file.read(65537), bool(s.upstream))
                data = json.dumps(obj, allow_nan=False).encode()
            else:
                data = asset.read_bytes()
        except (ValueError, OSError, TypeError, RecursionError, OverflowError):
            return self.reply(503)
        return self.reply(200, data, FILES[name])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8731)
    parser.add_argument("--komari-port", type=int)
    parser.add_argument("--policy", help="optional private policy JSON outside web/ for billing, quota & alerts")
    parser.add_argument("--check-once", action="store_true",
                        help="run one unattended Komari/quota check for systemd timer or cron and exit")
    parser.add_argument("--poll-interval", type=int, default=None,
                        help="background unattended poll interval in seconds when --policy is set (default 60; 0 disables)")
    parser.add_argument("--open", action="store_true", help="open the local Polaris URL in the default browser")
    args = parser.parse_args()
    if any(not (1024 <= p <= 65535) for p in (args.port, args.komari_port) if p is not None) or args.port == args.komari_port:
        parser.error("use distinct local ports 1024–65535")
    if args.poll_interval is not None and not 0 <= args.poll_interval <= 86400:
        parser.error("--poll-interval must be 0–86400 seconds")
    policy = None
    if args.policy:
        if not args.komari_port:
            parser.error("--policy is only used in live mode with --komari-port")
        try:
            policy = load_policy(args.policy)
        except (OSError, ValueError) as exc:
            parser.error(f"invalid policy: {exc}")
    if args.check_once:
        if not args.komari_port or not policy:
            parser.error("--check-once requires both --komari-port and --policy")
        try:
            summary = check_once(args.komari_port, policy)
        except (ValueError, OSError, http.client.HTTPException, KeyError, TypeError) as exc:
            print(json.dumps({"ok": False, "error": type(exc).__name__}), file=sys.stderr)
            raise SystemExit(1)
        print(json.dumps({"ok": True, **summary}, ensure_ascii=False))
        return
    pwd = None
    if args.komari_port:
        pwd_file = os.environ.pop("POLARIS_PASSWORD_FILE", "").strip()
        if pwd_file:
            try:
                pwd = read_password_file(pwd_file)
            except (OSError, ValueError, UnicodeDecodeError) as exc:
                parser.error(f"invalid POLARIS_PASSWORD_FILE: {exc}")
        else:
            pwd = os.environ.pop("POLARIS_PASSWORD", "") or getpass.getpass("Local SEISAN Polaris password: ")
    poll_interval = args.poll_interval if args.poll_interval is not None else (60 if policy else 0)
    with Dashboard(args.port, args.komari_port, pwd, policy=policy, poll_interval=poll_interval) as server:
        del pwd
        print(server.origin, "Komari" if server.upstream else "Demo", flush=True)
        if args.open:
            try:
                webbrowser.open(server.origin + "/")
            except Exception:
                pass
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
