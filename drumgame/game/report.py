"""What happened in a run, worked out from the judge: no pygame in here.

The results screen draws this; weak-spot practice will read it too.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass

from drumgame.game.judge import Judge, Judgement

BINS = 20  # the histogram runs from -good to +good in this many steps
MIN_HITS_FOR_BIAS = 8  # fewer hits than this say nothing about a habit
BIAS_MS = 8.0  # a lane this far from the beat on average is worth mentioning


@dataclass(frozen=True)
class LaneReport:
    lane: str
    total: int  # notes the player was asked to hit in this lane
    perfect: int
    good: int
    miss: int
    stray: int
    mean_ms: float | None  # average of hit timing, positive = late; None with no hits

    @property
    def hit(self) -> int:
        return self.perfect + self.good

    @property
    def accuracy(self) -> float:
        return self.hit / self.total if self.total else 1.0

    @property
    def bias(self) -> str | None:
        """'late' or 'early' if this lane is consistently off, else None."""
        if self.mean_ms is None or self.hit < MIN_HITS_FOR_BIAS or abs(self.mean_ms) < BIAS_MS:
            return None
        return "late" if self.mean_ms > 0 else "early"


@dataclass(frozen=True)
class BarReport:
    index: int  # 0-based bar
    start: float  # song time the bar begins
    total: int
    miss: int


@dataclass(frozen=True)
class Report:
    histogram: tuple[int, ...]  # BINS counts, early to late
    good_s: float  # the histogram's half-width
    lanes: tuple[LaneReport, ...]  # in the order the lanes first appear in the chart
    bars: tuple[BarReport, ...]  # only bars that had notes to play
    mean_ms: float | None  # overall: positive = late
    spread_ms: float | None  # standard deviation of hit timing

    def weak_spots(self, count: int = 3, max_bars: int = 4) -> list[tuple[int, int]]:
        """Stretches of bars to practise, worst first, as (first, last) 0-based bar
        indexes. Each starts at a bad bar and grows over neighbours that also had
        misses, up to `max_bars`; stretches never overlap."""
        missed = {b.index: b for b in self.bars if b.miss}
        taken: set[int] = set()
        spots: list[tuple[int, int]] = []
        for b in self.worst_bars(len(self.bars)):
            if b.index in taken:
                continue
            lo, hi = _extend((b.index, b.index), missed, taken, max_bars)
            taken.update(range(lo, hi + 1))
            spots.append((lo, hi))
            if len(spots) == count:
                break
        return spots

    def worst_bars(self, n: int = 4) -> list[BarReport]:
        """The bars with the most misses (ties: the earlier), only ones with a miss."""
        bad = [b for b in self.bars if b.miss > 0]
        return sorted(bad, key=lambda b: (-b.miss / b.total, -b.miss, b.index))[:n]


def _extend(spot: tuple[int, int], missed: dict[int, BarReport], taken: set[int], room: int):
    """Grow `spot` over neighbouring bars that also had misses, worst first."""
    lo, hi = spot
    while hi - lo + 1 < room:
        near = [missed[i] for i in (lo - 1, hi + 1) if i in missed and i not in taken]
        if not near:
            break
        pick = max(near, key=lambda b: (b.miss / b.total, b.miss))
        lo, hi = min(lo, pick.index), max(hi, pick.index)
    return lo, hi


def bar_of(t: float, bar_times: Sequence[float]) -> int:
    """The 0-based bar a song time falls in."""
    return max(0, bisect_right(bar_times, t) - 1)


def build_report(judge: Judge, bar_times: Sequence[float]) -> Report:
    notes = judge.notes
    good_s = judge.windows.good_s
    hist = [0] * BINS
    lane_order: list[str] = []
    counts: dict[str, list[int]] = {}  # lane -> [total, perfect, good, miss]
    lane_deltas: dict[str, list[float]] = {}
    bar_counts: dict[int, list[int]] = {}  # bar -> [total, miss]
    all_deltas: list[float] = []

    for i, note in enumerate(notes):
        result = judge.results[i]
        if result is None:
            continue  # not played: outside a practice loop, or still ahead
        if note.lane not in counts:
            lane_order.append(note.lane)
            counts[note.lane] = [0, 0, 0, 0]
            lane_deltas[note.lane] = []
        c = counts[note.lane]
        c[0] += 1
        bar = bar_of(note.time, bar_times)
        b = bar_counts.setdefault(bar, [0, 0])
        b[0] += 1
        if result is Judgement.MISS:
            c[3] += 1
            b[1] += 1
            continue
        c[1 if result is Judgement.PERFECT else 2] += 1
        delta = judge.deltas[i]
        if delta is None:
            continue
        lane_deltas[note.lane].append(delta)
        all_deltas.append(delta)
        k = int((delta + good_s) / (2 * good_s) * BINS)
        hist[min(BINS - 1, max(0, k))] += 1

    for lane in judge.stray_lanes:
        if lane not in counts:
            lane_order.append(lane)
            counts[lane] = [0, 0, 0, 0]
            lane_deltas[lane] = []

    lanes = []
    for lane in lane_order:
        total, perfect, good, miss = counts[lane]
        d = lane_deltas[lane]
        lanes.append(
            LaneReport(
                lane,
                total,
                perfect,
                good,
                miss,
                judge.stray_lanes.get(lane, 0),
                sum(d) / len(d) * 1000 if d else None,
            )
        )
    bars = tuple(
        BarReport(i, bar_times[i] if i < len(bar_times) else 0.0, total, miss)
        for i, (total, miss) in sorted(bar_counts.items())
    )
    mean = sum(all_deltas) / len(all_deltas) * 1000 if all_deltas else None
    spread = None
    if len(all_deltas) > 1 and mean is not None:
        m = mean / 1000
        spread = (sum((x - m) ** 2 for x in all_deltas) / (len(all_deltas) - 1)) ** 0.5 * 1000
    return Report(tuple(hist), good_s, tuple(lanes), bars, mean, spread)
