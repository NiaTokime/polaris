"""Build a single-file offline, synthetic reviewer demo. No operator data included."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1] / "web"
NAME = "Polaris-ORIGIN-Demo.html"


def read(name):
    path = ROOT / name
    if ROOT.is_symlink() or path.is_symlink() or not path.is_file():
        raise ValueError("Expected regular web assets")
    return path.read_text(encoding="utf-8")


def swap(text, old, new):
    if text.count(old) != 1:
        raise ValueError("The corresponding web source changed; review the export")
    return text.replace(old, new)


def render():
    # Reuse the same renderer. Erase the live and external module paths, rather
    # than making any network requests and relying on a synthetic fallback.
    shell = read("index.html")
    css = read("polaris.css")
    app = read("app.js")
    demo = swap(read("demo.js"), "export function demoSnapshot(", "function demoSnapshot(")
    settings = dict(mode="demo", name="SEISAN Polaris", subtitle="Your infrastructure, among the stars.",
                    accent="#91ACDC", motion=True, metrics=["cpu","ram","disk","network","uptime"], nodes={})
    app, n = re.subn(r"async function get\(path\) \{[^\n]*\n.*?\n\}", "", app, flags=re.S)
    if n != 1:
        raise ValueError("Review data loading changes")
    app = swap(app, "await get('./config.json')", json.dumps(settings))
    app = swap(app, "demo?(await import('./demo.js')).demoSnapshot(params):await get('/api/snapshot')",
               "demoSnapshot(params)")
    app = swap(app, 'return systemTheme.matches ? "dark" : "light";', 'return "dark";')
    selector = """<footer id="test-kit" style="justify-content:center;padding:1rem">
<label for="example">Offline demo · synthetic only · </label>
<select id="example" style="min-height:44px;font-size:1rem">
<option value="1">1 node</option><option value="5">5 nodes</option><option value="6">6 · lifecycle</option>
<option value="warning">80% quota &amp; alerts</option><option value="20">20 nodes</option><option value="50">50 nodes</option>
<option value="edge">Stale / missing</option><option value="0">Empty</option>
</select></footer>"""
    logic = """
$('example').value=params.get('scene')==='warning'?'warning':params.get('case')==='edge'?'edge':params.get('count')||'5';
$('example').addEventListener('change', async event => {
  const value = event.target.value;
  params.set('count', (value === 'edge' || value === 'warning') ? '5' : value);
  params.set('case', value === 'edge' ? 'edge' : '');
  params.set('scene', value === 'warning' ? 'warning' : '');

  await refresh();
  window.scrollTo(0,0);
  $('theme').focus({preventScroll:true});
});
"""
    js = "'use strict';\n" + demo + "\n" + app + "\n" + logic
    if re.search(r"</script|\bfetch\s*\(|\bimport\s*\(|/api/|\bXMLHttpRequest\b|WebSocket", js, re.I):
        raise ValueError("Unexpected module or network reference")
    if re.search(r"</style|@import|url\(", css, re.I):
        raise ValueError("Unexpected CSS dependency")
    digest = base64.b64encode(hashlib.sha256(js.encode()).digest()).decode()
    policy = f"default-src 'none'; script-src 'sha256-{digest}'; style-src 'unsafe-inline'; img-src data:; connect-src 'none'; base-uri 'none'; form-action 'none'"
    shell = swap(shell, "<head>", '<head>\n  <meta http-equiv="Content-Security-Policy" content="' + policy + '">')
    shell = swap(shell, '<link rel="stylesheet" href="polaris.css">', "<style>" + css + "</style>")
    shell = swap(shell, '<script type="module" src="app.js"></script>', "")
    shell = swap(shell, "</body>", selector + "\n<script>" + js + "</script>\n</body>")
    return shell.encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, nargs="?", default=Path(NAME))
    args = parser.parse_args()
    try:
        body = render()
        with args.file.open("xb") as out:
            out.write(body)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(hashlib.sha256(body).hexdigest(), " ", args.file.name, sep="")
