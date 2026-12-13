"""Warm-up exercises built as charts, so they play on the ordinary play screen
with its count-in, click, judging and timing meter. No chart file is needed."""

from __future__ import annotations

from dataclasses import dataclass

from drumgame.chart.model import Chart, Note, Section, TempoEvent, TimeSigEvent
from drumgame.lanes import LANES

RES = 480
BAR = RES * 4
MIN_BPM, MAX_BPM = 40, 220


@dataclass(frozen=True)
class Exercise:
    name: str
    blurb: str
    bpm: int  # where it starts the first time
    bars: int


EXERCISES: tuple[Exercise, ...] = (
    Exercise(
        "Pad check",
        "Quarter notes on each pad in turn, one bar per pad, to check every pad answers.",
        80,
        len(LANES),
    ),
    Exercise(
        "Single strokes (8ths)",
        "Even eighth notes on the snare, right-left-right-left. The accent is the beat.",
        80,
        8,
    ),
    Exercise(
        "Single strokes (16ths)", "Even sixteenths on the snare. Keep the hands level.", 70, 8
    ),
    Exercise(
        "Double strokes",
        "RRLL sixteenths: two from each hand, accent on the first of each pair.",
        60,
        8,
    ),
    Exercise(
        "Paradiddles",
        "RLRR LRLL sixteenths. The accented stroke starts each group of four.",
        70,
        8,
    ),
    Exercise("Triplets", "Eighth-note triplets on the snare, accent on the beat.", 70, 8),
    Exercise(
        "Timing test",
        "Steady quarter notes on the snare. The results show how early or late you land on "
        "average, and how even you are.",
        90,
        16,
    ),
)


def exercise(name: str) -> Exercise:
    for e in EXERCISES:
        if e.name == name:
            return e
    raise KeyError(name)


def clamp_bpm(bpm: float) -> int:
    return int(min(MAX_BPM, max(MIN_BPM, round(bpm))))


def _pattern(step: int, accents: tuple[bool, ...], bars: int) -> list[Note]:
    """Snare notes every `step` ticks; `accents` repeats over the notes, and a note
    not in it is drawn as a ghost."""
    per_bar = BAR // step
    notes = []
    for i in range(per_bar * bars):
        notes.append(Note(i * step, "snare", ghost=not accents[i % len(accents)]))
    return notes


def build(name: str, bpm: float | None = None, bars: int | None = None) -> Chart:
    """The chart for exercise `name` at `bpm` (its starting tempo if None)."""
    ex = exercise(name)
    tempo = clamp_bpm(ex.bpm if bpm is None else bpm)
    n = ex.bars if bars is None else max(1, bars)
    sections: list[Section] = []
    if name == "Pad check":
        notes = []
        for bar in range(min(n, len(LANES))):
            sections.append(Section(bar * BAR, LANES[bar].replace("_", " ")))
            notes += [Note(bar * BAR + beat * RES, LANES[bar]) for beat in range(4)]
    elif name == "Single strokes (8ths)":
        notes = _pattern(RES // 2, (True, False), n)
    elif name == "Single strokes (16ths)":
        notes = _pattern(RES // 4, (True, False, False, False), n)
    elif name == "Double strokes":
        notes = _pattern(RES // 4, (True, False), n)
    elif name == "Paradiddles":
        notes = _pattern(RES // 4, (True, False, False, False), n)
    elif name == "Triplets":
        notes = _pattern(RES // 3, (True, False, False), n)
    elif name == "Timing test":
        notes = _pattern(RES, (True,), n)
    else:  # pragma: no cover - exercise() already refused it
        raise KeyError(name)
    return Chart(
        title=f"{name} at {tempo} BPM",
        artist="Warm-up",
        resolution=RES,
        tempos=[TempoEvent(0, float(tempo))],
        time_signatures=[TimeSigEvent(0, 4, 4)],
        notes=notes,
        sections=sections,
    )
