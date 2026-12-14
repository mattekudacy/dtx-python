"""The spoken clips: the name at start-up and "stage clear". They are decoded
once, on a thread, and levelled so both come out at the same loudness."""

from __future__ import annotations

import threading
from importlib import resources

import numpy as np

from drumgame.game.audio import load_music

NAME = "drumfreaks.mp3"
STAGE_CLEAR = "stage_clear.mp3"
PEAK = 0.9  # of full scale


def voice_path(name: str) -> str:
    return str(resources.files("drumgame").joinpath("assets", "voice", name))


def levelled(pcm: np.ndarray, peak: float = PEAK) -> np.ndarray:
    """`pcm` scaled so its loudest sample reaches `peak` of full scale."""
    top = int(np.abs(pcm.astype(np.int32)).max()) if len(pcm) else 0
    if top == 0:
        return pcm
    return np.clip(pcm.astype(np.float32) * (peak * 32767 / top), -32768, 32767).astype(np.int16)


def load_voice(path: str, rate: int) -> np.ndarray:
    """The clip at `path`, decoded at `rate` and levelled. Empty if it will not load."""
    try:
        return levelled(load_music(path, rate))
    except Exception:  # a missing or broken clip is silence, never a crash
        return np.zeros((0, 2), dtype=np.int16)


class Voice:
    """One clip, decoded in the background the first time `start_loading` is called."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.pcm: np.ndarray | None = None
        self.rate = 44100
        self._loading = False

    def start_loading(self, rate: int) -> None:
        if self.pcm is None and not self._loading:
            self._loading = True
            self.rate = rate
            threading.Thread(target=self._load, args=(rate,), daemon=True).start()

    def _load(self, rate: int) -> None:
        self.pcm = load_voice(self.path, rate)
        self._loading = False

    @property
    def ready(self) -> bool:
        return self.pcm is not None

    @property
    def seconds(self) -> float:
        return 0.0 if self.pcm is None else len(self.pcm) / self.rate


_shared: dict[str, Voice] = {}


def shared(name: str) -> Voice:
    """The one decoded copy of a bundled clip, so it is read once per run."""
    if name not in _shared:
        _shared[name] = Voice(voice_path(name))
    return _shared[name]
