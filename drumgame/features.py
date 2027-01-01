"""Switches for features that can be turned off.

`SHIPPED` is what a release does. In a source checkout, a `.env` file beside
pyproject.toml (never committed) or an environment variable changes it:
`DRUMGAME_TITLE_SCREEN=0` for the `title_screen` switch.
"""

import os
from pathlib import Path

SHIPPED = {
    "title_screen": True,  # the count-in and logo before the main menu
    "practice_modes": True,  # M in a song: build up, fills, changes, watch then play
    "progress": True,  # Training > Progress
    "stage_failure": True,  # the setting that ends a song when the gauge empties
    "tempo_warning": True,  # a card on the lanes before the tempo changes
}

ROOT = Path(__file__).resolve().parent.parent
PREFIX = "DRUMGAME_"


def _dotenv() -> dict[str, str]:
    """The checkout's `.env`. An installed or packaged game reads none."""
    if not (ROOT / "pyproject.toml").is_file():
        return {}
    try:
        text = (ROOT / ".env").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    pairs = (line.split("=", 1) for line in text.splitlines() if "=" in line)
    return {key.strip(): value.strip().strip("\"'") for key, value in pairs}


def enabled(name: str) -> bool:
    """Whether `name` is on: the environment, then `.env`, then `SHIPPED`."""
    default = SHIPPED[name]
    key = PREFIX + name.upper()
    value = os.environ.get(key, _dotenv().get(key, "")).lower()
    if value in ("1", "true", "on", "yes"):
        return True
    if value in ("0", "false", "off", "no"):
        return False
    return default
