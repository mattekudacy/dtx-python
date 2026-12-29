"""Practice state: playback speed and a looped section. No pygame in here.

Speed moves in steps and only takes effect once the player stops pressing the
key, because changing it means re-stretching the song. The loop is whole bars:
the start is the beginning of the bar you are in, the end is the end of it.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Sequence

SPEED_STEP = 0.05
MIN_SPEED, MAX_SPEED = 0.5, 1.0
SETTLE_S = 0.7  # wait this long after the last speed key before acting on it
MIN_LOOP_S = 0.25
CLEAN_PASSES = 2  # clean passes in a row before the speed trainer goes faster
CLEAN_PERFECT = 0.8  # share of notes that must be perfect for a pass to count as clean


class SpeedTrainer:
    """Raises the speed a step after a few clean loop passes in a row.

    A pass is clean when every note was hit, none were strays, and most were
    perfect. Anything else starts the count again. At full speed it is done.
    """

    def __init__(self, needed: int = CLEAN_PASSES) -> None:
        self.needed = needed
        self.streak = 0
        self.done = False

    def record(self, total: int, perfect: int, good: int, stray: int, speed: float) -> float | None:
        """Score one loop pass played at `speed`. Returns the faster speed to go
        to, or None to stay."""
        if self.done or total <= 0:
            return None
        clean = perfect + good >= total and stray == 0 and perfect >= total * CLEAN_PERFECT
        self.streak = self.streak + 1 if clean else 0
        if self.streak < self.needed:
            return None
        self.streak = 0
        faster = clamp_speed(speed + SPEED_STEP)
        if faster <= speed:
            self.done = True
            return None
        return faster

    def describe(self, speed: float) -> str:
        if self.done:
            return "speed trainer: full speed reached"
        return f"speed trainer: {self.streak}/{self.needed} clean passes"


class Practice:
    def __init__(self, bar_times: Sequence[float], end_time: float, speed: float = 1.0) -> None:
        self.bar_times = list(bar_times) or [0.0]
        self.end_time = end_time
        self.speed = clamp_speed(speed)  # what is playing now
        self.pending: float | None = None  # what the player has asked for
        self._pending_at = 0.0
        self.loop_start: float | None = None
        self.loop_end: float | None = None
        self.passes = 0
        self.trainer: SpeedTrainer | None = None
        self.wait = False  # wait mode: the song stops until the next note is played

    # -- speed ---------------------------------------------------------------

    def nudge_speed(self, direction: int, wall: float) -> float:
        """Ask for a slower (-1) or faster (+1) speed. Returns what is now asked for."""
        current = self.speed if self.pending is None else self.pending
        self.pending = clamp_speed(current + direction * SPEED_STEP)
        self._pending_at = wall + SETTLE_S
        return self.pending

    def due_speed(self, wall: float) -> float | None:
        """The new speed to switch to, once the player has settled on one."""
        if self.pending is None or wall < self._pending_at:
            return None
        asked, self.pending = self.pending, None
        return asked if abs(asked - self.speed) > 1e-9 else None

    # -- loop ----------------------------------------------------------------

    def bar_index(self, t: float) -> int:
        """Index of the bar containing song time `t` (the first bar before the song)."""
        return max(bisect_right(self.bar_times, t) - 1, 0)

    def mark_start(self, now: float) -> float:
        self.loop_start = self.bar_times[self.bar_index(now)]
        return self.loop_start

    def mark_end(self, now: float) -> float:
        """The end of the bar `now` is in (the song's end for the last bar)."""
        nxt = self.bar_index(now) + 1
        self.loop_end = self.bar_times[nxt] if nxt < len(self.bar_times) else self.end_time
        return self.loop_end

    def set_loop_bars(self, first: int, last: int) -> tuple[float, float]:
        """Loop bars `first` to `last` (0-based, inclusive)."""
        first = min(max(first, 0), len(self.bar_times) - 1)
        last = min(max(last, first), len(self.bar_times) - 1)
        self.loop_start = self.bar_times[first]
        self.loop_end = (
            self.bar_times[last + 1] if last + 1 < len(self.bar_times) else self.end_time
        )
        self.passes = 0
        return self.loop_start, self.loop_end

    def clear_loop(self) -> None:
        self.loop_start = self.loop_end = None
        self.passes = 0

    @property
    def window(self) -> tuple[float, float] | None:
        """(start, end) in song time once both ends are set and make a loop."""
        if self.loop_start is None or self.loop_end is None:
            return None
        if self.loop_end - self.loop_start < MIN_LOOP_S:
            return None
        return self.loop_start, self.loop_end

    def wrap_due(self, now: float) -> bool:
        w = self.window
        return w is not None and now >= w[1]

    def describe(self) -> str:
        """One line for the screen: the speed and the loop, whichever are in play."""
        parts: list[str] = []
        if self.wait:
            parts.append("wait mode")
        if self.trainer is not None:
            parts.append(self.trainer.describe(self.speed))
        if self.pending is not None:
            parts.append(f"{self.speed * 100:.0f}% -> {self.pending * 100:.0f}%")
        elif self.speed < 1.0:
            parts.append(f"{self.speed * 100:.0f}% speed")
        w = self.window
        if w is not None:
            first = self.bar_index(w[0]) + 1
            last = max(self.bar_index(w[1] - 1e-6) + 1, first)
            span = f"bar {first}" if first == last else f"bars {first}-{last}"
            parts.append(f"loop {span}, pass {self.passes + 1}")
        elif self.loop_start is not None:
            parts.append(f"loop starts at bar {self.bar_index(self.loop_start) + 1}")
        elif self.loop_end is not None:
            parts.append(f"loop ends at bar {self.bar_index(self.loop_end - 1e-6) + 1}")
        return "    ".join(parts)


def clamp_speed(speed: float) -> float:
    return round(min(MAX_SPEED, max(MIN_SPEED, speed)), 2)
