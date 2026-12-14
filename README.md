# SEISAN Polaris

*Your infrastructure, among the stars.* · [简体中文](README.zh-CN.md)

SEISAN Polaris is a read-only dashboard for a small fleet. The number on each resource bar follows its gradient; an eclipse and a text warning signal pressure. Switch between day and night, open a card's history, and distinguish intermittent machines from permanent ones. Gaps are not zero load. This candidate restores the **Astral Dream** interface from its original source; it is not a second monitoring backend.

**v0.1.0-beta.1 · public preview.** Chinese interface. [MIT license](LICENSE) · [Artwork and third-party notices](docs/NOTICE.md) · [Security boundary](docs/SECURITY.md).

## First look

Build the offline preview with the command below, then open **Polaris-ORIGIN-Demo.html** locally, even offline. It uses synthetic samples; it neither monitors a machine nor requires a login. Do not upload it to an online viewer. [Try both themes on a phone](docs/DEVICES.md).

Or, from this source directory, use Python 3.11+ and a modern browser. No package install, cloud account or data collector is needed:

```sh
python3 -B runtime/serve.py
```

Enter `http://127.0.0.1:8731/` in the address bar. Check the Demo label. Open history, then compare `/?theme=light&count=5` with `/?theme=dark&count=5`. Stop with Ctrl+C. Windows: use `py -3` instead of `python3`. To rebuild the offline preview, run `python3 -B deployment/export_offline.py Polaris-ORIGIN-Demo.html` with a fresh output name. Do not open `web/index.html` by itself.

## Use an existing Komari instance

Only use a **trusted single-user machine** with a compatible, guest-readable Komari **1.6.2** instance already restricted to IPv4 loopback. Stop the demo first. If that instance is on port 25774:

```sh
python3 -B runtime/serve.py --komari-port 25774
```

Set a unique viewer password at the prompt (16–256 printable ASCII characters, no spaces). Open the same local address in a clean browser profile; enter `polaris` and that local password. Never supply Komari credentials. Check a current measurement against the source. If it is unavailable, do not relax upstream permissions. Live data must never fall back to synthetic samples.

The adapter cannot protect an exposed backend. It is not a public service, a multi-user access-control system or a terminal. [Configure and roll back](docs/OPERATIONS.md) · [Run checks](docs/CONTRIBUTING.md) · [Changes](docs/CHANGELOG.md) · [Maintenance](docs/ROADMAP.md) · [Attribution](docs/NOTICE.md).
