"""Offline checks. Optional real upstream acceptance is separate from these tests."""
import base64
import hashlib
import http.client
import json
import secrets
import threading
import unittest
import unittest.mock as mock

import serve


UID = "01234567-89ab-4def-8123-456789abcdef"
NOW = 1735689601000
DATE = "2025-01-01T00:00:00.000123456Z"


class Mapping(unittest.TestCase):
    def setUp(self):
        self.info = {"uuid": UID, "hidden": False, "cpu_cores": 2, "region": "🇫🇷"}
        self.latest = {"client": UID, "online": True, "time": DATE,
                       "ram_total": 100, "ram": 25, "cpu": 0, "net_in": 4, "net_out": 2}

    def test_projection(self):
        for k in ("name", "ipv4", "token", "group", "tags", "cpu_name", "os"):
            self.info[k] = "<b>private</b>"
        row = serve.node(self.info, self.latest, [], NOW)
        self.assertNotIn("private", json.dumps(row))
        self.assertNotIn(UID, json.dumps(row))
        self.assertEqual(row["id"], "node-" + hashlib.sha256(UID.encode()).hexdigest()[:16])
        self.assertEqual((row["cpu"], row["memory"], row["disk"]), (0, 25, None))
        self.assertEqual((row["region"], row["download"], row["upload"]), ("FR", 4, 2))

    def test_bad_values(self):
        for x in (False, -1, "0", {}, [], 2**55, float("inf"), float("nan")):
            self.assertIsNone(serve.number(x))
        self.assertIsNone(serve.percent(1, 0))
        self.assertIsNone(serve.percent(2, 1))
        self.assertEqual(serve.percent(0, 4), 0)

    def test_bad_timestamps(self):
        for value in [None, "123", "2025-01-01T00:00:00", "2025-01-02T00:00:00Z"]:
            with self.assertRaises(ValueError):
                serve.timestamp(value, NOW)
        self.assertEqual(serve.timestamp(DATE, NOW), NOW-1000)

    def test_inactive(self):
        self.assertEqual(serve.node(self.info, {}, [], NOW)["status"], "unknown")
        self.assertIsNone(serve.node(self.info, self.latest, [], NOW+36_000)["cpu"])
        self.latest["online"] = False
        n = serve.node(self.info, self.latest, [], NOW)
        self.assertIsNone(n["cpu"])
        self.assertEqual(n["status"], "offline")

    def test_do_not_join_wrong_node(self):
        self.latest["client"] = "unrelated"
        with self.assertRaises(ValueError):
            serve.node(self.info, self.latest, [], NOW)
        with self.assertRaises(ValueError):
            serve.history(UID, [{"updated_at": DATE, "uuid": "different"}], NOW)

    def test_archive_gaps_and_ram(self):
        series = [{"entity_id": UID, "metric_key": k, "interval_seconds": 300,
                   "downsample_algorithm": "avg", "points": []} for k in serve.METRICS]
        series[1]["points"] = [{"time": DATE, "value": 100}]
        fields = serve.parse_archive({"series": series}, [UID], NOW)[UID][0]
        self.assertIsNone(fields["cpu"])
        self.assertEqual(fields["memoryBytes"], 100)
        self.assertNotIn("memory", fields)
        series[0]["entity_id"] = "other"
        with self.assertRaises(ValueError):
            serve.parse_archive({"series": series}, [UID], NOW)

    @mock.patch("serve.request")
    def test_bad_inventory(self, get):
        for records in [[dict(self.info, uuid="../")], [self.info] * 51, [self.info] * 2,
                        [dict(self.info, hidden=True)]]:
            get.return_value = {"status": "success", "data": records}
            with self.assertRaises(ValueError):
                serve.snapshot(12345)
        self.assertTrue(all(c.args == (12345,) for c in get.call_args_list))

    @mock.patch("serve.request")
    def test_no_fanout_if_empty(self, get):
        get.return_value = {"status": "success", "data": []}
        self.assertEqual(serve.snapshot(12345)["nodes"], [])
        self.assertEqual(get.call_count, 1)

    @mock.patch("serve.http.client.HTTPConnection")
    def test_redirect_not_followed(self, conn):
        conn.return_value.getresponse.return_value.status = 302
        with self.assertRaises(ValueError):
            serve.request(12345)
        conn.assert_called_once_with("127.0.0.1", 12345, timeout=2)
        conn.return_value.request.assert_called_once_with("GET", "/api/nodes")

    @mock.patch("serve.http.client.HTTPConnection")
    def test_size_limit(self, conn):
        r = conn.return_value.getresponse.return_value
        r.status = 200
        r.headers.get_content_type.return_value = "application/json"
        r.read.return_value = b" " * serve.LIMIT + b"0"
        with self.assertRaises(ValueError):
            serve.request(12345)
        r.read.assert_called_once_with(serve.LIMIT + 1)


class Local(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pw = secrets.token_hex(20)
        cls.auth = "Basic " + base64.b64encode(("polaris:" + pw).encode()).decode()
        cls.server = serve.Dashboard(0, 12345, pw)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def get(self, path="/api/snapshot", auth=True, extra=None):
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=2)
        try:
            c.putrequest("GET", path)
            if auth:
                c.putheader("Authorization", self.auth)
            if extra:
                c.putheader(*extra)
            c.endheaders()
            r = c.getresponse()
            self.assertEqual(r.getheader("Cache-Control"), "no-store")
            self.assertIsNone(r.getheader("Access-Control-Allow-Origin"))
            return r.status, r.read()
        finally:
            c.close()

    def test_auth(self):
        self.assertEqual(self.get(auth=False)[0], 401)
        self.assertEqual(self.get(auth=False, extra=("Authorization", "junk"))[0], 401)
        self.assertEqual(self.get(extra=("Authorization", self.auth))[0], 401)
        self.assertEqual(self.get("/config.json", auth=False)[0], 401)

    def test_origin(self):
        for extra in [("Sec-Fetch-Site", "cross-site"), ("Origin", "null"), ("Host", "example.invalid")]:
            self.assertEqual(self.get(extra=extra)[0], 403)

    def test_routes(self):
        for path in ("/admin", "/api/rpc2", "/terminal", "/demo.js", "/../runtime/serve.py", "/data.json"):
            self.assertEqual(self.get(path)[0], 404)
        self.assertEqual(json.loads(self.get("/config.json?mode=demo")[1])["mode"], "live")

    @mock.patch("serve.snapshot")
    def test_failure_is_not_demo(self, snap):
        snap.side_effect = [ValueError("sensitive detail"), {"timestamp": NOW, "nodes": []}]
        self.assertEqual(self.get(), (503, b""))
        self.assertEqual(self.get(), (503, b""))
        self.assertEqual(snap.call_count, 1)
        self.server.next_sample = 0
        self.assertEqual(self.get()[0], 200)
        self.assertEqual(snap.call_count, 2)

    def test_worker_cap(self):
        with serve.Dashboard(0) as server:
            for _ in range(16):
                self.assertTrue(server.slots.acquire(blocking=False))
            with mock.patch.object(server, "shutdown_request") as close:
                server.process_request(None, None)
                close.assert_called_once_with(None)

    def test_password_required(self):
        with self.assertRaises(ValueError):
            serve.Dashboard(0, 12345, "short")


if __name__ == "__main__":
    unittest.main()
