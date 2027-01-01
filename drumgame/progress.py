"""How much you have practised, and how each song has gone. No pygame in here.

Songs are read from their run history. Warm-ups and drills keep no history, so
their time goes in `practice.jsonl` beside it. Time is what you spent playing:
from the first hit of a run to its last.
"""

from __future__ import annotations

import datetime
import json
import time
from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from drumgame import history
from drumgame.game.judge import SCORE, Judgement
from drumgame.scores import default_path


def log_path() -> Path:
    return default_path().with_name("practice.jsonl")


def seconds_of(hits: Sequence[tuple[float, str]], speed: float) -> float:
    """The real time from the first hit to the last, of `hits` in song time."""
    if not hits:
        return 0.0
    times = [t for t, _ in hits]
    return (max(times) - min(times)) / max(speed, 0.1)


def log_played(seconds: float, path: Path | None = None) -> None:
    """Keep the time of a run that has no history. A disk problem loses it."""
    if seconds <= 0:
        return
    path = path or log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write("\n" + json.dumps({"at": int(time.time()), "seconds": round(seconds, 1)}))
    except OSError:
        pass


def accuracy_of(notes: str) -> float | None:
    """The accuracy of a run from its letters, or None unless all of it was played."""
    if not notes or set(notes) - {history.PERFECT, history.GOOD, history.MISSED}:
        return None
    score = (
        notes.count(history.PERFECT) * SCORE[Judgement.PERFECT]
        + notes.count(history.GOOD) * SCORE[Judgement.GOOD]
    )
    return score / (len(notes) * SCORE[Judgement.PERFECT])


@dataclass(frozen=True)
class Song:
    chart: Path | None  # None is the built-in one
    runs: int
    seconds: float
    # whole runs at full speed of the chart as it was last played, oldest first
    accuracies: tuple[float, ...]
    last_at: int


@dataclass(frozen=True)
class Progress:
    songs: tuple[Song, ...]  # the latest played first
    days: dict[datetime.date, float]  # seconds played, songs and drills

    def since(self, day: datetime.date) -> float:
        return sum(s for d, s in self.days.items() if d >= day)


def _lines(path: Path) -> Iterator[dict]:
    try:
        with path.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    data = json.loads(line)
                except ValueError:
                    continue
                if isinstance(data, dict):
                    yield data
    except OSError:
        return


def load(folder: Path | None = None, log: Path | None = None) -> Progress:
    days: defaultdict[datetime.date, float] = defaultdict(float)

    def count(at: int, seconds: float) -> None:
        days[datetime.date.fromtimestamp(at)] += seconds

    songs = []
    for file in (folder or history.default_dir()).glob("*.jsonl"):
        runs, total, last_at, chart, fingerprint = 0, 0.0, 0, None, None
        whole: list[tuple[str, float]] = []
        for data in _lines(file):
            try:
                at, speed = int(data["at"]), float(data["speed"])
                seconds = seconds_of(data["hits"], speed)
                count(at, seconds)
                name, notes = data["chart"], str(data["notes"])
                chart = None if name is None else Path(name)
                fingerprint = data["fingerprint"]
            except (KeyError, TypeError, ValueError, OverflowError, OSError):
                continue
            runs, total, last_at = runs + 1, total + seconds, max(last_at, at)
            accuracy = accuracy_of(notes) if speed >= 1.0 else None
            if accuracy is not None:
                whole.append((fingerprint, accuracy))
        if runs:
            accuracies = tuple(a for f, a in whole if f == fingerprint)
            songs.append(Song(chart, runs, total, accuracies, last_at))
    for data in _lines(log or log_path()):
        try:
            count(int(data["at"]), float(data["seconds"]))
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            continue
    songs.sort(key=lambda s: s.last_at, reverse=True)
    return Progress(tuple(songs), dict(days))


def spoken(seconds: float) -> str:
    """'45 min', '2 h 05 min'."""
    minutes = round(seconds / 60)
    if minutes < 60:
        return "under 1 min" if 0 < seconds < 60 else f"{minutes} min"
    return f"{minutes // 60} h {minutes % 60:02d} min"
