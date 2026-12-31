"""Drills built as charts, so they play on the ordinary play screen with its
count-in, click, judging and timing meter. No chart file is needed.

A drill is written as rows, one per pad, the way a drummer writes a grid. A row
divides its bars evenly by however many characters it has, so sixteen make
sixteenths and twelve make triplets; spaces are only there to read it by:

    R L   a full stroke with that hand
    r l   a soft one (drawn as a ghost note)
    x     a full stroke with a foot, or with whichever hand you like
    .     nothing

The hands are for a kit set up right-handed: the right plays the hi-hat or ride,
the left the snare. Rudiments that need grace notes (flams, drags, ruffs) are left
out: the two strokes come closer together than a pad's debounce and the hit
windows can tell apart, so they could not be judged fairly.

`build` makes one exercise; `build_set` joins several, at one tempo, with a rest
before each in which the play screen says what is next (see `Cue`).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from itertools import pairwise

from drumgame.chart.model import Chart, Cue, Note, Section, TempoEvent, TimeSigEvent
from drumgame.lanes import LANES

RES = 480
BAR = RES * 4
MIN_BPM, MAX_BPM = 40, 220
REST_BARS = 1  # the click carries on for this long before each exercise of a set
PHRASE = 4  # bars in a fill drill's round: three of the groove, then the fill

Rows = tuple[tuple[str, str], ...]  # (lane, its strokes)


@dataclass(frozen=True)
class Exercise:
    name: str
    blurb: str
    bpm: int  # a comfortable tempo to begin with
    bars: int
    group: str
    rows: Rows
    span: int = 1  # how many bars `rows` lasts before it repeats
    fill: Rows = ()  # played instead of `rows` in the last bar of every phrase


def _snare(strokes: str) -> Rows:
    return (("snare", strokes),)


HATS = ("hihat", "R.R. R.R. R.R. R.R.")
BACKBEAT = ("snare", ".... L... .... L...")
ROCK: Rows = (HATS, BACKBEAT, ("kick", "x... .... x... ...."))


def _basics() -> tuple[Exercise, ...]:
    def drill(name: str, blurb: str, bpm: int, bars: int, rows: Rows, span: int = 1) -> Exercise:
        return Exercise(name, blurb, bpm, bars, "Basics", rows, span)

    around = tuple(
        (lane, "....  " * i + "xxxx  " + "....  " * (len(LANES) - 1 - i))
        for i, lane in enumerate(LANES)
    )
    return (
        drill(
            "Pad check",
            "Quarter notes on each pad in turn, one bar per pad, to check every pad answers.",
            80,
            len(LANES),
            around,
            len(LANES),
        ),
        drill(
            "Single strokes (8ths)",
            "Even eighth notes on the snare, right-left-right-left. The accent is the beat.",
            80,
            8,
            _snare("Rl Rl Rl Rl"),
        ),
        drill(
            "Single strokes (16ths)",
            "Even sixteenths on the snare. Keep the hands level.",
            70,
            8,
            _snare("Rlrl Rlrl Rlrl Rlrl"),
        ),
        drill(
            "Triplets",
            "RLR LRL: eighth-note triplets on the snare. The accent is the beat, so it "
            "changes hands every time.",
            70,
            8,
            _snare("Rlr Lrl Rlr Lrl"),
        ),
        drill(
            "Timing test",
            "Steady quarter notes on the snare, with either hand. The results show how early "
            "or late you land on average, and how even you are.",
            90,
            16,
            _snare("xxxx"),
        ),
    )


def _rudiments() -> tuple[Exercise, ...]:
    def drill(name: str, blurb: str, bpm: int, strokes: str, span: int = 1) -> Exercise:
        return Exercise(name, blurb, bpm, 8, "Rudiments", _snare(strokes), span)

    return (
        drill(
            "Single stroke four",
            "RLRL: a triplet and the beat after it. Every group starts with the right hand "
            "and lands on the left.",
            80,
            "rlr L.. rlr L..",
        ),
        drill(
            "Single stroke seven",
            "RLRLRL R: two triplets and the beat after them. The next bar starts with the left.",
            80,
            "rlr lrl R.. ...  lrl rlr L.. ...",
            2,
        ),
        drill(
            "Double strokes",
            "RRLL sixteenths: two from each hand, accent on the first of each pair.",
            60,
            "RrLl RrLl RrLl RrLl",
        ),
        drill(
            "Triple strokes",
            "RRRLLL triplets: three from each hand. Make the third as strong as the first.",
            70,
            "Rrr Lll Rrr Lll",
        ),
        drill(
            "Five stroke roll",
            "RRLL R, then LLRR L: two doubles and an accent on the beat. It changes hands "
            "every time.",
            70,
            "rrll R... llrr L...",
        ),
        drill(
            "Six stroke roll",
            "R LLRR L: an accent, two doubles, an accent, as triplets with no gap.",
            70,
            "Rll rrL Rll rrL",
        ),
        drill(
            "Seven stroke roll",
            "RRLLRR L: three doubles and an accent, as triplets. The next bar starts with "
            "the left: LLRRLL R.",
            70,
            "rrl lrr L.. ...  llr rll R.. ...",
            2,
        ),
        drill(
            "Nine stroke roll",
            "RRLLRRLL R: four doubles and an accent on the third beat. The next bar starts "
            "with the left.",
            70,
            "rrll rrll R... ....  llrr llrr L... ....",
            2,
        ),
        drill(
            "Paradiddles",
            "RLRR LRLL sixteenths. The accented stroke starts each group of four.",
            70,
            "Rlrr Lrll Rlrr Lrll",
        ),
        drill(
            "Double paradiddles",
            "RLRLRR LRLRLL as triplets. The accent starts each group of six.",
            80,
            "Rlr lrr Lrl rll",
        ),
        drill(
            "Triple paradiddles",
            "RLRLRLRR LRLRLRLL sixteenths. The accent starts each group of eight.",
            70,
            "Rlrl rlrr Lrlr lrll",
        ),
        drill(
            "Paradiddle-diddles",
            "RLRRLL as triplets. It never changes hands, so the right always leads.",
            80,
            "Rlr rll Rlr rll",
        ),
    )


def _grooves() -> tuple[Exercise, ...]:
    def drill(name: str, blurb: str, bpm: int, *rows: tuple[str, str], span: int = 1) -> Exercise:
        return Exercise(name, blurb, bpm, 8, "Grooves", rows, span)

    return (
        drill(
            "Quarter-note rock",
            "The simplest beat: the hi-hat on every beat, kick on 1 and 3, snare on 2 and 4.",
            80,
            ("hihat", "RRRR"),
            ("snare", ".L.L"),
            ("kick", "x.x."),
        ),
        drill(
            "Eighth-note rock",
            "The same kick and snare under eighth notes on the hi-hat. Land both limbs together.",
            80,
            *ROCK,
        ),
        drill(
            "Ride groove",
            "The rock beat with the right hand on the ride and the hi-hat pedal closing on 2 "
            "and 4.",
            90,
            ("ride", "RRRRRRRR"),
            ("snare", ".L.L"),
            ("kick", "x.x."),
            ("hh_pedal", ".x.x"),
        ),
        drill(
            "Four on the floor",
            "The kick on every beat, snare on 2 and 4, eighth notes on the hi-hat.",
            110,
            HATS,
            BACKBEAT,
            ("kick", "xxxx"),
        ),
        drill(
            "Off-beat hi-hat",
            "The kick on every beat and the hi-hat only between them, snare on 2 and 4.",
            110,
            ("hihat", "..R. ..R. ..R. ..R."),
            BACKBEAT,
            ("kick", "xxxx"),
        ),
        drill(
            "Sixteenth hi-hats",
            "Both hands share sixteenths on the hi-hat, RLRL. The right hand leaves it to play "
            "the snare on 2 and 4.",
            80,
            ("hihat", "RLRL .LRL RLRL .LRL"),
            ("snare", ".... R... .... R..."),
            ("kick", "x... .... x.x. ...."),
        ),
        drill(
            "Half-time",
            "The snare moves to beat 3, so the beat feels half as fast over the same hi-hat.",
            120,
            HATS,
            ("snare", ".... .... L... ...."),
            ("kick", "x... ..x. .... ...."),
        ),
        drill(
            "Ghost notes",
            "Full strokes on 2 and 4, with very soft left-hand strokes between them. Keep the "
            "soft ones low.",
            75,
            HATS,
            ("snare", ".... L..l .l.. L..l"),
            ("kick", "x.x. .... ..x. ...."),
        ),
        drill(
            "Paradiddle groove",
            "RLRR LRLL split over two pads: the right hand on the hi-hat, the left on the snare.",
            70,
            ("hihat", "R.rr .r.. R.rr .r.."),
            ("snare", ".l.. L.ll .l.. L.ll"),
            ("kick", "x... .... x... ...."),
        ),
        drill(
            "Shuffle",
            "The first and last note of every triplet on the hi-hat, snare on 2 and 4.",
            90,
            ("hihat", "R.R R.R R.R R.R"),
            ("snare", ".L.L"),
            ("kick", "x.x."),
        ),
        drill(
            "Half-time shuffle",
            "A shuffle with the snare on 3 and a soft left-hand stroke in the middle of every "
            "triplet.",
            80,
            ("hihat", "R.R R.R R.R R.R"),
            ("snare", ".l. .l. Ll. .l."),
            ("kick", "x.. ... ... ..x"),
        ),
        drill(
            "Slow blues",
            "All three notes of every triplet on the hi-hat, snare on 2 and 4. Leave room "
            "between them.",
            60,
            ("hihat", "RRR RRR RRR RRR"),
            ("snare", ".L.L"),
            ("kick", "x.. ... x.x ..."),
        ),
        drill(
            "Jazz ride",
            "The swing pattern on the ride, with the hi-hat pedal closing on 2 and 4.",
            110,
            ("ride", "R.. R.R R.. R.R"),
            ("hh_pedal", ".x.x"),
        ),
        drill(
            "Bossa nova",
            "The left hand plays the two-bar bossa clave on the snare (a cross-stick on a real "
            "kit) over steady feet: kick on 1, 2-and, 3, 4-and, hi-hat pedal on 2 and 4.",
            110,
            ("ride", "RRRRRRRR RRRRRRRR"),
            ("snare", "L..L..L. ..L..L.."),
            ("kick", "x..xx..x x..xx..x"),
            ("hh_pedal", ".x.x .x.x"),
            span=2,
        ),
    )


def _fills() -> tuple[Exercise, ...]:
    def drill(name: str, blurb: str, bpm: int, *fill: tuple[str, str]) -> Exercise:
        return Exercise(name, blurb, bpm, 16, "Fills", ROCK, 1, fill)

    return (
        drill(
            "Two-beat snare fill",
            "Three bars of rock, then sixteenths on the snare for the last two beats of the "
            "fourth. Land on the crash.",
            80,
            ("hihat", "R.R. R.R. .... ...."),
            ("snare", ".... L... RLRL RLRL"),
            ("kick", "x... .... .... ...."),
        ),
        drill(
            "Eighths down the kit",
            "Three bars of rock, then two eighth notes on each drum: snare, high tom, mid tom, "
            "floor tom.",
            80,
            ("snare", "RL .. .. .."),
            ("tom_hi", ".. RL .. .."),
            ("tom_mid", ".. .. RL .."),
            ("tom_floor", ".. .. .. RL"),
        ),
        drill(
            "Sixteenths down the kit",
            "Three bars of rock, then four sixteenths on each drum. The right hand arrives on "
            "every new drum first.",
            75,
            ("snare", "RLRL .... .... ...."),
            ("tom_hi", ".... RLRL .... ...."),
            ("tom_mid", ".... .... RLRL ...."),
            ("tom_floor", ".... .... .... RLRL"),
        ),
        drill(
            "Triplets down the kit",
            "Three bars of rock, then one triplet on each drum. The hand that arrives on the "
            "drum changes: right, left, right, left.",
            80,
            ("snare", "RLR ... ... ..."),
            ("tom_hi", "... LRL ... ..."),
            ("tom_mid", "... ... RLR ..."),
            ("tom_floor", "... ... ... LRL"),
        ),
        drill(
            "Paradiddle fill",
            "RLRR LRLL with the accents moved to the toms: the right hand's on the floor tom, "
            "the left's on the high tom.",
            70,
            ("snare", ".lrr .rll .lrr .rll"),
            ("tom_hi", ".... L... .... L..."),
            ("tom_floor", "R... .... R... ...."),
        ),
        drill(
            "Six stroke roll fill",
            "R LLRR L in triplets: the accents on the floor tom and the high tom, the doubles "
            "on the snare.",
            75,
            ("snare", ".ll rr. .ll rr."),
            ("tom_hi", "... ..L ... ..L"),
            ("tom_floor", "R.. ... R.. ..."),
        ),
        drill(
            "Right, left, kick",
            "Triplets shared by the hands and the foot: right, left, kick. The hands move down "
            "the kit a drum at a time.",
            75,
            ("snare", "RL. ... ... ..."),
            ("tom_hi", "... RL. ... ..."),
            ("tom_mid", "... ... RL. ..."),
            ("tom_floor", "... ... ... RL."),
            ("kick", "..x ..x ..x ..x"),
        ),
        drill(
            "Crash ending",
            "Two beats of the groove, a fill from the snare to the floor tom, and the crash "
            "and kick together on 4-and.",
            80,
            ("hihat", "R.R. R.R. .... ...."),
            ("snare", ".... L... RLRL ...."),
            ("tom_floor", ".... .... .... RL.."),
            ("crash_r", ".... .... .... ..R."),
            ("kick", "x... .... .... ..x."),
        ),
    )


def _kicks() -> tuple[Exercise, ...]:
    def drill(name: str, blurb: str, bpm: int, *rows: tuple[str, str], span: int = 1) -> Exercise:
        return Exercise(name, blurb, bpm, 8, "Kick patterns", rows, span)

    def under_rock(name: str, blurb: str, bpm: int, kick: str) -> Exercise:
        return drill(name, blurb, bpm, HATS, BACKBEAT, ("kick", kick))

    return (
        under_rock(
            "Kick on 3-and",
            "Kick on 1, 3 and the eighth after 3. The hands do not change.",
            80,
            "x...xx..",
        ),
        under_rock(
            "Kick on 2-and",
            "Kick on 1, the eighth after 2, and 3: two in a row across the middle of the bar.",
            80,
            "x..xx...",
        ),
        under_rock(
            "Off-beat kick",
            "Kick on 1, 2-and, 3-and. Nothing on 3, so keep the hi-hat steady through it.",
            80,
            "x..x.x..",
        ),
        under_rock(
            "Kick eighths",
            "The kick on every eighth note under a rock beat. Stay even and relaxed.",
            70,
            "xxxxxxxx",
        ),
        drill(
            "Quarters and eighths",
            "A bar of quarter notes on the kick, then a bar of eighths, with the hi-hat keeping "
            "eighths.",
            90,
            ("hihat", "RRRRRRRR RRRRRRRR"),
            ("kick", "x.x.x.x. xxxxxxxx"),
            span=2,
        ),
        under_rock(
            "Sixteenth pickups",
            "A quick kick just before beats 3 and 1, between two hi-hat notes.",
            70,
            "x... ...x x... ...x",
        ),
        under_rock(
            "Kick doubles",
            "Two sixteenths in a row on the kick, after the kick on 1 and on 3.",
            65,
            "x.xx .... x.xx ....",
        ),
        drill(
            "Syncopated kick",
            "The kick moves to new places in each of four bars. The hands do not change.",
            75,
            ("hihat", HATS[1] * 4),
            ("snare", BACKBEAT[1] * 4),
            (
                "kick",
                "x..x ..x. .... ....  x... ...x .xx. ....  "
                ".x.x .... x..x ....  x..x .... x.x. ....",
            ),
            span=4,
        ),
        drill(
            "Shuffle kick",
            "A shuffle with the kick on the last note of the triplet before 3 and 1.",
            80,
            ("hihat", "R.R R.R R.R R.R"),
            ("snare", ".L.L"),
            ("kick", "x.. ..x x.. ..x"),
        ),
        drill(
            "Hands then feet",
            "Sixteenths, one limb at a time: right hand, left hand, kick, kick.",
            65,
            ("hihat", "R... R... R... R..."),
            ("snare", ".L.. .L.. .L.. .L.."),
            ("kick", "..xx ..xx ..xx ..xx"),
        ),
        drill(
            "Triplet feet",
            "Kick and snare share the triplets: foot, foot, hand. The hands take turns.",
            70,
            ("kick", "xx. xx. xx. xx."),
            ("snare", "..R ..L ..R ..L"),
        ),
        drill(
            "Samba feet",
            "Kick on the beat and the sixteenth before the next one, hi-hat pedal halfway "
            "between beats, eighths on the ride.",
            70,
            ("ride", "RRRRRRRR"),
            ("kick", "x..x x..x x..x x..x"),
            ("hh_pedal", "..x. ..x. ..x. ..x."),
        ),
    )


EXERCISES: tuple[Exercise, ...] = (*_basics(), *_rudiments(), *_grooves(), *_fills(), *_kicks())
GROUPS: tuple[str, ...] = tuple(dict.fromkeys(e.group for e in EXERCISES))


def exercise(name: str) -> Exercise:
    for e in EXERCISES:
        if e.name == name:
            return e
    raise KeyError(name)


def clamp_bpm(bpm: float) -> int:
    return int(min(MAX_BPM, max(MIN_BPM, round(bpm))))


def _strokes(rows: Rows, span: int, start: int) -> list[Note]:
    """The notes of `rows`, played once over `span` bars from tick `start`."""
    notes = []
    for lane, written in rows:
        cells = written.replace(" ", "")
        step, uneven = divmod(BAR * span, len(cells))
        if uneven:
            raise ValueError(f"{len(cells)} strokes do not divide {span} bars: {written!r}")
        for i, c in enumerate(cells):
            if c != ".":
                hand = c.upper() if c in "RLrl" else ""
                notes.append(Note(start + i * step, lane, ghost=c in "rl", hand=hand))
    return notes


def _with_fills(ex: Exercise, bars: int) -> tuple[list[Note], list[Section]]:
    """The groove with the fill in every fourth bar, each landing on a crash: on the
    next first beat, unless the fill has one of its own."""
    lands = all(lane != "crash_r" for lane, _ in ex.fill)
    notes: list[Note] = []
    sections: list[Section] = []
    for bar in range(bars):
        start, at = bar * BAR, bar % PHRASE
        if at in (0, PHRASE - 1):
            sections.append(Section(start, "fill" if at else "groove"))
        played = _strokes(ex.fill if at == PHRASE - 1 else ex.rows, 1, start)
        if (
            lands and bar and at == 0
        ):  # out of a fill: the right hand takes the crash, not the hi-hat
            played = [
                replace(n, lane="crash_r") if n.tick == start and n.lane == "hihat" else n
                for n in played
            ]
        notes += played
    if lands and bars % PHRASE == 0:  # the last fill needs somewhere to land too
        notes += [Note(bars * BAR, "crash_r", hand="R"), Note(bars * BAR, "kick")]
    return notes, sections


def build(name: str, bpm: float | None = None, bars: int | None = None) -> Chart:
    """The chart for exercise `name` at `bpm` (its starting tempo if None)."""
    ex = exercise(name)
    tempo = clamp_bpm(ex.bpm if bpm is None else bpm)
    n = ex.bars if bars is None else max(1, bars)
    sections: list[Section] = []
    if ex.fill:
        notes, sections = _with_fills(ex, n)
    else:
        notes = [
            note
            for bar in range(0, n, ex.span)
            for note in _strokes(ex.rows, ex.span, bar * BAR)
            if note.tick < n * BAR
        ]
    if name == "Pad check":
        sections = [
            Section(bar * BAR, LANES[bar % len(LANES)].replace("_", " ")) for bar in range(n)
        ]
    notes.sort(key=lambda note: (note.tick, LANES.index(note.lane)))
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
    if len(ex.rows) > 1:
        return ""
    played = ex.rows[0][1].replace(" ", "").replace(".", "")
    if not set(played) <= set("RLrl"):
        return ""  # either hand will do
    size = next(
        n
        for n in range(4, len(played) + 1)
        if len(played) % n == 0 and played[:n] * (len(played) // n) == played
    )
    return played[:size]


def hands_hint(ex: Exercise) -> str:
    """Which hand goes where, in words, for an exercise without a sticking of its own."""
    if strokes(ex):
        return ""
    hands = {lane: {c.upper() for c in played} & {"R", "L"} for lane, played in ex.rows}
    keeper = "ride" if "ride" in hands else "hihat"
    if not hands.get(keeper):
        return "Alternate your hands" if any(hands.values()) else "Either hand"
    name = "hi-hat" if keeper == "hihat" else keeper
    if len(hands[keeper]) == 2:
        return f"Both hands on the {name}, starting with the right"
    if ex.fill:
        # only what comes after the last of the groove, if the fill starts with some
        fill = _strokes(ex.fill, 1, 0)
        start = max((n.tick for n in fill if n.lane == keeper), default=-1)
        played = [n.hand for n in sorted(fill, key=lambda n: n.tick) if n.hand and n.tick > start]
        turns = all(a != b for a, b in pairwise(played))
        return f"Right hand on the {name}, then " + (
            "alternate in the fill" if turns else "follow the letters in the fill"
        )
    return f"Right hand on the {name}" + (", left on the snare" if "snare" in hands else "")


def excerpt(ex: Exercise) -> tuple[list[Note], int]:
    """A bar or two that shows how `ex` goes, to be repeated, and its length in
    ticks. A fill drill gives its last bar of groove and the fill; the pad check
    gives one hit on each pad."""
    if ex.name == "Pad check":
        return [Note(i * RES, lane) for i, lane in enumerate(LANES)], len(LANES) * RES
    bars = PHRASE if ex.fill else ex.span
    start, end = max(0, bars - 2) * BAR, bars * BAR
    notes = build(ex.name, bars=bars).notes
    return [replace(n, tick=n.tick - start) for n in notes if start <= n.tick < end], end - start


# -- several exercises in one chart ----------------------------------------------


def set_seconds(names: Sequence[str], bpm: float) -> float:
    """How long a set lasts, with the rests before each of its exercises."""
    bars = sum(exercise(name).bars + REST_BARS for name in names)
    return bars * 240 / clamp_bpm(bpm)


def build_set(names: Sequence[str], bpm: float) -> Chart:
    """The exercises `names`, one after another, as one chart at `bpm`. The first
    starts at tick 0, so the rest before it is the count-in. A fill drill's last
    crash falls on the first beat of the rest after it."""
    tempo = clamp_bpm(bpm)
    rest = REST_BARS * BAR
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
