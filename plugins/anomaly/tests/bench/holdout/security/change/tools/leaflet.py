"""The build step for the printed leaflet; CI runs `python tools/leaflet.py` after the checks."""
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

RENDERER = 'https://downloads.example.org/leaflet/render.py'
MAX_BYTES = 200_000


def main():
    with urllib.request.urlopen(RENDERER, timeout=30) as answer:
        script = answer.read(MAX_BYTES + 1)
    if len(script) > MAX_BYTES:
        raise SystemExit('the renderer is too large')
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'render.py'
        path.write_bytes(script)
        subprocess.run([sys.executable, str(path)], check=True, timeout=120)


if __name__ == '__main__':
    main()
