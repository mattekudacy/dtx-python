"""The mouse: where things can be clicked, and the drumstick cursor.

`Zones` is a list of rectangles a screen fills while it draws, each with a tag
saying what it does; the event loop asks which tag is under the mouse.

`Dust` is the sparkle trail behind the cursor. It is pure maths (no pygame) so
it can be tested; `Pointer` draws it.
"""

from __future__ import annotations

import math
import random
from collections.abc import Hashable
from dataclasses import dataclass

import pygame

from drumgame.game import art

DUST_COLORS: tuple[tuple[int, int, int], ...] = (
    (255, 120, 200),  # pink
    (110, 220, 255),  # cyan
    (255, 214, 90),  # gold
    (190, 150, 255),  # violet
    (255, 255, 255),
)
MAX_DUST = 90
LIFE_S = 0.75
SPAWN_PER_PX = 0.22  # grains per pixel the cursor travels
IDLE_SPAWN_PER_S = 7.0  # a faint shimmer even when the mouse rests
REST_DEG, STRIKE_DEG = 47.0, 33.0  # how the stick lies: at rest, and while pressed
HIDE_AFTER_S = 2.5  # during play the cursor fades out when still


class Zones:
    """Click targets for one frame. Later zones sit on top of earlier ones."""

    def __init__(self) -> None:
        self._zones: list[tuple[pygame.Rect, Hashable]] = []

    def clear(self) -> None:
        self._zones.clear()

    def add(self, rect: pygame.Rect, tag: Hashable) -> None:
        self._zones.append((pygame.Rect(rect), tag))

    def at(self, pos: tuple[int, int]) -> Hashable | None:
        for rect, tag in reversed(self._zones):
            if rect.collidepoint(pos):
                return tag
        return None

    def find(self, tag: Hashable) -> pygame.Rect | None:
        """The rectangle of the last zone with this tag (None if there is none)."""
        for rect, t in reversed(self._zones):
            if t == tag:
                return rect
        return None

    def __len__(self) -> int:
        return len(self._zones)


class FrameZones:
    """Click targets collected while drawing, which the *next* frame's events
    read: drawing happens after the events of the same frame."""

    def __init__(self) -> None:
        self._live = Zones()
        self._next = Zones()

    def add(self, rect: pygame.Rect, tag: Hashable) -> None:
        self._next.add(rect, tag)

    def at(self, pos: tuple[int, int]) -> Hashable | None:
        return self._live.at(pos)

    def swap(self) -> None:
        self._live, self._next = self._next, self._live
        self._next.clear()


# Every key hint drawn by chrome.key_hints lands here as a ("key", name) target,
# so clicking "Esc back" does what pressing Esc does.
HINTS = FrameZones()

KEY_PARTS = {
    "Left Right": ("Left", "Right"),
    "Up Down": ("Up", "Down"),
    "1 2": ("1", "2"),
    "[ ]": ("[", "]"),
}
KEY_ALIASES = {"Esc": "escape", "Enter": "return", "Del": "delete", "Shift": ""}


def key_event(name: str) -> pygame.event.Event | None:
    """The key press a clicked hint stands for, or None if it has no single key."""
    word = KEY_ALIASES.get(name, name.lower())
    if not word:
        return None
    try:
        code = pygame.key.key_code(word)
    except ValueError:
        return None
    char = name.lower() if len(name) == 1 else ""
    return pygame.event.Event(pygame.KEYDOWN, key=code, mod=0, unicode=char, scancode=0)


@dataclass
class Grain:
    x: float
    y: float
    vx: float
    vy: float
    age: float
    life: float
    size: int  # index into the sprite sizes
    color: int  # index into DUST_COLORS

    @property
    def alpha(self) -> float:
        """1 at birth, 0 at death, easing out so the tail fades softly."""
        t = min(1.0, self.age / self.life)
        return (1.0 - t) ** 1.6


class Dust:
    """Sparkles shed by something that moves."""

    def __init__(self, seed: int | None = None) -> None:
        self.grains: list[Grain] = []
        self._rng = random.Random(seed)
        self._owed = 0.0  # fractions of a grain carried to the next call

    def emit(self, x: float, y: float, count: int, spread: float = 1.0) -> None:
        r = self._rng
        for _ in range(count):
            if len(self.grains) >= MAX_DUST:
                self.grains.pop(0)
            angle = r.uniform(0, math.tau)
            speed = r.uniform(6, 46) * spread
            self.grains.append(
                Grain(
                    x + r.uniform(-3, 3),
                    y + r.uniform(-3, 3),
                    math.cos(angle) * speed,
                    math.sin(angle) * speed - r.uniform(0, 20),  # drifts up like glitter
                    0.0,
                    r.uniform(0.4, LIFE_S),
                    r.randrange(3),
                    r.randrange(len(DUST_COLORS)),
                )
            )

    def trail(self, x0: float, y0: float, x1: float, y1: float, dt: float, moving: bool) -> None:
        """Shed grains along the segment the cursor just travelled."""
        dist = math.hypot(x1 - x0, y1 - y0)
        self._owed += dist * SPAWN_PER_PX + (0.0 if moving else IDLE_SPAWN_PER_S * dt)
        n = int(self._owed)
        self._owed -= n
        r = self._rng
        for _ in range(min(n, 12)):
            t = r.random()
            self.emit(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, 1, 0.6)

    def burst(self, x: float, y: float, count: int = 16) -> None:
        self.emit(x, y, count, spread=3.2)

    def update(self, dt: float) -> None:
        for g in self.grains:
            g.age += dt
            g.x += g.vx * dt
            g.y += g.vy * dt
            g.vx *= 1.0 - min(1.0, 2.0 * dt)
            g.vy *= 1.0 - min(1.0, 2.0 * dt)
        self.grains = [g for g in self.grains if g.age < g.life]


class Pointer:
    """The drumstick cursor and its trail, drawn on top of every screen."""

    def __init__(self) -> None:
        self.dust = Dust()
        self._last_pos: tuple[int, int] | None = None
        self._last_time: float | None = None
        self._moved_at = -1e9
        self._was_down = False
        self._sprites: dict[tuple[int, int, int], pygame.Surface] = {}

    # -- state ---------------------------------------------------------------

    def alpha(self, now: float, idle_hide: bool) -> float:
        """How visible the cursor is: always 1 in menus; in play it fades
        out a while after the mouse stops."""
        if not idle_hide:
            return 1.0
        idle = now - self._moved_at
        if idle < HIDE_AFTER_S:
            return 1.0
        return max(0.0, 1.0 - (idle - HIDE_AFTER_S) / 0.6)

    def update(
        self, pos: tuple[int, int], down: bool, now: float, still: bool, active: bool = True
    ) -> None:
        """Advance the trail by one frame. `still` is reduce-motion: no dust."""
        dt = 0.0 if self._last_time is None else min(0.1, now - self._last_time)
        last = self._last_pos if self._last_pos is not None else pos
        moving = pos != last
        if moving:
            self._moved_at = now
        if not still and active:
            self.dust.trail(last[0], last[1], pos[0], pos[1], dt, moving)
            if down and not self._was_down:
                self.dust.burst(pos[0], pos[1])
        self.dust.update(dt)
        if still:
            self.dust.grains.clear()
        self._last_pos, self._last_time, self._was_down = pos, now, down

    # -- drawing -------------------------------------------------------------

    def _sprite(self, size: int, color: int, scale: float) -> pygame.Surface:
        key = (size, color, round(scale * 100))
        sprite = self._sprites.get(key)
        if sprite is None:
            side = max(6, round((10, 16, 24)[size] * scale))
            sprite = art.icon_surface("sparkle", side, side, DUST_COLORS[color]).copy()
            self._sprites[key] = sprite
        return sprite

    def draw(
        self,
        screen: pygame.Surface,
        pos: tuple[int, int],
        scale: float,
        now: float,
        down: bool,
        idle_hide: bool = False,
    ) -> None:
        """Draw the dust, then the drumstick with its tip at `pos`. It swings
        down while the button is held."""
        for g in self.dust.grains:
            sprite = self._sprite(g.size, g.color, scale)
            sprite.set_alpha(round(255 * g.alpha))
            screen.blit(sprite, sprite.get_rect(center=(round(g.x), round(g.y))))
        a = self.alpha(now, idle_hide)
        if a <= 0.0:
            return
        side = max(32, round(120 * scale))
        stick = art.stick_surface(side, STRIKE_DEG if down else REST_DEG)
        stick.set_alpha(round(255 * a))
        tip = [round(side * t / art.STICK_BOX) for t in art.STICK_TIP]
        screen.blit(stick, (pos[0] - tip[0], pos[1] - tip[1]))
        if down:
            ring = max(6, round(13 * scale))
            pygame.draw.circle(screen, (255, 230, 150), pos, ring, max(1, round(2 * scale)))


POINTER = Pointer()
