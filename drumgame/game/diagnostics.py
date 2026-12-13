"""The diagnostics overlay (F3): the numbers that show whether timing is sound.

Everything here is measured, not assumed: how long frames take, how steadily the
sound card asks for audio, how far the song clock is from the sound card's, and
how long a hit waits between the pad and the game seeing it.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import pairwise
from typing import Protocol

FRAMES_KEPT = 240
INPUTS_KEPT = 64
ERRORS_KEPT = 240


@dataclass(frozen=True)
class Spread:
    """The average and the worst of some readings."""

    mean: float
    worst: float
    count: int


def spread(values: Iterable[float]) -> Spread | None:
    vals = list(values)
    if not vals:
        return None
    return Spread(sum(vals) / len(vals), max(vals), len(vals))


class _Clock(Protocol):
    last_error_s: float


class _Engine(Protocol):
    sample_rate: int
    buffer_frames: int
    late_callbacks: int

    def callback_log(self) -> tuple[tuple[float, float, int], ...]: ...


class Diagnostics:
    def __init__(self) -> None:
        self.visible = False
        self._frame_s: deque[float] = deque(maxlen=FRAMES_KEPT)
        self._last_wall: float | None = None
        self._input_s: deque[float] = deque(maxlen=INPUTS_KEPT)
        self._clock_error_s: deque[float] = deque(maxlen=ERRORS_KEPT)

    def toggle(self) -> None:
        self.visible = not self.visible

    # -- feeding it ----------------------------------------------------------

    def frame(self, wall: float) -> None:
        """Call once per frame with the time of the frame."""
        if self._last_wall is not None:
            self._frame_s.append(wall - self._last_wall)
        self._last_wall = wall

    def input_delay(self, seconds: float) -> None:
        """Time a hit waited between the pad and the game taking it off the queue."""
        self._input_s.append(max(0.0, seconds))

    def clock_error(self, seconds: float) -> None:
        self._clock_error_s.append(seconds)

    def reset(self) -> None:
        """Forget the readings, e.g. after a long pause that would skew them."""
        self._frame_s.clear()
        self._last_wall = None
        self._clock_error_s.clear()

    # -- reading it ----------------------------------------------------------

    def lines(self, engine: _Engine | None) -> list[str]:
        out = []
        frames = spread(self._frame_s)
        if frames is None:
            out.append("frame  measuring ...")
        else:
            fps = 1 / frames.mean if frames.mean > 0 else 0
            out.append(
                f"frame  {frames.mean * 1000:5.1f} ms avg  {frames.worst * 1000:5.1f} worst  "
                f"({fps:.0f} fps)"
            )
        out.extend(self._audio_lines(engine))
        err = spread(abs(e) for e in self._clock_error_s)
        if engine is not None and err is not None:
            now = self._clock_error_s[-1]
            out.append(
                f"clock  {now * 1000:+6.1f} ms from sound card  {err.worst * 1000:5.1f} worst"
            )
        inputs = spread(self._input_s)
        if inputs is None:
            out.append("input  no hits yet")
        else:
            out.append(
                f"input  {inputs.mean * 1000:5.1f} ms avg  {inputs.worst * 1000:5.1f} worst  "
                f"({inputs.count} hits)"
            )
        return out

    def _audio_lines(self, engine: _Engine | None) -> list[str]:
        if engine is None:
            return ["audio  off (no sound device)"]
        buffer_ms = engine.buffer_frames / engine.sample_rate * 1000
        log = engine.callback_log()
        head = f"audio  buffer {engine.buffer_frames} = {buffer_ms:.1f} ms"
        if len(log) < 2:
            return [head]
        gaps = [(b[0] - a[0], a[2] / engine.sample_rate) for a, b in pairwise(log)]
        jitter = spread(abs(gap - expected) for gap, expected in gaps)
        busy = spread(took / (frames / engine.sample_rate) for _, took, frames in log)
        assert jitter is not None and busy is not None
        return [
            head,
            f"       jitter {jitter.mean * 1000:4.1f} ms avg  {jitter.worst * 1000:5.1f} worst  "
            f"late {engine.late_callbacks}",
            f"       render uses {busy.mean * 100:3.0f}% of the buffer  "
            f"{busy.worst * 100:3.0f}% worst",
        ]
