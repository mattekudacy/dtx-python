"""Warm-ups and drills built as charts, so they play on the ordinary play screen
with its count-in, click, judging and timing meter. No chart file is needed.

A drill is written as bars: a string per drum, a letter per step of the bar (so
16 letters are sixteenths and 12 are eighth-note triplets), "x" a hit, "o" a
ghost note and "." a rest.

`build` makes one exercise; `build_set` joins several, at one tempo, with a rest
before each in which the play screen says what is next (see `Cue`).

Notes for the hands say which to use. A drill on the snare gives its sticking as
a cycle of R and L; the others get the usual right hand on the hi-hat or ride
with the left on the drums, and alternate where no hand is keeping time.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace

from drumgame.chart.model import Chart, Cue, Note, Section, TempoEvent, TimeSigEvent
from drumgame.lanes import LANES

RES = 480
BAR = RES * 4
MIN_BPM, MAX_BPM = 40, 220
REST_S = 3.5  # the rest before an exercise is as many whole bars as it takes to reach this
GROUPS = ("Basics", "Rudiments", "Grooves", "Fills", "Kick")

Bar = dict[str, str]  # lane -> its steps


@dataclass(frozen=True)
class Exercise:
    name: str
    blurb: str
    bpm: int  # a comfortable tempo to begin with
    bars: int
    group: str = "Basics"
    pattern: tuple[Bar, ...] = ()  # the bars that repeat; empty for the ones built by hand
    sticking: str = ""  # the hands of a snare drill, note by note, round and round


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
        sticking="RL",
    ),
    Exercise(
        "Single strokes (16ths)",
        "Even sixteenths on the snare. Keep the hands level.",
        70,
        8,
        sticking="RL",
    ),
    Exercise(
        "Double strokes",
        "RRLL sixteenths: two from each hand, accent on the first of each pair.",
        60,
        8,
        sticking="RRLL",
    ),
    Exercise(
        "Paradiddles",
        "RLRR LRLL sixteenths. The accented stroke starts each group of four.",
        70,
        8,
        sticking="RLRRLRLL",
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


def _snare(steps: str) -> tuple[Bar, ...]:
    return ({"snare": steps},)


# one bar of plain rock: what the fills come out of
_ROCK: Bar = {"hihat": "x.x.x.x.", "snare": "..x...x.", "kick": "x...x..."}
_QUARTER_HATS = "x...x...x...x..."
_BACKBEAT = "....x.......x..."


def _fill(fill: Bar) -> tuple[Bar, ...]:
    """Three bars of groove, then the fill."""
    return (_ROCK, _ROCK, _ROCK, fill)


def _drill(
    group: str, name: str, blurb: str, bpm: int, pattern: tuple[Bar, ...], sticking: str = ""
) -> Exercise:
    return Exercise(name, blurb, bpm, 8, group, pattern, sticking)


DRILLS: tuple[Exercise, ...] = (
    _drill("Rudiments", "Single stroke four",
           "Four alternating strokes as a triplet and a landing: RLR L, LRL R.", 70,
           _snare("ooox..ooox.."), "RLRLLRLR"),
    _drill("Rudiments", "Five stroke roll", "RRLL R, LLRR L: two doubles and an accent.", 60,
           _snare("oooox...oooox..."), "RRLLRLLRRL"),
    _drill("Rudiments", "Six stroke roll", "R LL RR L: accents on the first and last.", 60,
           _snare("xooooxxoooox"), "RLLRRL"),
    _drill("Rudiments", "Seven stroke roll", "RRLLRR L: three doubles and an accent.", 55,
           _snare("oooooox.oooooox."), "RRLLRRLLLRRLLR"),
    _drill("Rudiments", "Double paradiddle", "RLRLRR LRLRLL in sixes, accent on the first.", 70,
           _snare("xoooooxooooo"), "RLRLRRLRLRLL"),
    _drill("Rudiments", "Paradiddle-diddle", "RLRRLL twice a bar, accent on the first.", 70,
           _snare("xooooo" * 2), "RLRRLL"),
    _drill("Grooves", "Basic rock", "Eighth-note hi-hat, snare on 2 and 4, kick on 1 and 3.", 90,
           (_ROCK,)),
    _drill("Grooves", "Sixteenth hi-hat", "The same backbeat under sixteenths on the hi-hat.", 75,
           ({"hihat": "x" * 16, "snare": _BACKBEAT, "kick": "x.......x.x....."},)),
    _drill("Grooves", "Four on the floor", "Kick on every beat, hi-hat on the off-beats.", 110,
           ({"hihat": "..x...x...x...x.", "snare": _BACKBEAT, "kick": _QUARTER_HATS},)),
    _drill("Grooves", "Half time", "The backbeat only on 3, so it feels half as fast.", 90,
           ({"hihat": "x.x.x.x.", "snare": "....x...", "kick": "x......x"},)),
    _drill("Grooves", "Shuffle", "Triplets with the middle one left out.", 80,
           ({"hihat": "x.xx.xx.xx.x", "snare": "...x.....x..", "kick": "x.....x....."},)),
    _drill("Grooves", "Ghost note funk", "Keep the ghost notes much quieter than the backbeat.",
           75, ({"hihat": "x.x.x.x.x.x.x.x.", "snare": "....x..o.o..x..o",
                 "kick": "x.x.......x....."},)),
    _drill("Grooves", "Ride groove", "The rock beat on the ride, hi-hat pedal on 2 and 4.", 90,
           ({"ride": "x.x.x.x.", "snare": "..x...x.", "kick": "x...x...",
             "hh_pedal": "..x...x."},)),
    _drill("Fills", "Last beat fill", "Three bars of rock, then sixteenths on beat 4.", 85,
           _fill({"hihat": "x.x.x.x.x.x.....", "snare": _BACKBEAT[:12] + "xxxx",
                  "kick": "x.......x......."})),
    _drill("Fills", "Eighth-note fill", "A bar of eighths down the kit.", 90,
           _fill({"snare": "xx......", "tom_hi": "..xx....", "tom_mid": "....xx..",
                  "tom_floor": "......xx", "kick": "x.x.x.x."})),
    _drill("Fills", "Around the toms", "Sixteenths: four on each drum, snare to floor.", 70,
           _fill({"snare": "xxxx............", "tom_hi": "....xxxx........",
                  "tom_mid": "........xxxx....", "tom_floor": "............xxxx"})),
    _drill("Fills", "Triplet fill", "Triplets, a beat on each drum.", 75,
           _fill({"snare": "xxx.........", "tom_hi": "...xxx......",
                  "tom_mid": "......xxx...", "tom_floor": ".........xxx"})),
    _drill("Fills", "Crash ending", "Two beats of groove, a fill, and both feet with the crash.",
           80, _fill({"hihat": "x.x.x.x.........", "snare": "....x...xxxx....",
                      "tom_floor": "............xx..", "crash_l": "..............x.",
                      "kick": "x.............x."})),
    _drill("Kick", "Quarters and eighths", "A bar of each, with the hi-hat keeping eighths.", 90,
           ({"hihat": "x.x.x.x.", "kick": "x.x.x.x."}, {"hihat": "x.x.x.x.", "kick": "x" * 8})),
    _drill("Kick", "Off-beat kicks", "The kick between the hi-hat strokes.", 70,
           ({"hihat": _QUARTER_HATS, "snare": _BACKBEAT, "kick": "x.....x...x...x."},)),
    _drill("Kick", "Kick doubles", "Two sixteenths from one foot, on beats 1 and 3.", 70,
           ({"hihat": "x.x.x.x.x.x.x.x.", "snare": _BACKBEAT, "kick": "xx......xx......"},)),
    _drill("Kick", "Syncopated kick", "A new kick placement in each bar.", 75,
           ({"hihat": "x.x.x.x.x.x.x.x.", "snare": _BACKBEAT, "kick": "x..x..x........."},
            {"hihat": "x.x.x.x.x.x.x.x.", "snare": _BACKBEAT, "kick": "x......x.xx....."},
            {"hihat": "x.x.x.x.x.x.x.x.", "snare": _BACKBEAT, "kick": ".x.x....x..x...."},
            {"hihat": "x.x.x.x.x.x.x.x.", "snare": _BACKBEAT, "kick": "x..x....x.x....."})),
    _drill("Kick", "Triplet feet", "Kick and snare share the triplets: foot, foot, hand.", 70,
           ({"kick": "xx.xx.xx.xx.", "snare": "..x..x..x..x"},)),
)  # fmt: skip
EXERCISES += DRILLS


def exercise(name: str) -> Exercise:
    for e in EXERCISES:
        if e.name == name:
            return e
    raise KeyError(name)


def _notes(pattern: tuple[Bar, ...], bars: int) -> list[Note]:
    notes = []
    for bar in range(bars):
        for lane, steps in pattern[bar % len(pattern)].items():
            step = BAR // len(steps)
            notes += [
                Note(bar * BAR + i * step, lane, ghost=c == "o")
                for i, c in enumerate(steps)
                if c != "."
            ]
    return sorted(notes, key=lambda n: n.tick)


# the hands of the basic exercises that have one right answer
BASIC_STICKING = {
    "Single strokes (8ths)": "RL",
    "Single strokes (16ths)": "RL",
    "Double strokes": "RRLL",
    "Paradiddles": "RLRRLRLL",
    "Triplets": "RL",
}
FEET = ("kick", "hh_pedal")
TIMEKEEPERS = ("hihat", "ride")


def _with_hands(notes: list[Note], sticking: str) -> list[Note]:
    """`notes` (in time order) with R or L on everything a hand plays."""
    if sticking:
        return [replace(n, hand=sticking[i % len(sticking)]) for i, n in enumerate(notes)]
    ticks = {n.tick for n in notes if n.lane in TIMEKEEPERS}
    beats = {t // RES for t in ticks}
    out, turn = [], 0
    for n in notes:
        hand = ""
        if n.lane in TIMEKEEPERS or n.lane == "crash_r":
            hand = "R"
        elif n.lane not in FEET:
            if n.tick in ticks or n.tick // RES in beats:
                hand = "L"  # the other hand is keeping time
            else:
                hand, turn = "RL"[turn % 2], turn + 1
        if n.tick // RES in beats:
            turn = 0  # the next run of single hits starts on the right again
        out.append(replace(n, hand=hand))
    return out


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
    if ex.pattern:
        notes = _notes(ex.pattern, n)
    elif name == "Pad check":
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
    sticking = ex.sticking or BASIC_STICKING.get(name, "")
    if ex.pattern or sticking:
        notes = _with_hands(notes, sticking)
    return Chart(
        title=f"{name} at {tempo} BPM",
        artist="Warm-up",
        resolution=RES,
        tempos=[TempoEvent(0, float(tempo))],
        time_signatures=[TimeSigEvent(0, 4, 4)],
        notes=notes,
        sections=sections,
    )


# -- what an exercise asks for ---------------------------------------------------


def strokes(ex: Exercise) -> str:
    """One round of a snare exercise's sticking, a capital for each accent and a
    small letter for the rest: "RlrrLrll". Empty if no one sticking runs through it."""
    sticking = ex.sticking or BASIC_STICKING.get(ex.name, "")
    if not sticking:
        return ""
    bar = [n.hand.lower() if n.ghost else n.hand for n in build(ex.name, bars=1).notes]
    size = len(sticking)
    while size < 4 or any(a != b for a, b in zip(bar, bar[size:], strict=False)):
        size += len(sticking)
    return "".join(bar[:size])


def hands_hint(ex: Exercise) -> str:
    """Which hand goes where, in words, for an exercise without a sticking of its own."""
    if strokes(ex):
        return ""
    lanes = {lane for bar in ex.pattern for lane in bar}
    keeper = "ride" if "ride" in lanes else "hi-hat" if "hihat" in lanes else ""
    if not keeper:
        return "Alternate your hands" if ex.pattern else "Either hand"
    if ex.group == "Fills":
        return f"Right hand on the {keeper}, then alternate in the fill"
    return f"Right hand on the {keeper}" + (", left on the snare" if "snare" in lanes else "")


def excerpt(ex: Exercise) -> tuple[list[Note], int]:
    """A bar or two that shows how `ex` goes, to be repeated, and its length in
    ticks. A pattern longer than two bars gives its last two, where the fills are;
    the pad check gives one hit on each pad."""
    if ex.name == "Pad check":
        return [Note(i * RES, lane) for i, lane in enumerate(LANES)], len(LANES) * RES
    bars = max(1, len(ex.pattern))
    skip = max(0, bars - 2)
    notes = [
        replace(n, tick=n.tick - skip * BAR)
        for n in build(ex.name, bars=bars).notes
        if n.tick >= skip * BAR
    ]
    return notes, (bars - skip) * BAR


# -- several exercises in one chart ----------------------------------------------


def rest_bars(bpm: float) -> int:
    """Bars of rest before each exercise: at least one, and long enough to read
    what is next at a fast tempo."""
    return max(1, math.ceil(REST_S * clamp_bpm(bpm) / 240))


def set_seconds(names: Sequence[str], bpm: float) -> float:
    """How long a set lasts, with the rests before each of its exercises."""
    bars = sum(exercise(name).bars + rest_bars(bpm) for name in names)
    return bars * 240 / clamp_bpm(bpm)


def build_set(names: Sequence[str], bpm: float) -> Chart:
    """The exercises `names`, one after another, as one chart at `bpm`. The first
    starts at tick 0, so the rest before it is the count-in."""
    tempo = clamp_bpm(bpm)
    rest = rest_bars(tempo) * BAR
    notes: list[Note] = []
    sections: list[Section] = []
    cues: list[Cue] = []
    at = 0
    for i, name in enumerate(names):
        ex, part = exercise(name), build(name, tempo)
        cues.append(Cue(at - rest, at, name, strokes(ex), hands_hint(ex), i + 1, len(names)))
        sections.append(Section(max(0, at - rest), name))
        sections += [Section(at + s.tick, f"{name}: {s.name}") for s in part.sections]
        notes += [replace(n, tick=at + n.tick) for n in part.notes]
        at += ex.bars * BAR + rest
    what = names[0] if len(names) == 1 else f"{len(names)} drills"
    return Chart(
        title=f"{what} at {tempo} BPM",
        artist="Warm-up",
        resolution=RES,
        tempos=[TempoEvent(0, float(tempo))],
        time_signatures=[TimeSigEvent(0, 4, 4)],
        notes=notes,
        sections=sections,
        cues=cues,
    )
