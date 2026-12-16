"""Read-only policy contract: real loopback HTTP, instrumented synthetic upstream."""
import base64
from contextlib import closing, redirect_stderr, redirect_stdout
import datetime as dt
import http.client
import http.server
import io
import json
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))
import serve

UID = "01234567-89ab-4def-8123-456789abcdef"
HOST = "127.0.0.1"


class Guest(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, obj, status=200):
        body = json.dumps(obj).encode()
        self.send_response_only(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass  # caller intentionally timed out

    def record(self, body=None):
        self.server.events.append((self.command, self.path, set(k.lower() for k in self.headers), body))

    def do_GET(self):
        self.record()
        if self.server.fault == "slow":
            time.sleep(2.4)
        if self.server.fault == "down":
            return self.respond({"diagnostic": self.server.canary}, 503)
        return self.respond({"status": "success", "data": [
            dict(uuid=UID, name=self.server.canary, token=self.server.canary,
                 hidden=self.server.fault == "hidden", region="NZ", ipv4="192.0.2.17",
                 cpu_name="Intel " + self.server.canary, os="Debian 12 " + self.server.canary)]})

    def do_POST(self):
        batch = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.record(batch)
        now = dt.datetime.now(dt.timezone.utc)
        if self.server.fault == "stale":
            now -= dt.timedelta(seconds=80)
        samples = {"common:getNodesLatestStatus": {
            UID: dict(client=UID, online=True, time=now.isoformat(), cpu=0, note=self.server.canary)},
            "public:getClientRecentRecords": [],
            "public:queryMetrics": {"series": [dict(entity_id=UID, metric_key=k,
                interval_seconds=300, downsample_algorithm="avg", points=[]) for k in serve.METRICS]},
            "public:getPublicPingTasks": [] if self.server.fault == "no_ping" else [
                dict(id=1, name=self.server.canary, clients=[UID])],
            "public:getPingMetricStats": {"stats": [
                dict(window_start=now.isoformat(), latest_ms=26.5, loss_percent=1.0)]}}
        self.respond([dict(jsonrpc="2.0", id=item["id"], result=samples[item["method"]]) for item in batch])


class ReadOnly(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.upstream = http.server.ThreadingHTTPServer((HOST, 0), Guest)
        cls.upstream.canary = secrets.token_hex(16)
        pw = secrets.token_hex(24)
        cls.auth = "Basic " + base64.b64encode(("polaris:" + pw).encode()).decode()
        cls.dashboard = serve.Dashboard(0, cls.upstream.server_port, pw)
        for server in (cls.upstream, cls.dashboard):
            th = threading.Thread(target=server.serve_forever, args=(.05,), daemon=True)
            th.start()
            cls.addClassCleanup(th.join, 3)
            cls.addClassCleanup(server.server_close)
            cls.addClassCleanup(server.shutdown)

    def setUp(self):
        self.upstream.events = []
        self.upstream.fault = ""
        self.dashboard.next_sample = 0
        self.dashboard.history_cache.clear()

    def ask(self, path="/api/snapshot", method="GET", headers=None, body=None):
        auth = {"Authorization": self.auth}
        auth.update(headers or {})
        with closing(http.client.HTTPConnection(HOST, self.dashboard.server_port, timeout=5)) as c:
            c.request(method, path, body, auth)
            r = c.getresponse()
            data = r.read()
            self.assertEqual(r.getheader("Cache-Control"), "no-store")
            self.assertIsNone(r.getheader("Access-Control-Allow-Origin"))
            self.assertIsNone(r.getheader("Server"))
            self.assertNotIn(self.auth.encode(), data)
            self.assertNotIn(self.upstream.canary.encode(), data)
            return r.status, data

    def test_local_only_and_credential_separation(self):
        self.assertEqual(self.dashboard.server_address[0], HOST)
        for path in ("/", "/app.js", "/config.json", "/polaris.css", "/api/snapshot"):
            self.assertEqual(self.ask(path, headers={"Authorization": "invalid"})[0], 401)
        self.assertEqual(self.upstream.events, [])
        for path in ("/", "/app.js", "/config.json", "/polaris.css"):
            self.assertEqual(self.ask(path)[0], 200)
        self.assertEqual(self.upstream.events, [])

    def test_rejected_methods_and_routes_never_reach_backend(self):
        for verb in ("POST", "PATCH", "PUT", "DELETE", "OPTIONS", "HEAD", "TRACE"):
            self.assertEqual(self.ask(method=verb)[0], 405)
        for route in ("/api/admin", "/api/login", "/api/rpc2", "/api/nodes",
                      "/demo.js", "/.git/config", "/runtime/serve.py", "/other.json"):
            self.assertEqual(self.ask(route)[0], 404)
        self.assertEqual(self.ask(body=b"not a query")[0], 400)
        self.assertEqual(self.upstream.events, [])

    def test_origin_and_host_checks_precede_sampling(self):
        for header in [{"Origin": "https://other.invalid"}, {"Host": "example.invalid"},
                       {"Sec-Fetch-Site": "same-site"}, {"Sec-Fetch-Site": "cross-site"}]:
            self.assertEqual(self.ask(headers=header)[0], 403)
        self.assertEqual(self.upstream.events, [])

    def test_guest_method_set_no_passthrough(self):
        status, data = self.ask("/api/snapshot?filter=ignored",
                                headers={"Cookie": "synthetic=" + self.upstream.canary})
        self.assertEqual(status, 200)
        self.assertNotIn(b"192.0.2.17", data)
        self.assertNotIn(UID.encode(), data)
        node = json.loads(data)["nodes"][0]
        self.assertIsNone(node["region"])
        self.assertIsNone(node["flag"])
        self.assertIsNone(node["cpuName"])
        self.assertEqual(node["cpu"], 0)
        self.assertEqual(node["latencyMs"], 26.5)
        self.assertEqual(node["lossPercent"], 1.0)
        self.assertNotIn("ignored", repr(self.upstream.events))
        self.assertEqual([(m, p) for m, p, _, _ in self.upstream.events],
                         [("GET", "/api/nodes"), ("POST", "/api/rpc2"),
                          ("POST", "/api/rpc2"), ("POST", "/api/rpc2")])
        for _, _, headers, _ in self.upstream.events:
            self.assertFalse(headers & {"cookie", "authorization", "proxy-authorization"})
        allowed_methods = {
            "common:getNodesLatestStatus", "public:getClientRecentRecords", "public:queryMetrics",
            "public:getPublicPingTasks", "public:getPingMetricStats", "common:getRecords",
        }
        all_methods = [op["method"] for m, _, _, body in self.upstream.events if m == "POST" for op in body]
        self.assertTrue(set(all_methods) <= allowed_methods)
        self.assertEqual([op["method"] for op in self.upstream.events[1][3]], [
            "common:getNodesLatestStatus", "public:getClientRecentRecords", "public:queryMetrics"])

    def test_missing_ping_tasks_yields_unknown_without_error(self):
        self.upstream.fault = "no_ping"
        status, data = self.ask()
        self.assertEqual(status, 200)
        node = json.loads(data)["nodes"][0]
        self.assertIsNone(node["latencyMs"])
        self.assertIsNone(node["lossPercent"])

    def test_bad_configuration_refused_silently(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(serve, "WEB", Path(folder)):
            for invalid in [json.dumps({"token": self.upstream.canary}),
                            '{"name":"a","name":"b"}', '"oops"', ' ' * 65537,
                            '{"nodes":{"star-1":{"password":"invalid"}},"metrics":7}']:
                (Path(folder) / "config.json").write_text(invalid)
                self.assertEqual(self.ask("/config.json"), (503, b""))

    def test_demo_cannot_publish_live_mapping(self):
        key = "node-" + "a" * 16
        cfg = dict(mode="demo", name="private label", nodes={key: {"name": "restricted"}})
        self.assertEqual(serve.display_config(json.dumps(cfg), False),
                         {"mode": "demo", "name": "SEISAN Polaris", "nodes": {}})
        self.assertEqual(serve.display_config(json.dumps(cfg), True)["nodes"], cfg["nodes"])
        for invalid in [{"token": "extra"}, {"name": {"password": "value"}}, {"status": "online"}]:
            with self.assertRaises(ValueError):
                serve.display_config(json.dumps({"nodes": {key: invalid}}), True)

    def test_private_header_only_is_not_a_demo(self):
        private = {"name": "private label", "subtitle": "internal", "mode": "live"}
        public = serve.display_config(json.dumps(private), False)
        self.assertEqual(public, {"name": "SEISAN Polaris", "mode": "demo", "nodes": {}})
        self.assertEqual(serve.display_config(json.dumps(private), True)["name"], private["name"])

    def test_export_discards_even_a_mislabeled_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp)
            root = Path(__file__).resolve().parents[1]
            shutil.copytree(root / "web", tree / "web")
            (tree / "deployment").mkdir()
            shutil.copyfile(root / "deployment/export_demo.py", tree / "deployment/export_demo.py")
            (tree / "web/config.json").write_text(json.dumps(dict(name=self.upstream.canary)))
            proc = subprocess.run([sys.executable, "-I", "-B", "deployment/export_demo.py", "out"],
                                  cwd=tree, timeout=10, check=True, capture_output=True)
            self.assertNotIn(self.upstream.canary.encode(), proc.stdout + proc.stderr)
            for file in (tree / "out").iterdir():
                self.assertNotIn(self.upstream.canary.encode(), file.read_bytes())
            exported = json.loads((tree / "out/config.json").read_bytes())
            self.assertEqual((exported["mode"], exported["name"], exported["nodes"]),
                             ("demo", "SEISAN Polaris", {}))

    def test_unavailable_is_not_cached_as_success_and_logs_are_empty(self):
        with redirect_stderr(io.StringIO()) as err, redirect_stdout(io.StringIO()) as out:
            self.assertEqual(self.ask()[0], 200)
            self.dashboard.next_sample = 0
            self.upstream.fault = "down"
            self.assertEqual(self.ask(), (503, b""))
            self.upstream.fault = ""
            self.assertEqual(self.ask(), (503, b""))
            self.dashboard.next_sample = 0
            self.assertEqual(self.ask()[0], 200)
        self.assertEqual((out.getvalue(), err.getvalue()), ("", ""))

    def test_hidden_node_fails_before_rpc(self):
        self.upstream.fault = "hidden"
        self.assertEqual(self.ask(), (503, b""))
        self.assertEqual(len(self.upstream.events), 1)

    def test_stale_preserves_timestamp_not_live_readings(self):
        self.upstream.fault = "stale"
        row = json.loads(self.ask()[1])["nodes"][0]
        self.assertGreater(int(time.time()*1000)-row["updatedAt"], 35000)
        self.assertIsNone(row["cpu"])

    def test_upstream_socket_timeout(self):
        self.upstream.fault = "slow"
        self.assertEqual(self.ask(), (503, b""))
        self.assertEqual(len(self.upstream.events), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
