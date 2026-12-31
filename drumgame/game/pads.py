"""Running the menus from the kit: a pad hit becomes the key it stands for.

A screen says which pads do what in `pad_keys`. Hits are ignored for a moment
after a screen appears, so that the drumming which ended a song, or the hit that
opened this screen, does not choose something on it.
"""

from __future__ import annotations

import queue

import pygame

from drumgame.game import pointer

GUARD_S = 0.6
AWAY_S = 0.3  # a screen not shown for this long counts as new again
MIN_VELOCITY = 15  # softer than this is a knock or crosstalk, not a choice

MENU_KEYS = {
    "tom_hi": "Up",
    "tom_mid": "Down",
    "hihat": "Left",
    "ride": "Right",
    "snare": "Enter",
    "crash_r": "Enter",
    "crash_l": "Esc",
}
SONG_KEYS = {**MENU_KEYS, "tom_floor": "F2"}  # the floor tom marks a favourite
DRILL_KEYS = {**MENU_KEYS, "snare": "Space", "tom_floor": "Tab"}  # snare checks, crash starts
DOWNLOAD_KEYS = {**MENU_KEYS, "tom_floor": "Tab"}


class Pads:
    def __init__(self) -> None:
        self.queue: queue.Queue | None = None  # the session's hits
        self._screen: object = None
        self._seen = 0.0
        self._ready = 0.0

    def hold(self, now: float) -> None:
        """Ignore hits for a moment: what is on screen has just changed."""
        self._ready = now + GUARD_S

    def tick(self, screen: object, keys: dict[str, str] | None, now: float) -> None:
        """Once a frame, from whatever screen is showing. With `keys`, post the
        key for the first hit that counts; without, leave the hits alone."""
        if screen is not self._screen or now - self._seen > AWAY_S:
            self.hold(now)
        self._screen, self._seen = screen, now
        if keys is None or self.queue is None:
            return
        posted = False
        while True:
            try:
                hit = self.queue.get_nowait()
            except queue.Empty:
                return
            if posted or now < self._ready or hit.source != "midi" or hit.velocity < MIN_VELOCITY:
                continue
            key = keys.get(hit.lane)
            event = pointer.key_event(key) if key else None
            if event is not None:
                pygame.event.post(event)
                posted = True  # one at a time: it may change what the next one means


PADS = Pads()
