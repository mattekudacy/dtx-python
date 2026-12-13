"""Guitar Pro 3, 4 and 5 files (.gp3 .gp4 .gp5) -> Chart.

Reads a percussion track, plays out the repeats (the chart has to contain every
pass), and follows tempo and time-signature changes. Guitar Pro 6, 7 and 8
files (.gpx, .gp) are a different format and are not read: export a .gp5 or a
MIDI file from the program instead.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from drumgame.chart.importers.midi import GM_DRUM_MAP
from drumgame.chart.model import Chart, Note, Section, TempoEvent, TimeSigEvent

RESOLUTION = 960  # Guitar Pro's ticks per quarter note
MAX_MEASURES = 5000  # a malformed repeat structure must not loop forever
UNSUPPORTED = {".gp": "Guitar Pro 7/8", ".gpx": "Guitar Pro 6"}


@dataclass
class GpImport:
    chart: Chart
    warnings: list[str] = field(default_factory=list)
    track_name: str = ""

    def summary(self) -> str:
        from collections import Counter

        counts = Counter(n.lane for n in self.chart.notes)
        lanes = ", ".join(
            f"{lane} {n}" for lane, n in sorted(counts.items(), key=lambda kv: -kv[1])
        )
        return (
            f"imported {len(self.chart.notes)} notes from {self.track_name!r} ({lanes or 'none'})"
        )


def play_order(headers) -> list[int]:
    """Indices of the measures in the order they are played, repeats and
    alternative endings included.

    `repeatClose` is the number of extra passes (1 = play the section twice).
    `repeatAlternative` is a bitmask over pass numbers counted from 0: bit k set
    means the measure is played on pass k.
    """
    order: list[int] = []
    n = len(headers)
    i = 0
    open_at = 0
    passes = 0
    jumped = False
    while i < n and len(order) < MAX_MEASURES:
        h = headers[i]
        if h.isRepeatOpen and not jumped:
            open_at, passes = i, 0
        jumped = False
        if h.repeatAlternative > 0 and not h.repeatAlternative & (1 << passes):
            i += 1  # an ending for a different pass
            continue
        order.append(i)
        if h.repeatClose > 0 and passes < h.repeatClose:
            passes += 1
            i = open_at
            jumped = True
            continue
        if h.repeatClose > 0:  # the last pass: the group is finished
            open_at = i + 1
            if not (i + 1 < n and headers[i + 1].repeatAlternative > 0):
                passes = 0  # unless an ending after the bar still needs to know the pass
        i += 1
    return order


def import_guitarpro(path: str | Path, track: int | None = None) -> GpImport:
    """Read the drum part of a Guitar Pro file. `track` is the track's number
    (1 is the first); by default the first percussion track."""
    import guitarpro

    path = Path(path)
    if path.suffix.lower() in UNSUPPORTED:
        raise ValueError(
            f"{UNSUPPORTED[path.suffix.lower()]} files are not supported; "
            "export a .gp5 or a MIDI file from Guitar Pro instead"
        )
    try:
        song = guitarpro.parse(str(path))
    except Exception as exc:  # the library raises its own error types
        raise ValueError(f"could not read {path.name} as a Guitar Pro 3-5 file: {exc}") from exc

    warnings: list[str] = []
    drums = [t for t in song.tracks if t.isPercussionTrack]
    if track is not None:
        if not 1 <= track <= len(song.tracks):
            raise ValueError(f"track {track} does not exist; the file has {len(song.tracks)}")
        chosen = song.tracks[track - 1]
        if not chosen.isPercussionTrack:
            warnings.append(f"track {track} ({chosen.name!r}) is not marked as percussion")
    elif drums:
        chosen = drums[0]
        if len(drums) > 1:
            names = ", ".join(f"{t.number}: {t.name!r}" for t in drums)
            warnings.append(f"{len(drums)} drum tracks ({names}); using {chosen.number}")
    else:
        names = ", ".join(f"{t.number}: {t.name!r}" for t in song.tracks)
        raise ValueError(f"no drum track in this file (tracks: {names})")

    headers = song.measureHeaders
    order = play_order(headers)
    if len(order) >= MAX_MEASURES:
        warnings.append(f"stopped after {MAX_MEASURES} measures: the repeats may be malformed")

    # Where each played measure starts in the chart. The chart's ticks are
    # Guitar Pro's own (960 to a quarter note), so nothing is re-quantized.
    starts: list[int] = []
    tick = 0
    for idx in order:
        starts.append(tick)
        tick += headers[idx].length

    time_sigs: list[TimeSigEvent] = []
    sections: list[Section] = []
    previous = None
    for at, idx in zip(starts, order, strict=False):
        h = headers[idx]
        sig = (h.timeSignature.numerator, h.timeSignature.denominator.value)
        if sig != previous:
            time_sigs.append(TimeSigEvent(at, *sig))
            previous = sig
        if h.marker is not None and h.marker.title:
            sections.append(Section(at, h.marker.title))

    notes: set[tuple[int, str, bool]] = set()
    unmapped: dict[int, int] = {}
    for at, idx in zip(starts, order, strict=False):
        measure = chosen.measures[idx]
        base = headers[idx].start
        for voice in measure.voices:
            for beat in voice.beats:
                for note in beat.notes:
                    if note.type.name in ("rest", "tie"):
                        continue
                    lane = GM_DRUM_MAP.get(note.value)
                    if lane is None:
                        unmapped[note.value] = unmapped.get(note.value, 0) + 1
                        continue
                    ghost = bool(getattr(note.effect, "ghostNote", False))
                    notes.add((at + beat.start - base, lane, ghost))
    if unmapped:
        listing = ", ".join(f"{k} (x{v})" for k, v in sorted(unmapped.items()))
        warnings.append(f"skipped notes with no lane: MIDI note {listing}")

    tempos: dict[int, float] = {0: float(song.tempo)}
    for t in song.tracks:  # a tempo change is song-wide, whichever track holds it
        for at, idx in zip(starts, order, strict=False):
            base = headers[idx].start
            for voice in t.measures[idx].voices:
                for beat in voice.beats:
                    mix = getattr(beat.effect, "mixTableChange", None)
                    item = getattr(mix, "tempo", None) if mix else None
                    if item is not None and item.value > 0:
                        tempos[at + beat.start - base] = float(item.value)

    chart = Chart(
        title=song.title or path.stem,
        artist=song.artist,
        resolution=RESOLUTION,
        tempos=[TempoEvent(t, b) for t, b in sorted(tempos.items())],
        time_signatures=time_sigs or [TimeSigEvent(0, 4, 4)],
        notes=[Note(t, lane, ghost) for t, lane, ghost in sorted(notes)],
        sections=sections,
    )
    if not chart.notes:
        warnings.append("no drum notes found on that track")
    return GpImport(chart, warnings, chosen.name)
