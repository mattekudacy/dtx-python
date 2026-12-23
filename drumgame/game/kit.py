"""The drum sounds that come with a chart, and which one a hit should make."""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Iterable
from pathlib import Path

import numpy as np

from drumgame.chart.model import Chart, TimedNote
from drumgame.game.audio import load_music

MAX_SECONDS = 12.0  # a longer "drum sound" is a song or a loop, not a hit


def load_kit(chart: Chart, folder: Path, rate: int) -> dict[str, np.ndarray]:
    """The chart's samples, decoded, at their own volume and pan. One that cannot
    be decoded (the old .xa files cannot) is left out."""
    decoded: dict[str, np.ndarray | None] = {}
    kit: dict[str, np.ndarray] = {}
    for key, ref in chart.samples.items():
        if ref.file not in decoded:
            try:
                decoded[ref.file] = load_music(folder / ref.file, rate)
            except Exception:  # miniaudio raises its own error types
                decoded[ref.file] = None
        pcm = decoded[ref.file]
        if pcm is None or len(pcm) > MAX_SECONDS * rate:
            continue
        level = ref.volume / 100
        sides = (level * min(1.0, 1 - ref.pan / 100), level * min(1.0, 1 + ref.pan / 100))
        kit[key] = (
            pcm if sides == (1.0, 1.0) else (pcm * np.array(sides, np.float32)).astype(np.int16)
        )
    return kit


class Kit:
    """Picks a sample for a hit: the one the nearest note in that lane names, so
    an open hi-hat or a second snare sounds where the chart wants it."""

    def __init__(self, samples: dict[str, np.ndarray], notes: Iterable[TimedNote]) -> None:
        self._lanes: dict[str, tuple[list[float], list[np.ndarray]]] = {}
        for note in notes:  # in time order
            pcm = samples.get(note.sample)
            if pcm is not None:
                times, sounds = self._lanes.setdefault(note.lane, ([], []))
                times.append(note.time)
                sounds.append(pcm)

    def sound(self, lane: str, at: float) -> np.ndarray | None:
        """For a hit on `lane` at song time `at`; None if the chart has no sound
        for that lane."""
        if lane not in self._lanes:
            return None
        times, sounds = self._lanes[lane]
        i = bisect_left(times, at)
        if i and (i == len(times) or at - times[i - 1] <= times[i] - at):
            i -= 1
        return sounds[i]
