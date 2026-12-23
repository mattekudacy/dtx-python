"""Menu sounds: a small helper the screens call. With no audio device, or the
volume at 0, every call does nothing, so screens never have to check."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from drumgame.game import voices


class UiSounds:
    def __init__(self, audio: Any = None, volume: Callable[[], int] = lambda: 50) -> None:
        self.audio = audio  # an AudioEngine, or None
        self._volume = volume  # asked each time, so the setting takes effect at once

    def play(self, name: str) -> None:
        gain = self._volume() / 100
        if self.audio is not None and gain > 0:
            self.audio.play_sound(name, gain)

    def move(self) -> None:
        self.play("move")

    def select(self) -> None:
        self.play("select")

    def lock(self) -> None:
        """A song was chosen to play."""
        self.play("lock")

    def prepare_difficulties(self) -> None:
        """Decode the difficulty clips now, so the first one is not late."""
        if self.audio is not None:
            for name in voices.TIERS:
                voices.difficulty(name).start_loading(self.audio.sample_rate)

    def difficulty(self, label: str, index: int) -> None:
        """Say a difficulty over the music, both at full level: neither is turned
        down for the other. A new one cuts off the last; one the game has no word
        for just ticks."""
        name = voices.tier(label, index)
        clip = voices.difficulty(name).pcm if name else None
        if clip is None or not len(clip):
            self.move()
        elif self.audio is not None and self._volume() > 0:  # 0 means menus are silent
            self.audio.play_pcm(clip, 1.0, channel="difficulty")

    def back(self) -> None:
        self.play("back")

    def deny(self) -> None:
        self.play("deny")


SILENT = UiSounds()
