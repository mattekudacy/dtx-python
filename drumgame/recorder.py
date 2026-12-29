"""Turning a performance into a chart: hits in song time, snapped to a grid.
No pygame in here."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from drumgame.chart.model import AudioRef, Chart, Note, TempoEvent, TimeSigEvent

RESOLUTION = 480
BEATS_PER_BAR = 4
MIN_BPM, MAX_BPM = 40, 260
GHOST_VELOCITY = 35  # a hit this soft is written as a ghost note
# (what it is called, grid steps per beat); 0 keeps every hit where it was played.
SNAPS = (
    ("1/8", 2),
    ("1/8 triplets", 3),
    ("1/16", 4),
    ("1/16 triplets", 6),
    ("1/32", 8),
    ("Off", 0),
)
DEFAULT_SNAP = 2
FOLDER = "Recordings"


def tick_of(t: float, bpm: float, steps_per_beat: int) -> int | None:
    """Where on the grid a hit at song time `t` belongs, or None for one before
    the first beat (a tap during the count-in). A hit just ahead of the first
    beat snaps onto it."""
    beats = t * bpm / 60.0
    if steps_per_beat:
        step = RESOLUTION // steps_per_beat
        tick = round(beats * steps_per_beat) * step
    else:
        tick = round(beats * RESOLUTION)
    return tick if tick >= 0 else None


@dataclass(frozen=True, slots=True)
class Take:
    time: float  # song seconds
    lane: str
    velocity: int


def audio_start(first_beat_s: float, bpm: float) -> float:
    """When to start the backing track so that its bar beginning `first_beat_s`
    into the file falls on a bar of the chart. Under one bar, never negative."""
    return -first_beat_s % (BEATS_PER_BAR * 60.0 / bpm)


def to_chart(
    takes: list[Take],
    title: str,
    bpm: float,
    steps_per_beat: int,
    audio: str | None = None,
    audio_start_s: float = 0.0,
) -> Chart:
    """The chart of what was played. Two hits of a lane on one grid step are one
    note, a full one if either was."""
    found: dict[tuple[int, str], bool] = {}  # (tick, lane) -> ghost
    for take in takes:
        tick = tick_of(take.time, bpm, steps_per_beat)
        if tick is None:
            continue
        ghost = take.velocity <= GHOST_VELOCITY
        found[tick, take.lane] = found.get((tick, take.lane), True) and ghost
    return Chart(
        title=title,
        resolution=RESOLUTION,
        tempos=[TempoEvent(0, float(bpm))],
        time_signatures=[TimeSigEvent(0, BEATS_PER_BAR, 4)],
        notes=[Note(tick, lane, ghost) for (tick, lane), ghost in sorted(found.items())],
        audio=AudioRef(audio, round(audio_start_s * 1000, 3)) if audio else None,
    )


def save(
    takes: list[Take],
    songs_dir: Path,
    bpm: float,
    steps_per_beat: int,
    backing: Path | None = None,
    when: datetime | None = None,
    audio_start_s: float = 0.0,
) -> Path:
    """Write the chart (and a copy of the backing track) under the songs folder,
    never over an earlier recording. Returns the chart's path."""
    folder = songs_dir / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"Recording {(when or datetime.now()):%Y-%m-%d %H%M}"
    name, n = stem, 1
    while (folder / f"{name}.json").exists():
        n += 1
        name = f"{stem} ({n})"
    audio = None
    if backing is not None:
        audio = f"{name}{backing.suffix.lower()}"
        (folder / audio).write_bytes(backing.read_bytes())
    path = folder / f"{name}.json"
    to_chart(takes, name, bpm, steps_per_beat, audio, audio_start_s).save(path)
    return path
