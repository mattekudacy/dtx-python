"""The music behind the menus.

One track loops while the player is in the menus. It starts half a second after
the menus have been quiet (so coming back from a song, or from a preview, is not
sudden), steps aside while a song's preview plays or a song is being played, and
uses the music volume from the settings. It plays through the same audio engine
as everything else, so it only ever starts when nothing else is using it.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from importlib import resources
from typing import Any

import numpy as np

from drumgame.game.audio import build_program, load_music

DELAY_S = 0.5  # quiet this long before the music comes in
FADE_IN_S = 0.8
LEVEL = 0.6  # of the music volume setting: menu sounds should stand out
TRACK = "beyond_the_high_score.mp3"


def track_path() -> str:
    return str(resources.files("drumgame").joinpath("assets", "music", TRACK))


def fade_in(pcm: np.ndarray, rate: int, seconds: float = FADE_IN_S) -> np.ndarray:
    """`pcm` with its first `seconds` ramped up from silence (a copy)."""
    out = pcm.copy()
    n = min(len(out), int(rate * seconds))
    if n:
        out[:n] = (out[:n].astype(np.float32) * np.linspace(0.0, 1.0, n)[:, None]).astype(out.dtype)
    return out


class MenuMusic:
    def __init__(self) -> None:
        self.audio: Any = None
        self.volume: Callable[[], int] = lambda: 100
        self.path = ""
        self.hold = False  # a screen wants silence (its own audio is coming)
        self._program: np.ndarray | None = None
        self._built_for: tuple[int, int] | None = None
        self._pcm: np.ndarray | None = None
        self._decoding = False
        self._quiet_since: float | None = None

    def attach(self, audio: Any, volume: Callable[[], int], path: str | None = None) -> None:
        self.audio = audio
        self.volume = volume
        self.path = path or track_path()
        self._program = None
        self._built_for = None

    def detach(self) -> None:
        self.audio = None
        self._program = None

    def owns_audio(self) -> bool:
        """True while the engine holds this music's program."""
        return (
            self.audio is not None
            and self._program is not None
            and self.audio.program is self._program
        )

    def tick(self, now: float) -> None:
        """Call once a frame from a menu screen."""
        audio = self.audio
        if audio is None or not audio.is_open or self.volume() <= 0:
            return
        if self.owns_audio() and audio.playing:
            self._quiet_since = None
            if audio.at_end:
                audio.play()  # loop
            return
        if audio.playing or self.hold:  # a preview or a song has the engine
            self._quiet_since = None
            return
        if self._quiet_since is None:
            self._quiet_since = now
            return
        if now - self._quiet_since >= DELAY_S:
            self._start()

    # -- starting ------------------------------------------------------------

    def _start(self) -> None:
        audio = self.audio
        rate = audio.sample_rate
        if self._pcm is None:
            if not self._decoding:
                self._decoding = True
                threading.Thread(target=self._decode, args=(rate,), daemon=True).start()
            return
        if not len(self._pcm):
            return  # the track would not load
        gain = self.volume() / 100 * LEVEL
        key = (rate, round(gain * 100))
        if self._program is None or self._built_for != key:
            self._program = build_program(
                rate, 0.0, music=fade_in(self._pcm, rate), music_gain=gain
            )
            self._built_for = key
        audio.load(self._program, 0.0)
        audio.play()
        self._quiet_since = None

    def _decode(self, rate: int) -> None:
        try:
            self._pcm = load_music(self.path, rate)
        except Exception:  # no track, or it will not decode: the menus are just quiet
            self._pcm = np.zeros((0, 2), dtype=np.int16)
        finally:
            self._decoding = False


MUSIC = MenuMusic()
