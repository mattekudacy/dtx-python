"""Per-song corrections for music that is slightly off its chart, in ms.

Kept in a small JSON file beside the scores, so the chart itself is never
rewritten. Positive plays the music later.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from drumgame.scores import Scores, default_path

LIMIT_MS = 1000


def _clamp(ms: int) -> int:
    return max(-LIMIT_MS, min(LIMIT_MS, ms))


class SongOffsets:
    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else default_path().with_name("song_offsets.json")
        self._data: dict[str, int] = {}
        try:
            loaded = json.loads(self.path.read_text("utf-8"))
            if isinstance(loaded, dict):
                self._data = {k: _clamp(v) for k, v in loaded.items() if type(v) is int}
        except (OSError, ValueError):
            pass  # no file yet, or one we cannot read

    def get(self, chart_path: Path | None) -> int:
        return self._data.get(Scores.key(chart_path), 0)

    def set(self, chart_path: Path | None, ms: int) -> None:
        """Remember `ms` for this song; 0 forgets it. Written atomically, and a
        disk problem loses the correction, not the game."""
        key = Scores.key(chart_path)
        if ms:
            self._data[key] = _clamp(ms)
        else:
            self._data.pop(key, None)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".offsets-", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(self._data, f, indent=1)
                os.replace(tmp, self.path)
            except BaseException:
                os.unlink(tmp)
                raise
        except OSError:
            pass
