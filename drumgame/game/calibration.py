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

import statistics
from bisect import bisect_left
from collections.abc import Sequence
from dataclasses import dataclass

WINDOW_S = 0.300  # a hit further than this from every click is not a try at one
MIN_HITS = 12
MAX_SPREAD_MS = 35.0  # beyond this the hits are too uneven to trust a median
MAD_TO_SIGMA = 1.4826  # scales a median absolute deviation to a standard deviation
RUN_MIN_HITS = 20  # a run with fewer hits says too little to change a setting
RUN_MIN_SHIFT_MS = 10.0  # closer to the beat than this is not worth correcting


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


def suggest_shift(deltas: Sequence[float]) -> int | None:
    """What to add to `audio.offset_ms` after a run whose hits landed `deltas`
    seconds from their notes (positive = late), or None if the run does not show
    a steady habit worth correcting."""
    if len(deltas) < RUN_MIN_HITS:
        return None
    median = statistics.median(deltas)
    mad = statistics.median(abs(d - median) for d in deltas)
    if abs(median) * 1000 < RUN_MIN_SHIFT_MS or mad * MAD_TO_SIGMA * 1000 > MAX_SPREAD_MS:
        return None
    return -round(median * 1000)
