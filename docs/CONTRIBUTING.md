# Local verification

This private candidate is not accepting public contributions. Keep the UI extraction traceable; separate source reuse from changes needed to display a limited, read-only projection. No private labels or live credentials in tests. Do not change upstream access to make a check succeed.

From a verified extraction use Python 3.11+; the projection tests also use Node.js 20+ with built-in modules.

```sh
python3 -B -m unittest discover -s runtime
node tests/origin_contract.mjs
python3 -B deployment/export_offline.py test-demo.html
python3 -B deployment/soak.py --seconds 20 --interval 2 --output ../probe.jsonl
```

Use fresh outputs and check that test counts are nonzero. If an approved **isolated** matching Komari 1.6.2 executable is already available, `python3 -B tests/origin_loopback.py --komari /absolute/path/to/komari` tests it with synthetic data through the local adapter. Use only a disposable environment, never a production binary path, active data directory or user session. An unavailable dependency means NOT RUN, not pass.

When proposing a correction include the minimum synthetic fixture, previous and expected results, environment, privacy impact, and regression tests. Compare themes, reduced-motion settings, history and unavailable data on the same viewport and payload. A phone-sized window is not a phone.
