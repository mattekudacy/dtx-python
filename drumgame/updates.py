"""Asking GitHub, at most once a day, whether there is a newer release.

Nothing about the player or their songs is sent: it is one request for the name
of the latest release. A failure says nothing and is tried again next time.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from drumgame.scores import default_path

LATEST = "https://api.github.com/repos/mattekudacy/dtx-python/releases/latest"
DOWNLOAD_PAGE = "https://mattekudacy.github.io/drumfreaks/"
EVERY_S = 24 * 60 * 60
TIMEOUT_S = 5

Opener = Callable[..., Any]  # urllib.request.urlopen, or a stand-in in tests


def parse(version: str) -> tuple[int, ...] | None:
    """ "v0.1.3" or "0.1.3" as numbers; None for anything else ("dev", a beta)."""
    found = re.fullmatch(r"v?(\d+(?:\.\d+)*)", version.strip())
    return None if found is None else tuple(int(n) for n in found.group(1).split("."))


def _urlopen(request: urllib.request.Request, timeout: float) -> Any:
    return urllib.request.urlopen(request, timeout=timeout)


def _fetch(opener: Opener) -> str:
    request = urllib.request.Request(LATEST, headers={"User-Agent": "DrumFreaks"})
    with opener(request, timeout=TIMEOUT_S) as response:
        return str(json.loads(response.read(1 << 20))["tag_name"])


def newer_than(
    current: str,
    path: Path | None = None,
    opener: Opener | None = None,
    now: float | None = None,
) -> str:
    """The latest release's version if it is newer than `current`, else ""."""
    mine = parse(current)
    if mine is None:
        return ""
    path = path or default_path().with_name("updates.json")
    now = time.time() if now is None else now
    latest = ""
    try:
        kept = json.loads(path.read_text("utf-8"))
        if 0 <= now - float(kept["at"]) < EVERY_S:
            latest = str(kept["latest"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    if not latest:
        try:
            latest = _fetch(opener or _urlopen)
        except Exception:  # offline, rate limited, a changed reply: not the player's problem
            return ""
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"at": now, "latest": latest}), "utf-8")
        except OSError:
            pass
    theirs = parse(latest)
    return latest.lstrip("v") if theirs is not None and theirs > mine else ""


class Check:
    """`newer_than` off the game's thread. `newer` is "" until there is news."""

    def __init__(self, current: str) -> None:
        self.newer = ""
        self._current = current
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        """Once; asking again does nothing."""
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def _run(self) -> None:
        self.newer = newer_than(self._current)

    def wait(self) -> None:
        if self._thread is not None:
            self._thread.join()
