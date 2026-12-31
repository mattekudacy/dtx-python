"""The music behind the menus.

One track loops while the player is in the menus. It starts half a second after
the menus have been quiet (so coming back from a song, or from a preview, is not
sudden), steps aside while a song's preview plays or a song is being played, and
uses the music volume from the settings. It plays through the same audio engine
as everything else, so it only ever starts when nothing else is using it.

The title screen is the exception: it calls `prepare`, `announce` and `start`
itself, so that the name is spoken, and the track comes in, on its cues.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from importlib import resources
from typing import Any

import numpy as np

from drumgame.game.audio import build_program, load_music
from drumgame.game.voices import Voice

DELAY_S = 0.5  # quiet this long before the music comes in
FADE_IN_S = 0.8
LEVEL = 0.6  # of the music volume setting: menu sounds should stand out
TRACK = "beyond_the_high_score.mp3"
# The bundled track's beat, measured with `drumgame --detect-tempo`: it is always
# the same track, so there is no need to work it out on every start.
BEAT_S = 60 / 158.0
FIRST_HIT_S = 1.2146  # where in the track its first sound is, which is on a beat
NAME_CHANNEL = "name"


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
        self.voice: Voice | None = None  # the name, spoken once per run
        self._announced = False

    def attach(
        self,
        audio: Any,
        volume: Callable[[], int],
        path: str | None = None,
        voice: str | None = None,
    ) -> None:
        self.audio = audio
        self.volume = volume
        self.path = path or track_path()
        self._program = None
        self._built_for = None
        self.voice = Voice(voice) if voice else None
        self._announced = False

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

    # -- cues, for the title screen -------------------------------------------

    def _audible(self) -> bool:
        return self.audio is not None and self.audio.is_open and self.volume() > 0

    def prepare(self) -> None:
        """Get the name and the track ready in the background."""
        if not self._audible():
            return
        if self.voice is not None:
            self.voice.start_loading(self.audio.sample_rate)
        if self._pcm is None:
            self._load()

    def announce(self) -> bool:
        """Say the game's name, once per run, over the music, which dips while it
        speaks. False while the clip is still being decoded: ask again."""
        voice = self.voice
        if voice is None or self._announced or not self._audible():
            return True
        voice.start_loading(self.audio.sample_rate)
        if not voice.ready:
            return False
        self._announced = True
        if voice.pcm is not None and len(voice.pcm):
            self.audio.play_pcm(voice.pcm, self.volume() / 100, duck=True, channel=NAME_CHANNEL)
        return True

    def hush(self) -> None:
        """Stop the name if it is being spoken."""
        if self.audio is not None:
            self.audio.cut(NAME_CHANNEL)

    def start(self, at_s: float = 0.0) -> bool:
        """Play the track from `at_s` now, without waiting for quiet. False while
        it is still being decoded: ask again, with a later `at_s`."""
        if not self._audible():
            return True
        if self._pcm is None:
            self._load()
            return False
        self._start(at_s)
        return True

    def beats(self, now: float) -> float | None:
        """How many beats of the track have been heard since its first sound, with
        the fraction, or None when it is not playing."""
        if not (self.owns_audio() and self.audio.playing):
            return None
        heard = self.audio.heard(now)
        return None if heard is None else (heard - FIRST_HIT_S) / BEAT_S

    # -- starting ------------------------------------------------------------

    def _start(self, at_s: float = 0.0) -> None:
        audio = self.audio
        if self._pcm is None:
            self._load()
            return
        if not len(self._pcm):
            return  # the track would not load
        key = self._key()
        if self._program is None or self._built_for != key:  # the volume was changed
            self._program, self._built_for = self._mix(self._pcm, key), key
        audio.load(self._program, 0.0)
        audio.play(round(max(0.0, at_s) * audio.sample_rate))
        self._quiet_since = None

    def _key(self) -> tuple[int, int]:
        """What a program is built for: the sample rate and the level."""
        return (self.audio.sample_rate, round(self.volume() * LEVEL))

    @staticmethod
    def _mix(pcm: np.ndarray, key: tuple[int, int]) -> np.ndarray:
        rate, percent = key
        return build_program(rate, 0.0, music=fade_in(pcm, rate), music_gain=percent / 100)

    def _load(self) -> None:
        if not self._decoding:
            self._decoding = True
            threading.Thread(target=self._decode, args=(self._key(),), daemon=True).start()

    def _decode(self, key: tuple[int, int]) -> None:
        """Runs on a thread: also mixes the program, which is too slow for a frame."""
        try:
            pcm = load_music(self.path, key[0])
            if len(pcm):
                self._program, self._built_for = self._mix(pcm, key), key
            self._pcm = pcm
        except Exception:  # no track, or it will not decode: the menus are just quiet
            self._pcm = np.zeros((0, 2), dtype=np.int16)
        finally:
            self._decoding = False


MUSIC = MenuMusic()
