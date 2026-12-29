"""Replays: the hits of the best run of each chart, and playing them again.

A run is stored as what was hit and when, in song time. Judging those hits
again gives the same result, so a replay can be watched, or raced as a "ghost"
whose score is compared with yours. No pygame in here.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from drumgame.chart.model import TimedNote
from drumgame.game.judge import HitWindows, Judge
from drumgame.scores import Scores, default_path

VERSION = 1


def default_dir() -> Path:
    return default_path().parent / "replays"


def fingerprint(notes: Sequence[TimedNote], windows: HitWindows) -> str:
    """What a replay was played against. A changed chart, lane layout or judging
    window would give the stored hits a different score, so they no longer count."""
    what = [(round(n.time, 4), n.lane) for n in notes], windows.perfect_s, windows.good_s
    return hashlib.sha256(json.dumps(what).encode()).hexdigest()


@dataclass(frozen=True)
class Replay:
    score: int
    fingerprint: str
    hits: tuple[tuple[float, str], ...]  # (song time, lane), in the order played


def _file(chart_path: Path | None, folder: Path | None) -> Path:
    name = hashlib.sha256(Scores.key(chart_path).encode()).hexdigest()[:32]
    return (folder or default_dir()) / f"{name}.json"


def load(chart_path: Path | None, matching: str, folder: Path | None = None) -> Replay | None:
    """The stored run of this chart, if there is one that still `matching` it."""
    try:
        data = json.loads(_file(chart_path, folder).read_text("utf-8"))
        if data["version"] != VERSION or data["fingerprint"] != matching:
            return None
        hits = tuple((float(t), str(lane)) for t, lane in data["hits"])
        return Replay(int(data["score"]), matching, hits)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def keep(chart_path: Path | None, replay: Replay, folder: Path | None = None) -> bool:
    """Store `replay` if it beats the one there. A disk problem loses the replay,
    not the game."""
    old = load(chart_path, replay.fingerprint, folder)
    if old is not None and old.score >= replay.score:
        return False
    path = _file(chart_path, folder)
    data = {
        "version": VERSION,
        "score": replay.score,
        "fingerprint": replay.fingerprint,
        "hits": replay.hits,
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".replay-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f)
            os.replace(tmp, path)
        except BaseException:
            os.unlink(tmp)
            raise
    except OSError:
        return False
    return True


class Ghost:
    """A stored run judged again, a moment at a time."""

    def __init__(self, replay: Replay, notes: Sequence[TimedNote], windows: HitWindows) -> None:
        self.replay = replay
        self.judge = Judge(notes, windows)
        self._next = 0

    def score_at(self, now: float) -> int:
        """What that run had scored by `now`. Time only moves forwards."""
        hits = self.replay.hits
        while self._next < len(hits) and hits[self._next][0] <= now:
            t, lane = hits[self._next]
            self.judge.hit(lane, t)
            self._next += 1
        return self.judge.stats.score
