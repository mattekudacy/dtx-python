"""Best scores, kept in a small JSON file so the menu can show them.

Only an ordinary finished run counts: not one quit early, and not one where you
slowed the song down or looped a section.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path


def default_path() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "drumgame" / "scores.json"


@dataclass(frozen=True)
class Best:
    score: int
    accuracy: float  # 0..1
    grade: str
    max_combo: int


class Scores:
    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else default_path()
        self._data: dict[str, dict] = {}
        try:
            loaded = json.loads(self.path.read_text("utf-8"))
            if isinstance(loaded, dict):
                self._data = {k: v for k, v in loaded.items() if isinstance(v, dict)}
        except (OSError, ValueError):
            pass  # no file yet, or one we cannot read: start empty rather than fail

    @staticmethod
    def key(chart_path: Path | None) -> str:
        return "builtin" if chart_path is None else str(Path(chart_path).resolve())

    def best(self, chart_path: Path | None) -> Best | None:
        d = self._data.get(self.key(chart_path))
        if not d:
            return None
        try:
            return Best(int(d["score"]), float(d["accuracy"]), str(d["grade"]), int(d["max_combo"]))
        except (KeyError, TypeError, ValueError):
            return None

    def record(self, chart_path: Path | None, best: Best) -> bool:
        """Keep `best` if it beats the stored one. True if it is a new record."""
        old = self.best(chart_path)
        if old is not None and old.score >= best.score:
            return False
        self._data[self.key(chart_path)] = {
            "score": best.score, "accuracy": round(best.accuracy, 4),
            "grade": best.grade, "max_combo": best.max_combo,
        }  # fmt: skip
        self._save()
        return True

    def _save(self) -> None:
        """Write atomically; a disk problem loses the score, not the game."""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".scores-", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(self._data, f, indent=1)
                os.replace(tmp, self.path)
            except BaseException:
                os.unlink(tmp)
                raise
        except OSError:
            pass
