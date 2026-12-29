"""The song clock, anchored to time.perf_counter()."""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable

# Audio callbacks are only ever late, never early, so of the last few readings
# of "where is the anchor" the smallest is the most truthful one.
OBSERVE_WINDOW = 48
OBSERVE_SLEW = 0.1  # share of the remaining error corrected per observation
OBSERVE_SNAP_S = 0.25  # a bigger error than this is a restart, not drift


class SongClock:
    """Song time = perf_counter time since the anchor, plus an offset.

    `offset_s` is the calibration offset: positive values make the game
    treat everything (hits and visuals) as happening later in the song.

    On its own the clock free-runs on perf_counter. When audio is playing,
    `observe` pulls it onto the sound card's sample clock, so the music and the
    judging cannot drift apart however long the song is.
    """

    def __init__(
        self,
        offset_s: float = 0.0,
        time_fn: Callable[[], float] = time.perf_counter,
        rate: float = 1.0,
    ) -> None:
        self.offset_s = offset_s
        self.rate = rate  # song seconds per real second: 0.7 is practice at 70% speed
        self._time_fn = time_fn
        self._anchor: float | None = None
        self._paused_at: float | None = None  # perf time when paused
        self._observed: deque[float] = deque(maxlen=OBSERVE_WINDOW)
        # How far the song clock was from the sound card at the last report, in
        # seconds, before it was corrected. For the diagnostics overlay. The first
        # report after a start is the clock locking on, not drift, so it is skipped.
        self.last_error_s = 0.0

    @property
    def running(self) -> bool:
        return self._anchor is not None and self._paused_at is None

    @property
    def paused(self) -> bool:
        return self._paused_at is not None

    def start(self, start_at: float = 0.0) -> None:
        """Start now, with the song at `start_at` seconds (negative = lead-in)."""
        self._anchor = self._time_fn() - start_at / self.rate
        self._paused_at = None
        self._observed.clear()
        self.last_error_s = 0.0

    def hold(self, song_time: float) -> None:
        """Stand still with `now()` at `song_time` (wait mode)."""
        t = self._time_fn()
        self._anchor = t - (song_time / self.rate - self.offset_s)
        self._paused_at = t
        self._observed.clear()

    def to_song_time(self, perf_time: float) -> float:
        """Convert a perf_counter stamp (e.g. a HitEvent time) to song time."""
        if self._anchor is None:
            raise RuntimeError("clock not started")
        return (perf_time - self._anchor + self.offset_s) * self.rate

    def now(self) -> float:
        if self._paused_at is not None:
            return self.to_song_time(self._paused_at)
        return self.to_song_time(self._time_fn())

    def observe(self, song_time: float, perf_time: float) -> None:
        """Report that at `perf_time` the speakers play `song_time`.

        `song_time` is without the calibration offset, and should already have
        the device's output latency taken off. Ignored while paused.
        """
        if self._anchor is None or self._paused_at is not None:
            return
        first = not self._observed
        self._observed.append(perf_time - song_time / self.rate)
        error = min(self._observed) - self._anchor
        if not first:
            self.last_error_s = error
        if first or abs(error) > OBSERVE_SNAP_S:
            self._anchor += error
        else:
            self._anchor += OBSERVE_SLEW * error

    def pause(self) -> None:
        if self.running:
            self._paused_at = self._time_fn()

    def resume(self) -> None:
        if self._paused_at is not None and self._anchor is not None:
            self._anchor += self._time_fn() - self._paused_at
            self._paused_at = None
            self._observed.clear()
