"""Changing a chart: notes on and off, ghosts, tempo and where the audio starts,
with undo, and saved as a copy. No pygame in here."""

from __future__ import annotations

import re
from dataclasses import replace
from itertools import pairwise
from pathlib import Path

from drumgame.chart.model import Chart, Note, TempoEvent
from drumgame.chart.timing import TempoMap, beat_grid

MIN_BPM, MAX_BPM = 20.0, 400.0
UNDO_KEPT = 200
SPARE_BARS = 4  # empty bars past the end, to write more into
EDITED = re.compile(r" \(edited(?: \d+)?\)$")


class Editor:
    def __init__(self, chart: Chart) -> None:
        self.base = chart
        self.resolution = chart.resolution
        self.notes: dict[tuple[int, str], Note] = {(n.tick, n.lane): n for n in chart.notes}
        self.tempos = tuple(sorted(chart.tempos, key=lambda t: t.tick))
        self.shift_ms = 0.0  # how far the audio (and video) has been moved
        self._undo: list[tuple] = []
        self._redo: list[tuple] = []
        self._saved = self._state()

    # -- state and history ----------------------------------------------------

    def _state(self) -> tuple:
        return (dict(self.notes), self.tempos, self.shift_ms)

    def _restore(self, state: tuple) -> None:
        notes, self.tempos, self.shift_ms = state
        self.notes = dict(notes)

    def _remember(self) -> None:
        self._undo.append(self._state())
        del self._undo[:-UNDO_KEPT]
        self._redo.clear()

    def undo(self) -> bool:
        if not self._undo:
            return False
        self._redo.append(self._state())
        self._restore(self._undo.pop())
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        self._undo.append(self._state())
        self._restore(self._redo.pop())
        return True

    @property
    def changed(self) -> bool:
        return self._state() != self._saved

    # -- notes ----------------------------------------------------------------

    def find(self, tick: int, lane: str, step: int) -> Note | None:
        """The note of `lane` shown in the cell at `tick`: the nearest one within
        half a step, since imported notes need not sit on the grid."""
        near = [
            n
            for (t, name), n in self.notes.items()
            if name == lane and -step / 2 <= t - tick < step / 2
        ]
        return min(near, key=lambda n: abs(n.tick - tick), default=None)

    def _sample_for(self, tick: int, lane: str) -> str:
        """The drum sound of the nearest note in the lane, so that a new note
        sounds like its neighbours."""
        others = [n for n in self.notes.values() if n.lane == lane and n.sample]
        return min(others, key=lambda n: abs(n.tick - tick)).sample if others else ""

    def toggle(self, tick: int, lane: str, step: int) -> bool:
        """Add a note, or take away the one there. True if one was added."""
        note = self.find(tick, lane, step)
        sample = self._sample_for(tick, lane)
        self._remember()
        if note is not None:
            del self.notes[note.tick, lane]
            return False
        self.notes[tick, lane] = Note(tick, lane, False, sample)
        return True

    def ghost(self, tick: int, lane: str, step: int) -> None:
        """Make the note a ghost note or a full one; with none there, add a ghost."""
        note = self.find(tick, lane, step) or Note(tick, lane, False, self._sample_for(tick, lane))
        added = (note.tick, lane) not in self.notes
        self._remember()
        self.notes[note.tick, lane] = replace(note, ghost=added or not note.ghost)

    # -- timing ---------------------------------------------------------------

    def tempo_map(self) -> TempoMap:
        return TempoMap(self.resolution, self.tempos)

    def bpm_at(self, tick: int) -> float:
        past = [t for t in self.tempos if t.tick <= tick]
        return (past or self.tempos)[-1 if past else 0].bpm

    def change_bpm(self, tick: int, delta: float) -> None:
        """Change the tempo in force at `tick`."""
        past = [i for i, t in enumerate(self.tempos) if t.tick <= tick]
        i = past[-1] if past else 0
        old = self.tempos[i]
        bpm = round(max(MIN_BPM, min(MAX_BPM, old.bpm + delta)), 3)
        if bpm == old.bpm:
            return
        self._remember()
        self.tempos = (*self.tempos[:i], TempoEvent(old.tick, bpm), *self.tempos[i + 1 :])

    def shift_audio(self, ms: float) -> bool:
        """Start the audio `ms` later (negative: sooner). False with no audio."""
        if self.base.audio is None:
            return False
        self._remember()
        self.shift_ms = round(self.shift_ms + ms, 3)
        return True

    @property
    def offset_ms(self) -> float:
        return (self.base.audio.offset_ms if self.base.audio else 0.0) + self.shift_ms

    def bars(self, seconds: float = 0.0) -> list[tuple[int, int]]:
        """(first tick, tick after the last) of every bar, through the notes, the
        audio's `seconds` and a few bars to spare."""
        longest = max(
            (self.resolution * 4 * s.numerator // s.denominator for s in self.base.time_signatures),
            default=self.resolution * 4,
        )
        end = max((t for t, _ in self.notes), default=0)
        end = max(end, int(self.tempo_map().seconds_to_tick(seconds))) + SPARE_BARS * longest
        beats = beat_grid(self.resolution, self.base.time_signatures, end + longest)
        starts = [b.tick for b in beats if b.beat == 0]
        return [(a, b) for a, b in pairwise(starts) if a <= end]

    # -- saving ---------------------------------------------------------------

    def chart(self, title: str | None = None) -> Chart:
        """The chart as edited."""
        base, shift = self.base, self.shift_ms
        return replace(
            base,
            title=title or base.title,
            tempos=list(self.tempos),
            notes=[n for _, n in sorted(self.notes.items())],
            audio=replace(base.audio, offset_ms=round(base.audio.offset_ms + shift, 3))
            if base.audio
            else None,
            layers=[replace(a, offset_ms=round(a.offset_ms + shift, 3)) for a in base.layers],
            video=replace(base.video, offset_ms=round(base.video.offset_ms + shift, 3))
            if base.video
            else None,
        )

    def save(self, path: Path) -> None:
        self.chart(path.stem).save(path)
        self._saved = self._state()


def copy_path(source: Path | None, title: str, songs_dir: Path) -> Path:
    """Where to save the edited chart: beside the original, so that its sounds and
    pictures are still found, and never over it. A file that is already an edited
    copy is saved over."""
    if source is not None and source.suffix.lower() == ".json" and EDITED.search(source.stem):
        return source
    folder = source.parent if source is not None else songs_dir / "Edited"
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", EDITED.sub("", title)).strip(" .")[:80]
    stem = f"{name or 'Chart'} (edited)"
    path, n = folder / f"{stem}.json", 1
    while path.exists():
        n += 1
        path = folder / f"{name or 'Chart'} (edited {n}).json"
    return path
