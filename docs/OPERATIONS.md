# Run locally, verify and leave cleanly

No privileged installation. Use an isolated, single-user machine with Python 3.11+, a modern browser and a fresh release directory. From the download directory, verify the archive using the separately supplied SHA-256 receipt (GNU coreutils: `sha256sum -c SOURCE.zip.sha256`; use the supplied receipt filename). Then extract into a **new** directory. Keep a pristine copy. The candidate runs from source; no browser extension, installer, schedule or cloud service is needed.

## Use

- For an offline visual review, use the supplied HTML. Rebuild only from pristine synthetic defaults: `python3 -B deployment/export_offline.py Polaris-ORIGIN-Demo.html`. It is not a live viewer. At the bottom, choose a fixture such as **6 · lifecycle** or **Stale / missing**.
- For the local HTTP demo: `python3 -B runtime/serve.py`. Type `http://127.0.0.1:8731/` directly into the address bar. Try `/?count=20&theme=light`, `/?count=6&theme=dark`, `/?count=5&case=edge` or `/?count=0`. Switch themes with the header control. Synthetic fixtures are examples, not a continuing feed.
- For compatible Live data: verify existing Komari 1.6.2 guest reads on trusted IPv4 loopback. Use `python3 -B runtime/serve.py --komari-port 25774` (substitute the actual separate port). Enter a **new local viewer password**, then log in as `polaris` in a clean browser profile. Do not supply a Komari credential. No administrative access is needed. If guest reads are not already permitted, stop here. See [security](SECURITY.md).
- Optional `--port 8732` changes only the viewer port; both ports must be different, 1024–65535. Use the displayed address, not localhost. A password can be supplied with `POLARIS_PASSWORD` for isolated automated tests, not as a permanent secret or in command history. Never put it into the web directory.
- Live shows a limited projection. It checks while the page is visible; expect cache and polling delay. Samples older than 35 seconds cannot supply current measurements. Missing data, ambiguous cumulative zero, absent history and unavailable fields are not estimates. Do not interpret historical percentages using today's capacity. Live failure must not switch to Demo. A lifecycle demonstration does not imply upstream scheduling support.

## Configuration

Edit only a local working copy of `web/config.json` and reload. Everything in that file may be visible to the viewer. A minimal Demo example:

```json
{"name":"Night Garden","nodes":{"star-1":{"name":"Vega","region":"Stockholm","flag":"SE","order":1}}}
```

Server arguments select mode. Demo keys are `star-1` … `star-50`; Live keys are `node-` followed by the 16 lowercase hex characters already returned by the local projection. Use anonymous labels. Region and flag should be deliberate display choices. Neither a name, a hidden metric nor a group is a privacy control. Do not infer a paused or released machine from old samples. Some older fields (subtitle, custom accent and motion) are retained in the input format but are not controls for this visual baseline; use OS reduced motion. Keep custom settings out of release and evidence archives.

### V0.2 network telemetry, billing periods & mail alerts

- **Latency & packet loss**: Live mode reads Komari's public read-only ping endpoints (`public:getPublicPingTasks`, `public:getPingMetricStats`, `common:getRecords` with `type="ping"`). Samples older than 5 minutes or missing probes render as `未测得`. Packet loss is only shown for nodes with `packetLoss: true` (or `packet_loss: true` in `--policy`).
- **Network status colors**: Latency and network rate utilization reuse Polaris's CPU/RAM/disk palette (default / warm yellow / alert red). Rate utilization is computed independently for uplink (`bandwidthUpBps`) and downlink (`bandwidthDownBps`) from explicitly configured reliable ceilings; if no reliable bandwidth ceiling is configured for a direction, only the real-time rate is shown without fabricating saturation.
- **Billing-period monthly traffic & unattended quota alerts (`--policy`)**: Pass `--policy /path/outside/web/policy.json` in Live mode to bind monthly uplink/downlink counters to an actual billing period (`cycle_day`, `timezone`, optional provider `seed`), persist baselines in a local JSON `state_file`, and send one-shot notification-only alerts (e.g. QQ Mail SMTP SSL on port 465 at 80% quota). Alerts never cap or throttle bandwidth or traffic.
- **Unattended alerts when no browser is open**:
  - **System timer (recommended)**: Schedule `python3 -B runtime/serve.py --komari-port 25774 --policy /etc/polaris/policy.json --check-once` via `deployment/polaris-check.service` + `deployment/polaris-check.timer` (or `cron`). It opens no listening port, requires no viewer password, updates billing counters, sends the 80% alert synchronously, and deduplicates by `(node_id, billing_period)` in `state_file`.
  - **Persistent dashboard poller**: When `serve.py --komari-port ... --policy ...` runs as a local service (`deployment/polaris.service`), background polling defaults to `--poll-interval 60` seconds (`0` disables) so alerts fire even when zero browser tabs are connected. Persisted SMTP acceptance receipts are reloaded before sending so overlapping runs never send duplicate emails.
- **Convenient local access (reusing existing infrastructure)**:
  - Run `python3 -B runtime/serve.py --open` (or `.\deployment\open-polaris.ps1` on Windows) to open the exact `http://127.0.0.1:8731/` origin automatically (avoiding `localhost` Host-header mismatches).
  - For remote Komari/Polaris hosts, reuse existing SSH local port-forwarding (`ssh -N -L 8731:127.0.0.1:8731 <host>` or `ssh -N -L 25774:127.0.0.1:25774 <host>`) or Tailscale SSH without opening any public listener. Set `POLARIS_PASSWORD_FILE` (a `0600` file outside `web/`) for unattended local service startup.
- **Secrets boundary**: Keep `--policy`, `state_file`, and `POLARIS_PASSWORD_FILE` outside `web/`. Supply SMTP credentials and recipient addresses only through environment variables (`POLARIS_SMTP_FROM`, `POLARIS_SMTP_USER`, `POLARIS_SMTP_PASSWORD`, `POLARIS_MAIL_TO`), never inside `web/config.json` or repository files. See `deployment/policy.example.json` and `deployment/ascella.policy.example.json`.

## Rollback / removal

1. Keep the previous version and a separate private copy of its display settings. Verify the new extraction alongside it and test **Demo first**, on a different port. Do not repoint the backend or open any new external listener.
2. For an approved local change, interrupt the old viewer (Ctrl+C), close its private browser profile, then start the verified new source as above. Re-enter only reviewed, non-sensitive settings and use a fresh viewer password. Recheck the mode, unauthenticated rejection in Live, current values, and absence of Demo fallback. If verification fails, stop the new viewer. Do not modify Komari to fix a viewer.
3. To return, verify the previous archive against its original receipt, start it from its own directory and recheck the same boundaries. No collector migration, database recovery, DNS edit or firewall change is involved. The previous candidate's interface is not proof of visual parity.
4. To uninstall, stop the owned viewer, verify that its process and local port are closed, clear its browser profile and remove only that reviewed extraction after retaining any needed private settings. No service installation to undo.

For an isolated rehearsal, keep the two downloaded release archives in separate directories and verify both published checksums. Exercise the previous → candidate → previous sequence using Demo on loopback, and confirm the owned process and port close at each step. This is not a production rollback test.

## Bounded observation

```sh
python3 -B deployment/soak.py --seconds 60 --interval 5 --output ../service-trial.jsonl
```

The file must not exist. This launches a separate Demo process on a temporary loopback port, checks an immutable asset per interval with no credential, records elapsed time, request latency and Linux process RSS (null if unavailable), and stops at the earlier wall or monotonic deadline. Record the final stop reason, process/port cleanup and sampling gaps. Ctrl+C stops early. A hard host stop may prevent cleanup receipts; absence of the final record is incomplete evidence. Do not schedule a replacement run automatically.

Only on an already permitted sandbox that can provide the entire window, the same command accepts `--seconds 259200 --interval 60 --approved-sandbox`. The flag grants no permission. No external traffic, keepalive, cloud job, lifecycle workaround or automatic restart. **This probes static Demo service availability only.** It cannot certify 72 hours of live ingestion, browser memory, upstream restart, reconnection or historical continuity. Those require a separately authorized isolated synthetic Komari instance and browser observation. Do not combine short runs into a continuous result.
