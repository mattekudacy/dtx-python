"""The spoken clips: the name at start-up, "stage clear" and the difficulties.
They are decoded once, on a thread, and levelled so all peak at the same height."""

from __future__ import annotations

import re
import threading
from importlib import resources

import numpy as np

from drumgame.game.audio import load_music

NAME = "drumfreaks.mp3"
STAGE_CLEAR = "stage_clear.mp3"
STAGE_FAILED = "stage_failed.mp3"
RESULTS_TRACK = "ready_for_the_next_run.mp3"  # in assets/music
TIERS = ("basic", "advanced", "extreme", "master")  # each has a clip, easiest first
PEAK = 0.9  # of full scale


def voice_path(name: str) -> str:
    return str(resources.files("drumgame").joinpath("assets", "voice", name))


# What charts call their difficulties, down to the short forms in file names
# (xg_nov_d.dtx, mstr.dtx), against the four the game can say.
TIER_WORDS: dict[str, tuple[str, ...]] = {
    "basic": ("basic", "bas", "bsc", "easy", "novice", "nov", "beginner", "light"),
    "advanced": ("advanced", "adv", "normal", "regular", "reg", "medium", "standard"),
    "extreme": ("extreme", "ext", "hard", "expert", "exp", "heavy"),
    "master": ("master", "mas", "mst", "mstr", "ultimate"),
}


def tier(label: str, index: int) -> str | None:
    """Which of TIERS a difficulty is: by a word in its name if it is a known
    one, else by its place in the song. None for an unknown fifth or later."""
    for word in re.findall(r"[a-z]+", label.casefold()):
        for name, words in TIER_WORDS.items():
            if word in words:
                return name
    return TIERS[index] if 0 <= index < len(TIERS) else None


def trimmed(pcm: np.ndarray, floor: float = 0.01, tail: bool = False) -> np.ndarray:
    """`pcm` without the silence before it, so it answers a key press at once,
    and with `tail` without the silence after it, so it loops without a gap."""
    loud = np.flatnonzero(np.abs(pcm.astype(np.int32)).max(axis=1) > floor * 32767)
    if not len(loud):
        return pcm
    return pcm[loud[0] : loud[-1] + 1] if tail else pcm[loud[0] :]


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

    def __init__(self, path: str, trim: bool = False, loop: bool = False) -> None:
        self.path = path
        self.trim = trim
        self.loop = loop  # played round and round: trimmed at both ends
        self.pcm: np.ndarray | None = None
        self.rate = 44100
        self._loading = False

    def start_loading(self, rate: int) -> None:
        if self.pcm is None and not self._loading:
            self._loading = True
            self.rate = rate
            threading.Thread(target=self._load, args=(rate,), daemon=True).start()

    def _load(self, rate: int) -> None:
        pcm = load_voice(self.path, rate)
        self.pcm = trimmed(pcm, tail=self.loop) if self.trim or self.loop else pcm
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


def results_music() -> Voice:
    """The track behind the results screen, decoded like a clip."""
    if RESULTS_TRACK not in _shared:
        path = resources.files("drumgame").joinpath("assets", "music", RESULTS_TRACK)
        _shared[RESULTS_TRACK] = Voice(str(path), loop=True)
    return _shared[RESULTS_TRACK]


def difficulty(name: str) -> Voice:
    """The clip for one of TIERS, cut to start on the word."""
    file = f"{name}.mp3"
    if file not in _shared:
        _shared[file] = Voice(voice_path(file), trim=True)
    return _shared[file]
