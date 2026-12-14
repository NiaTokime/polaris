"""SEISAN Polaris · local-only dashboard, Python 3.11+, no third-party packages."""
import argparse
import base64
import datetime as dt
import getpass
import hashlib
import hmac
import http.client
import http.server
import json
import os
import pathlib
import re
import threading
import time

WEB = pathlib.Path(__file__).resolve().parents[1] / "web"
FILES = {"index.html": "text/html", "config.json": "application/json",
         "polaris.css": "text/css", "app.js": "text/javascript", "demo.js": "text/javascript"}
LIMIT = 4 * 1024**2
UUID = re.compile("[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")
HOST = "127.0.0.1"


def unique_keys(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON field")
    return obj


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
    def labels(item, keys):
        for k in keys:
            if k in item and (not isinstance(item[k], str) or len(item[k]) > 256
                              or any(not c.isprintable() for c in item[k])):
                raise ValueError("invalid display label")
    labels(obj, ("name", "subtitle"))
    obj["nodes"] = {}
    for key, node_cfg in aliases.items():
        is_live = bool(re.fullmatch("node-[a-f0-9]{16}", key))
        if not is_live and not re.fullmatch("star-(?:[1-9]|[1-4][0-9]|50)", key):
            raise ValueError("invalid alias")
        if is_live != live:
            continue
        fields = {"name", "type", "region", "flag", "group", "order", "wayfarer", "status"}
        if (not isinstance(node_cfg, dict) or node_cfg.keys() - fields or
                not re.fullmatch("[A-Za-z]{2}", node_cfg.get("flag", "XX")) or
                type(node_cfg.get("wayfarer", False)) is not bool or
                node_cfg.get("status", "paused") not in ("paused", "released") or
                type(node_cfg.get("order", 0)) is not int or abs(node_cfg.get("order", 0)) > 2**31):
            raise ValueError("invalid alias options")
        labels(node_cfg, ("name", "type", "region", "group"))
        obj["nodes"][key] = node_cfg
    return obj


def number(value, maximum=2**53 - 1):
    if type(value) in (int, float) and 0 <= value <= maximum:
        return value
    return None


def percent(used, total):
    total = number(total)
    if total and number(used, total) is not None:
        return round(100 * used / total, 3)
    return None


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
    platform = re.match(r"^(Ubuntu|Debian|CentOS|Alpine|Fedora|Windows|macOS|Linux|Arch Linux|FreeBSD|Rocky Linux)\b",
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
                cpuName=model, os=platform[1] if platform else None, cores=number(info.get("cpu_cores"), 65536) or None,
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
                row[METRICS[key]] = number(point.get("value"), 100 if key == "cpu.usage" else 2**53-1)
    if len(seen) != len(ids)*len(METRICS):
        raise ValueError("incomplete archive")
    return {uid: [records[t] for t in sorted(records)] for uid, records in rows.items()}


def snapshot(port, cache=None):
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
        return {"timestamp": int(time.time()*1000), "nodes": []}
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
    now = int(time.time()*1000)
    if refresh:
        cache.update(ids=ids, until=time.monotonic()+300, archive=parse_archive(results[len(batch)-1], ids, now))
    output = []
    for i, n in enumerate(nodes, 1):
        uid = n["uuid"]
        item = node(n, results[0].get(uid, {}), results[i], now)
        # Keep geography out of the wire projection; use intentional display overrides only.
        item["region"] = item["flag"] = None
        before = item["history"][0]["t"] if item["history"] else now
        past = [r for r in cache["archive"][uid] if now - 21600000 <= r["t"] < before]
        item["history"] = past + item["history"]
        output.append(item)
    return dict(timestamp=now, nodes=output)


class Dashboard(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port, upstream=None, password=None):
        self.upstream = upstream
        self.lock = threading.Lock()
        self.history_cache = {}
        self.slots = threading.BoundedSemaphore(16)
        self.next_sample = 0
        self.cached = None
        if upstream:
            if not password or not re.fullmatch("[!-~]{16,256}", password):
                raise ValueError("set an independent 16–256 character printable ASCII password (no spaces)")
            header = b"Basic " + base64.b64encode(("polaris:" + password).encode())
            self.digest = hashlib.sha256(header).digest()
        super().__init__((HOST, port), Handler)
        self.origin = f"http://{HOST}:{self.server_port}"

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
                    self.cached = json.dumps(snapshot(self.upstream, self.history_cache), allow_nan=False).encode()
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
    args = parser.parse_args()
    if any(not (1024 <= p <= 65535) for p in vars(args).values() if p is not None) or args.port == args.komari_port:
        parser.error("use distinct local ports 1024–65535")
    pwd = None
    if args.komari_port:
        pwd = os.environ.pop("POLARIS_PASSWORD", "") or getpass.getpass("Local SEISAN Polaris password: ")
    with Dashboard(args.port, args.komari_port, pwd) as server:
        del pwd
        print(server.origin, "Komari" if server.upstream else "Demo", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
