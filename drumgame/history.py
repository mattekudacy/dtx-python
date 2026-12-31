"""Every run of every chart, so weak spots come from all your plays.

One JSON Lines file per chart, a line per run, only ever added to: the hits
(song time and lane) and what became of each note. No pygame in here.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections import deque
from collections.abc import Sequence
from pathlib import Path

from drumgame.chart.model import TimedNote
from drumgame.game.report import BarReport, Report, bar_of
from drumgame.scores import Scores, default_path

RECENT = 20  # weak spots look this far back, so that getting better shows
MISS_SHARE = 0.1  # a bar missed less often than this is not a weak spot

PERFECT, GOOD, MISSED, UNPLAYED = "PGM-"


def default_dir() -> Path:
    return default_path().parent / "history"


class History:
    """The runs of one chart as it is played now (`fingerprint` as for replays)."""

    def __init__(
        self, chart_path: Path | None, fingerprint: str, folder: Path | None = None
    ) -> None:
        self.chart_path = chart_path
        self.fingerprint = fingerprint
        name = hashlib.sha256(Scores.key(chart_path).encode()).hexdigest()[:32]
        self.file = (folder or default_dir()) / f"{name}.jsonl"

    def add(self, notes: str, hits: Sequence[tuple[float, str]], speed: float) -> None:
        """Keep one run: `notes` has a letter per note, in time order. A disk
        problem loses the run, not the game."""
        line = {
            "at": int(time.time()),
            "chart": None if self.chart_path is None else str(self.chart_path.resolve()),
            "fingerprint": self.fingerprint,
            "speed": speed,
            "notes": notes,
            "hits": [(round(t, 4), lane) for t, lane in hits],
        }
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            with self.file.open("a", encoding="utf-8") as f:
                # the newline first: a line cut short by a crash spoils only itself
                f.write("\n" + json.dumps(line))
        except OSError:
            pass

    def recent(self, count: int = RECENT) -> list[str]:
        """The note letters of the latest `count` runs that still match."""
        runs: deque[str] = deque(maxlen=count)
        try:
            with self.file.open(encoding="utf-8", errors="replace") as f:
                for line in f:
                    try:
                        data = json.loads(line)
                        if data["fingerprint"] == self.fingerprint:
                            runs.append(str(data["notes"]))
                    except (ValueError, KeyError, TypeError):
                        continue
        except OSError:
            pass
        return list(runs)

    def weak_spots(
        self, notes: Sequence[TimedNote], bar_times: Sequence[float]
    ) -> list[tuple[int, int]]:
        """As `Report.weak_spots`, over the recent runs together."""
        counts: dict[int, list[int]] = {}  # bar -> [asked, missed]
        for run in self.recent():
            for note, letter in zip(notes, run, strict=False):
                if letter == UNPLAYED:
                    continue
                c = counts.setdefault(bar_of(note.time, bar_times), [0, 0])
                c[0] += 1
                c[1] += letter == MISSED
        bars = tuple(
            BarReport(i, 0.0, total, miss if miss >= total * MISS_SHARE else 0)
            for i, (total, miss) in sorted(counts.items())
        )
        return Report((), 0.0, (), bars, None, None).weak_spots()


def lane_misses(
    runs: Sequence[str], notes: Sequence[TimedNote], into: dict[str, tuple[int, int]]
) -> None:
    """Add to `into` (lane -> asked, missed) what `runs` of `notes` made of each drum."""
    for run in runs:
        for note, letter in zip(notes, run, strict=False):
            if letter != UNPLAYED:
                asked, missed = into.get(note.lane, (0, 0))
                into[note.lane] = (asked + 1, missed + (letter == MISSED))


def charts_played(folder: Path | None = None) -> list[Path | None]:
    """The charts with a history, the latest played first. None is the built-in one."""
    found: list[tuple[float, Path | None]] = []
    for file in (folder or default_dir()).glob("*.jsonl"):
        try:
            with file.open(encoding="utf-8", errors="replace") as f:
                last = deque((line for line in f if line.strip()), maxlen=1)
            chart = json.loads(last[0])["chart"]
            found.append((file.stat().st_mtime, None if chart is None else Path(chart)))
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            continue
    return [chart for _, chart in sorted(found, key=lambda f: f[0], reverse=True)]
