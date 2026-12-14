"""Copy the release's self-contained Demo assets, never an operator's config."""
import argparse
from pathlib import Path
import hashlib
import json

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ('index.html', 'polaris.css', 'app.js', 'demo.js')
DEFAULTS = {
    'mode': 'demo',
    'name': 'SEISAN Polaris',
    'subtitle': 'Your infrastructure, among the stars.',
    'accent': '#91ACDC',
    'motion': True,
    'metrics': ['cpu', 'ram', 'disk', 'network', 'uptime'],
    'nodes': {},
}


def export(output):
    root = ROOT / 'web'
    if root.is_symlink():
        raise ValueError('Refusing a symlinked web directory')
    assets = {}
    for name in ASSETS:
        path = root / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f'Expected a regular release file: {name}')
        assets[name] = path.read_bytes()
    assets['config.json'] = (json.dumps(DEFAULTS, indent=2) + '\n').encode()
    output.mkdir(mode=0o700, exist_ok=False)
    hashes = {}
    for name, data in assets.items():
        with (output / name).open('xb') as f:
            f.write(data)
        hashes[name] = hashlib.sha256(data).hexdigest()
    return hashes


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dest', type=Path, help='new directory, must not already exist')
    args = parser.parse_args()
    try:
        result = export(args.dest)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, sort_keys=True, indent=2))
