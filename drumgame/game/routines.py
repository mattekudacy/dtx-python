"""Practice modes that move the loop for you. No pygame in here.

Each is a routine: it says which bars to loop and whether this pass is the
game's to play, and hears at the end of each pass whether it was clean (every
note hit and none extra). Bars are counted from 0.
"""

from __future__ import annotations

import itertools
from bisect import bisect_right
from collections.abc import Sequence
from statistics import median

from drumgame.chart.model import TimedNote

TOMS = ("tom_hi", "tom_mid", "tom_floor")
FILL_TOMS = 3  # a bar with this many tom hits is a fill
FILL_EXTRA = 4  # or with this many more snare and tom hits than usual
SAME = 0.6  # two bars this alike play the same groove
DIFFERENT = 0.5  # and this unlike, another one
CHUNK = 2  # bars watched, then played

Span = tuple[int, int]  # first and last bar


def bar_contents(
    notes: Sequence[TimedNote], bar_times: Sequence[float]
) -> list[set[tuple[str, int]]]:
    """What each bar asks for: (lane, sixteenth of the bar)."""
    bars: list[set[tuple[str, int]]] = [set() for _ in bar_times]
    usual = median([b - a for a, b in itertools.pairwise(bar_times)] or [2.0])
    for note in notes:
        i = max(bisect_right(bar_times, note.time + 1e-6) - 1, 0)
        long = bar_times[i + 1] - bar_times[i] if i + 1 < len(bar_times) else usual
        bars[i].add((note.lane, round((note.time - bar_times[i]) / long * 16)))
    return bars


def find_fills(bars: Sequence[set[tuple[str, int]]]) -> list[int]:
    toms = [sum(lane in TOMS for lane, _ in bar) for bar in bars]
    busy = [t + sum(lane == "snare" for lane, _ in bar) for t, bar in zip(toms, bars, strict=True)]
    played = [n for n, bar in zip(busy, bars, strict=True) if bar]
    usual = median(played) if played else 0
    return [
        i
        for i, bar in enumerate(bars)
        if bar and (toms[i] >= FILL_TOMS or busy[i] >= usual + FILL_EXTRA)
    ]


def _alike(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a or b else 1.0


def find_changes(bars: Sequence[set[tuple[str, int]]]) -> list[int]:
    """Bars where a new groove starts and stays: one bar of something else (a
    fill) is not a change."""
    out = []
    for i in range(1, len(bars) - 1):
        new = bars[i]
        if (
            new
            and _alike(new, bars[i + 1]) >= SAME
            and _alike(new, bars[i - 1]) < DIFFERENT
            and (i < 2 or _alike(new, bars[i - 2]) < DIFFERENT)
        ):
            out.append(i)
    return out


class BuildUp:
    """One bar, and a bar more after each clean pass, up to the whole stretch."""

    title = "Build up"
    watching = False

    def __init__(self, first: int, last: int) -> None:
        self.first, self.last, self.count = first, last, 1

    @property
    def span(self) -> Span:
        return self.first, self.first + self.count - 1

    def record(self, clean: bool) -> None:
        if clean:
            self.count = min(self.count + 1, self.last - self.first + 1)

    def describe(self) -> str:
        return f"build up: {self.count} of {self.last - self.first + 1} bars"


class Drill:
    """Loop one stretch until it is clean, then the next, round and round."""

    watching = False

    def __init__(self, title: str, spans: Sequence[Span]) -> None:
        self.title, self.spans, self.at = title, list(spans), 0

    @property
    def span(self) -> Span:
        return self.spans[self.at]

    def record(self, clean: bool) -> None:
        if clean:
            self.at = (self.at + 1) % len(self.spans)

    def describe(self) -> str:
        return f"{self.title.lower()}: {self.at + 1} of {len(self.spans)}"


class WatchThenPlay(Drill):
    """The game plays a stretch, then you do; until yours is clean it takes turns."""

    def __init__(self, spans: Sequence[Span]) -> None:
        super().__init__("Watch then play", spans)
        self.watching = True

    def record(self, clean: bool) -> None:
        if not self.watching:
            super().record(clean)
        self.watching = not self.watching

    def describe(self) -> str:
        turn = "watch" if self.watching else "your turn"
        return f"{turn}: {self.at + 1} of {len(self.spans)}"


Routine = BuildUp | Drill


def routines(
    notes: Sequence[TimedNote],
    bar_times: Sequence[float],
    section_times: Sequence[float] = (),
    within: Span | None = None,
) -> list[Routine]:
    """The modes this chart has something for, kept to the bars `within`."""
    bars = bar_contents(notes, bar_times)
    played = [i for i, bar in enumerate(bars) if bar]
    first, last = within or ((played[0], played[-1]) if played else (0, -1))
    if last < first:
        return []

    def inside(found: Sequence[int]) -> list[int]:
        return [i for i in found if first <= i <= last and bars[i]]

    out: list[Routine] = [BuildUp(first, last)]
    fills = inside(find_fills(bars))
    if fills:  # with the bar before, to run into it
        out.append(Drill("Fills", [(max(i - 1, first), i) for i in fills]))
    marked = sorted({max(bisect_right(bar_times, t + 1e-6) - 1, 0) for t in section_times} - {0})
    changes = [i for i in inside(marked or find_changes(bars)) if i > 0]
    if changes:
        out.append(Drill("Section changes", [(i - 1, i) for i in changes]))
    chunks = [(i, min(i + CHUNK - 1, last)) for i in range(first, last + 1, CHUNK)]
    out.append(WatchThenPlay([c for c in chunks if any(bars[c[0] : c[1] + 1])]))
    return out
