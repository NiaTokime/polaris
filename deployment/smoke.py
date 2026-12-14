"""Fresh-copy release smoke: stdlib only, no paid services or production data."""
from contextlib import closing
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ('index.html', 'polaris.css', 'app.js', 'demo.js', 'config.json')
HOST = '127.0.0.1'


def check(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def request(port, path):
    with closing(HTTPConnection(HOST, port, timeout=2)) as client:
        client.request('GET', path)
        r = client.getresponse()
        return r.status, r.read()


def test():
    start = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix='polaris-smoke-') as d:
        tree = Path(d)
        for folder, paths in [('web', ASSETS),
                              ('deployment', ['export_demo.py']),
                              ('runtime', ['serve.py'])]:
            (tree / folder).mkdir()
            for name in paths:
                path = ROOT / folder / name
                check(not path.is_symlink() and path.is_file(), 'Expected a regular release file')
                shutil.copyfile(path, tree / folder / name)
        env = {k: os.environ[k] for k in ('SYSTEMROOT', 'TEMP', 'TMP') if k in os.environ}
        cmd = [sys.executable, '-I', '-B', 'deployment/export_demo.py', 'output']
        result = subprocess.run(cmd, cwd=tree, env=env, check=True, capture_output=True, timeout=10)
        directory = tree / 'output'
        hashes = json.loads(result.stdout)
        check(set(hashes) == set(ASSETS) == {p.name for p in directory.iterdir()}, 'Unexpected asset list')
        for name, digest in hashes.items():
            check(hashlib.sha256((directory / name).read_bytes()).hexdigest() == digest, name)
        check(json.loads((directory / 'config.json').read_bytes())['mode'] == 'demo', 'Expected synthetic demo')
        check(subprocess.run(cmd, cwd=tree, env=env, capture_output=True, timeout=10).returncode != 0,
              'Must not overwrite an existing directory')
        with socket.socket() as reserve:
            reserve.bind((HOST, 0))
            port = reserve.getsockname()[1]
        ready = time.perf_counter()
        proc = subprocess.Popen([sys.executable, '-B', 'runtime/serve.py', '--port', str(port)],
                                cwd=tree, env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            while True:
                check(proc.poll() is None, 'Demo process exited before first response')
                try:
                    status, body = request(port, '/')
                    break
                except ConnectionRefusedError:
                    check(time.perf_counter() - ready < 8, 'Demo startup timed out')
                    time.sleep(.02)
            elapsed = time.perf_counter() - ready
            check(status == 200 and body == (tree / 'web/index.html').read_bytes(), 'Index mismatch')
            for name in ASSETS[1:]:
                status, data = request(port, '/' + name)
                check(status == 200, 'Missing asset: ' + name)
                if name == 'config.json':
                    check(json.loads(data).get('mode') == 'demo', 'Unexpected mode')
                else:
                    check(data == (tree / 'web' / name).read_bytes(), 'Asset mismatch: ' + name)
            code = request(port, '/runtime/serve.py')[0]
            check(code in (400, 403, 404), 'Source path not blocked')
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3)
        print(json.dumps(dict(case='fresh-copy-loopback-demo', result='PASS',
                              verified_assets=len(hashes), source_path_status=code,
                              export_overwrite_refused=True, child_stopped=proc.poll() is not None,
                              first_http_ms=round(elapsed*1000, 1),
                              total_ms=round((time.perf_counter()-start)*1000, 1),
                              python=sys.version.split()[0])))


if __name__ == '__main__':
    test()
