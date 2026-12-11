"""Latency calibration: work out `audio.offset_ms` from hits against a click.

The player hits any pad on every click. Each hit is paired with the click
nearest to it; the median of (hit - click) is how late the player lands as the
game sees it. That gap mixes audio output delay, input delay and the player's
own habit, and the judge cannot tell them apart, so one number covers all of it.

The clock turns a hit stamp into song time as `perf - anchor + offset`, so a
player who lands `x` late is brought back onto the beat by `offset = -x`.
No pygame in here.
"""

from __future__ import annotations

import os
import re
import statistics
import tempfile
import tomllib
from bisect import bisect_left
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

WINDOW_S = 0.300  # a hit further than this from every click is not a try at one
MIN_HITS = 12
MAX_SPREAD_MS = 35.0  # beyond this the hits are too uneven to trust a median
MAD_TO_SIGMA = 1.4826  # scales a median absolute deviation to a standard deviation


@dataclass(frozen=True, slots=True)
class Calibration:
    offset_ms: int  # what to put in audio.offset_ms
    median_ms: float  # median of (hit - click); positive = late
    spread_ms: float  # robust standard deviation of the same
    used: int  # hits that were paired with a click and counted
    reliable: bool
    problem: str | None = None  # why it is not reliable


def _nearest(clicks: Sequence[float], t: float) -> int:
    i = bisect_left(clicks, t)
    if i == 0:
        return 0
    if i == len(clicks):
        return len(clicks) - 1
    return i if clicks[i] - t < t - clicks[i - 1] else i - 1


def pair_hits(
    clicks: Sequence[float], hits: Sequence[float], window_s: float = WINDOW_S
) -> dict[int, float]:
    """Pair hits with clicks: {click index: hit - click}.

    A hit is paired with its nearest click, and only if that is within
    `window_s`. If several hits land on one click (a double trigger, a flam)
    the one closest to the click wins.
    """
    ordered = sorted(clicks)
    best: dict[int, float] = {}
    for t in hits:
        if not ordered:
            break
        k = _nearest(ordered, t)
        delta = t - ordered[k]
        if abs(delta) > window_s:
            continue
        if k not in best or abs(delta) < abs(best[k]):
            best[k] = delta
    return best


def analyze(
    clicks: Sequence[float],
    hits: Sequence[float],
    first_counted: float = 0.0,
    window_s: float = WINDOW_S,
    min_hits: int = MIN_HITS,
    max_spread_ms: float = MAX_SPREAD_MS,
) -> Calibration:
    """Turn click times and hit times (both in song time, clock offset 0) into
    a suggested offset. Clicks before `first_counted` (the count-in and a
    warm-up) take part in pairing but their hits are not counted."""
    ordered = sorted(clicks)
    paired = pair_hits(ordered, hits, window_s)
    deltas = [d for k, d in paired.items() if ordered[k] >= first_counted]
    if not deltas:
        return Calibration(0, 0.0, 0.0, 0, False, "No hits were close enough to a click.")
    median = statistics.median(deltas)
    mad = statistics.median(abs(d - median) for d in deltas)
    median_ms, spread_ms = median * 1000, mad * MAD_TO_SIGMA * 1000
    problem = None
    if len(deltas) < min_hits:
        problem = f"Only {len(deltas)} hits counted; at least {min_hits} are needed."
    elif spread_ms > max_spread_ms:
        problem = f"Your timing was too uneven ({spread_ms:.0f} ms) to read an offset from."
    return Calibration(
        offset_ms=-round(median_ms),
        median_ms=median_ms,
        spread_ms=spread_ms,
        used=len(deltas),
        reliable=problem is None,
        problem=problem,
    )


# -- saving ------------------------------------------------------------------

_SECTION = re.compile(r"^\s*\[([^\[\]]+)\]\s*(#.*)?$")
_KEY = re.compile(r"^\s*offset_ms\s*=")


def with_audio_offset(text: str, offset_ms: int) -> str:
    """`text` (a config TOML) with `[audio] offset_ms` set; the rest is untouched."""
    new_line = f"offset_ms = {int(offset_ms)}"
    lines = text.splitlines()
    section: str | None = None
    header_at: int | None = None
    for i, line in enumerate(lines):
        m = _SECTION.match(line)
        if m:
            section = m.group(1).strip()
            if section == "audio" and header_at is None:
                header_at = i
        elif section == "audio" and _KEY.match(line):
            lines[i] = new_line
            return "\n".join(lines) + "\n"
    if header_at is not None:
        lines.insert(header_at + 1, new_line)
    else:
        if lines and lines[-1].strip():
            lines.append("")
        lines += ["[audio]", new_line]
    return "\n".join(lines) + "\n"


def save_offset(path: str | Path, offset_ms: int) -> None:
    """Write `[audio] offset_ms` into the config file at `path`, creating it if
    needed. The result is parsed back before anything is replaced, so a file
    this cannot edit safely is left alone and ValueError is raised."""
    path = Path(path)
    old = path.read_text("utf-8") if path.exists() else ""
    new = with_audio_offset(old, offset_ms)
    try:
        ok = tomllib.loads(new).get("audio", {}).get("offset_ms") == int(offset_ms)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"{path} is not valid TOML after the edit: {exc}") from exc
    if not ok:
        raise ValueError(f"could not set audio.offset_ms in {path}; edit it by hand")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".config-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(new)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise
