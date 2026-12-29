"""Download the source archives listed in sources.toml into a folder.

Run by the release workflow: `python3 packaging/fetch_sources.py files`. A file
whose checksum is wrong is not kept, and the run fails.
"""

from __future__ import annotations

import hashlib
import sys
import time
import tomllib
import urllib.request
from pathlib import Path

SOURCES = Path(__file__).with_name("sources.toml")
TRIES = 3


def download(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "release-build"})
    for attempt in range(1, TRIES):
        try:
            with urllib.request.urlopen(request, timeout=120) as reply:
                return reply.read()
        except OSError as exc:
            print(f"  try {attempt} failed: {exc}", file=sys.stderr)
            time.sleep(10 * attempt)
    with urllib.request.urlopen(request, timeout=120) as reply:
        return reply.read()


def fetch(folder: Path, sources: Path = SOURCES) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    for source in tomllib.loads(sources.read_text("utf-8"))["source"]:
        print(source["file"])
        data = download(source["url"])
        found = hashlib.sha256(data).hexdigest()
        if found != source["sha256"]:
            raise SystemExit(f"{source['file']}: checksum is {found}, expected {source['sha256']}")
        path = folder / source["file"]
        path.write_bytes(data)
        written.append(path)
    return written


if __name__ == "__main__":
    fetch(Path(sys.argv[1]))
