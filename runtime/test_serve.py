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


class V02TelemetryAndPolicy(unittest.TestCase):
    def test_display_config_v02_fields(self):
        key = "node-" + "a" * 16
        cfg = {
            "mode": "live",
            "nodes": {
                key: {
                    "name": "Ascella",
                    "packetLoss": True,
                    "quotaBytes": 2000000000000,
                    "quotaWarnPercent": 80,
                    "quotaDirection": "both",
                    "bandwidthUpBps": 100000000,
                    "bandwidthDownBps": 200000000,
                    "latencyWarnMs": 80,
                    "latencyHighMs": 180,
                    "probeLabel": "东京探测",
                    "mailLabel": "QQ 邮件",
                }
            },
        }
        parsed = serve.display_config(json.dumps(cfg), True)
        self.assertEqual(parsed["nodes"][key]["quotaBytes"], 2000000000000)
        for bad in [
            {"latencyWarnMs": 200, "latencyHighMs": 100},
            {"quotaBytes": 0},
            {"quotaBytes": True},
            {"quotaDirection": "all"},
            {"bandwidthUpBps": -10},
            {"smtpPassword": "secret"},
        ]:
            with self.assertRaises(ValueError):
                serve.display_config(json.dumps({"nodes": {key: bad}}), True)

    def test_billing_period_boundaries(self):
        # 2026-12-10T00:00:00Z
        ms = 1796860800000
        p1, _, _ = serve.billing_period(ms, cycle_day=1)
        self.assertEqual(p1, "2026-12")
        p15, _, _ = serve.billing_period(ms, cycle_day=15)
        self.assertEqual(p15, "2026-11-15")
        # 2026-12-20T00:00:00Z
        p15b, _, _ = serve.billing_period(ms + 10 * 86400_000, cycle_day=15)
        self.assertEqual(p15b, "2026-12-15")

    def test_ping_parsers(self):
        lat, loss, ts = serve.parse_ping_metric_stats({
            "stats": [
                {"window_start": "2025-01-01T00:00:00Z", "latest_ms": 28.4, "loss_percent": 1.5}
            ]
        }, NOW)
        self.assertEqual((lat, loss), (28.4, 1.5))
        self.assertEqual(ts, NOW - 1000)
        # Stale metric stats rejected
        self.assertEqual(serve.parse_ping_metric_stats({
            "stats": [{"window_start": "2024-12-31T23:00:00Z", "latest_ms": 20.0, "loss_percent": 0.0}]
        }, NOW), (None, None, None))
        # Legacy common:getRecords ping parser with packet loss (-1)
        lat2, loss2, ts2 = serve.parse_ping_records({
            "records": [
                {"task_id": 1, "time": "2025-01-01T00:00:00Z", "value": 24.0},
                {"task_id": 1, "time": "2025-01-01T00:00:00Z", "value": 30.0},
                {"task_id": 1, "time": "2025-01-01T00:00:00Z", "value": -1},
                {"task_id": 1, "time": "2025-01-01T00:00:00Z", "value": 26.0},
            ]
        }, 1, NOW)
        self.assertEqual((lat2, loss2), (26.0, 25.0))
        self.assertEqual(ts2, NOW - 1000)

    def test_policy_rejects_web_directory(self):
        import tempfile, pathlib
        with tempfile.TemporaryDirectory() as tmp:
            p = pathlib.Path(tmp) / "policy.json"
            p.write_text(json.dumps({"state_file": str(serve.WEB / "leak.json")}), encoding="utf-8")
            with self.assertRaises(ValueError):
                serve.load_policy(p)

    def test_monthly_counter_and_qq_mail_evidence(self):
        import os, tempfile, pathlib
        nid = "node-" + hashlib.sha256(UID.encode()).hexdigest()[:16]
        with tempfile.TemporaryDirectory() as tmp:
            state_path = pathlib.Path(tmp) / "state.json"
            policy_path = pathlib.Path(tmp) / "policy.json"
            policy_path.write_text(json.dumps({
                "state_file": str(state_path),
                "mail": {
                    "enabled": True,
                    "provider_label": "QQ 邮件",
                    "smtp_host": "smtp.qq.com",
                    "smtp_port": 465,
                    "from_env": "TEST_POLARIS_FROM",
                    "user_env": "TEST_POLARIS_USER",
                    "password_env": "TEST_POLARIS_PASS",
                    "to_env": "TEST_POLARIS_TO",
                    "retry_seconds": 300,
                },
                "nodes": {
                    nid: {
                        "label": "Ascella",
                        "packet_loss": True,
                        "bandwidth_up_bps": 100_000_000,
                        "billing": {
                            "cycle_day": 1,
                            "timezone": "UTC",
                            "seed": {"period": "2025-01", "tx_bytes": 700_000_000_000, "rx_bytes": 800_000_000_000},
                        },
                        "quota": {"limit_bytes": 2_000_000_000_000, "direction": "both",
                                  "warn_percent": 80, "mail_alert": True},
                    }
                },
            }), encoding="utf-8")
            policy = serve.load_policy(policy_path)
            sent_events = []
            done = threading.Event()

            def fake_mailer(env, subject, body):
                sent_events.append((env["host"], subject, body))
                done.set()

            rt = serve.PolicyRuntime(policy, mailer=fake_mailer)
            base_item = {"id": nid, "status": "online", "updatedAt": NOW,
                         "uploadTotal": 100_000_000_000, "downloadTotal": 100_000_000_000}
            # 1.50 TB / 2.00 TB -> 75% (below 80%, mail idle)
            out1 = rt.update_node(dict(base_item), NOW)
            self.assertEqual(out1["monthUpload"], 700_000_000_000)
            self.assertEqual(out1["monthDownload"], 800_000_000_000)
            self.assertFalse(out1["monthPartial"])
            self.assertEqual(out1["quotaMailState"], "idle")

            # Add +120 GB TX -> 1.62 TB / 2.00 TB (81%), without env vars -> unconfigured
            out2 = rt.update_node({**base_item, "uploadTotal": 220_000_000_000}, NOW + 5000)
            self.assertEqual(out2["monthUpload"], 820_000_000_000)
            self.assertEqual(out2["quotaMailState"], "unconfigured")
            self.assertEqual(sent_events, [])

            # Counter reset -> never decreases monthly total, marks partial=True
            out3 = rt.update_node({**base_item, "uploadTotal": 10_000, "downloadTotal": 10_000}, NOW + 10000)
            self.assertEqual(out3["monthUpload"], 820_000_000_000)
            self.assertTrue(out3["monthPartial"])

            # Provide SMTP env vars -> triggers real delivery once and persists accepted state
            env_patch = {
                "TEST_POLARIS_FROM": "sender@example.invalid",
                "TEST_POLARIS_USER": "sender@example.invalid",
                "TEST_POLARIS_PASS": "not-a-real-secret",
                "TEST_POLARIS_TO": "receiver@example.invalid",
            }
            with mock.patch.dict(os.environ, env_patch, clear=False):
                out4 = rt.update_node({**base_item, "uploadTotal": 20_000, "downloadTotal": 20_000}, NOW + 15000)
                self.assertEqual(out4["quotaMailState"], "pending")
                self.assertTrue(done.wait(timeout=3))
                out5 = rt.update_node({**base_item, "uploadTotal": 30_000, "downloadTotal": 30_000}, NOW + 20000)
                self.assertEqual(out5["quotaMailState"], "sent")
                self.assertEqual(len(sent_events), 1)
                self.assertIn("未对网络速度或流量进行任何限制", sent_events[0][2])
                # Reload from state_file -> deduplicated, stays sent without re-sending
                rt2 = serve.PolicyRuntime(policy, mailer=fake_mailer)
                out6 = rt2.update_node({**base_item, "uploadTotal": 40_000, "downloadTotal": 40_000}, NOW + 25000)
                self.assertEqual(out6["quotaMailState"], "sent")
                self.assertEqual(len(sent_events), 1)

    def test_check_once_unattended_160tb_and_cross_process_dedup(self):
        import os, tempfile, pathlib
        nid = "node-" + hashlib.sha256(UID.encode()).hexdigest()[:16]
        with tempfile.TemporaryDirectory() as tmp:
            state_path = pathlib.Path(tmp) / "state.json"
            policy_path = pathlib.Path(tmp) / "policy.json"
            policy_path.write_text(json.dumps({
                "state_file": str(state_path),
                "mail": {
                    "enabled": True,
                    "provider_label": "QQ 邮件",
                    "smtp_host": "smtp.qq.com",
                    "smtp_port": 465,
                    "from_env": "TEST_POLARIS_FROM",
                    "user_env": "TEST_POLARIS_USER",
                    "password_env": "TEST_POLARIS_PASS",
                    "to_env": "TEST_POLARIS_TO",
                    "retry_seconds": 300,
                },
                "nodes": {
                    nid: {
                        "label": "Ascella",
                        "packet_loss": True,
                        "billing": {
                            "cycle_day": 1,
                            "timezone": "UTC",
                            "seed": {"period": "2025-01", "tx_bytes": 799_000_000_000, "rx_bytes": 800_000_000_000},
                        },
                        "quota": {"limit_bytes": 2_000_000_000_000, "direction": "both",
                                  "warn_percent": 80, "mail_alert": True},
                    }
                },
            }), encoding="utf-8")
            policy = serve.load_policy(policy_path)
            sent_events = []

            def fake_mailer(env, subject, body):
                sent_events.append((env["host"], subject, body))

            # Stale instance started BEFORE mail was sent (simulates dashboard + timer overlap)
            stale_rt = serve.PolicyRuntime(policy, mailer=fake_mailer, sync_mail=True)

            env_patch = {
                "TEST_POLARIS_FROM": "sender@example.invalid",
                "TEST_POLARIS_USER": "sender@example.invalid",
                "TEST_POLARIS_PASS": "not-a-real-secret",
                "TEST_POLARIS_TO": "receiver@example.invalid",
            }
            tx_counter = {"v": 10_000_000_000}

            def fake_snapshot(port, cache, rt):
                item = {"id": nid, "status": "online", "updatedAt": NOW,
                        "uploadTotal": tx_counter["v"], "downloadTotal": 10_000_000_000}
                return {"timestamp": NOW, "nodes": [rt.update_node(item, NOW)]}

            with mock.patch.dict(os.environ, env_patch, clear=False), mock.patch("serve.snapshot", side_effect=fake_snapshot):
                # 1.599 TB (below 1.60 TB threshold) -> idle, 0 emails
                s1 = serve.check_once(12345, policy, mailer=fake_mailer)
                self.assertEqual(s1["nodes"][0]["quotaMailState"], "idle")
                self.assertEqual(len(sent_events), 0)

                # +1 GB -> exact 1.600 TB (80.0%) -> synchronous SMTP send, 1 email
                tx_counter["v"] += 1_000_000_000
                s2 = serve.check_once(12345, policy, mailer=fake_mailer)
                self.assertEqual(s2["nodes"][0]["quotaMailState"], "sent")
                self.assertEqual(len(sent_events), 1)

                # Subsequent timer runs at 1.65 TB -> deduplicated, still 1 email
                tx_counter["v"] += 50_000_000_000
                s3 = serve.check_once(12345, policy, mailer=fake_mailer)
                self.assertEqual(s3["nodes"][0]["quotaMailState"], "sent")
                self.assertEqual(len(sent_events), 1)

                # Overlapping stale PolicyRuntime merges persisted receipt -> 0 duplicate email
                item = {"id": nid, "status": "online", "updatedAt": NOW + 5000,
                        "uploadTotal": tx_counter["v"], "downloadTotal": 10_000_000_000}
                stale_rt.update_node(item, NOW + 5000)
                self.assertEqual(item["quotaMailState"], "sent")
                self.assertEqual(len(sent_events), 1)

    def test_background_poller_runs_without_browser(self):
        polled = threading.Event()

        def fake_snap(port, cache, rt):
            polled.set()
            return {"timestamp": NOW, "nodes": []}

        pw = secrets.token_hex(20)
        policy = {"state_file": None, "mail": {"enabled": False}, "nodes": {}}
        with mock.patch("serve.snapshot", side_effect=fake_snap):
            with serve.Dashboard(0, 12345, pw, policy=policy, poll_interval=0.05) as srv:
                self.assertTrue(polled.wait(timeout=2))
            self.assertFalse(srv._poller.is_alive())

    def test_probe_icmp_windows_dns_failure_is_unknown(self):
        fake_proc = mock.Mock(returncode=1, stdout="Ping request could not find host invalid.test.")
        with mock.patch("serve.platform.system", return_value="Windows"), \
             mock.patch("serve.subprocess.run", return_value=fake_proc):
            self.assertEqual(serve.probe_icmp("invalid.test", count=4), (None, None, None))

    def test_password_file_boundary(self):
        import tempfile, pathlib
        with tempfile.TemporaryDirectory() as tmp:
            ok = pathlib.Path(tmp) / "pw.txt"
            ok.write_text("a" * 20 + "\n", encoding="ascii")
            self.assertEqual(serve.read_password_file(ok), "a" * 20)
        with self.assertRaises(ValueError):
            serve.read_password_file(serve.WEB / "config.json")


if __name__ == "__main__":
    unittest.main()
