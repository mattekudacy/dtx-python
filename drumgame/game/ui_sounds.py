"""Menu sounds: a small helper the screens call. With no audio device, or the
volume at 0, every call does nothing, so screens never have to check."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any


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

    def back(self) -> None:
        self.play("back")

    def deny(self) -> None:
        self.play("deny")


SILENT = UiSounds()
