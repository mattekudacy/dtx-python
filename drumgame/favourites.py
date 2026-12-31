"""The songs marked as favourites, kept in a small JSON file beside the scores."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from drumgame.scores import Scores, default_path


class Favourites:
    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else default_path().with_name("favourites.json")
        self._keys: set[str] = set()
        try:
            loaded = json.loads(self.path.read_text("utf-8"))
            if isinstance(loaded, list):
                self._keys = {k for k in loaded if isinstance(k, str)}
        except (OSError, ValueError):
            pass  # no file yet, or one we cannot read

    def has(self, chart_path: Path | None) -> bool:
        return Scores.key(chart_path) in self._keys

    def toggle(self, chart_path: Path | None) -> bool:
        """Mark or unmark. True if it is a favourite now."""
        self._keys ^= {Scores.key(chart_path)}
        self._save()
        return self.has(chart_path)

    def _save(self) -> None:
        """Write atomically; a disk problem loses the mark, not the game."""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".favourites-", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(sorted(self._keys), f, indent=1)
                os.replace(tmp, self.path)
            except BaseException:
                os.unlink(tmp)
                raise
        except OSError:
            pass
