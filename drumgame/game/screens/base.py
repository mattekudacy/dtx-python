"""What every screen shares: the surface, the UI scale, and fullscreen."""

from __future__ import annotations

import contextlib
import time

import pygame

from drumgame import saved
from drumgame.config import Config
from drumgame.game import chrome, menu_music, pads, pointer, ui
from drumgame.game.display import current_surface, open_display
from drumgame.game.ui_sounds import SILENT, UiSounds


class Screen:
    """Subclasses put everything size-dependent in `arrange`, which runs at
    construction and again whenever the window changes size."""

    background_music = False  # menus set this: the menu track plays behind them
    pad_keys: dict[str, str] | None = None  # which pads work it; see game/pads.py

    def __init__(self, screen: pygame.Surface, config: Config) -> None:
        self.config = config
        self.sounds: UiSounds = SILENT  # menu sounds; the session swaps in the real ones
        self.zones = pointer.Zones()  # what the mouse can click; filled while drawing
        self.fullscreen = bool(screen.get_flags() & pygame.FULLSCREEN)
        self.set_screen(screen)

    def set_screen(self, screen: pygame.Surface) -> None:
        self.screen = screen
        pygame.mouse.set_visible(False)  # the drumsticks are the cursor
        w, h = screen.get_size()
        self.text = ui.Text(ui.fit_scale(w, h, self.config.ui_scale))
        self.px = self.text.px
        self.arrange()

    def arrange(self) -> None:
        pass

    def toggle_fullscreen(self) -> None:
        self.fullscreen = not self.fullscreen
        self.set_screen(open_display(self.config.width, self.config.height, self.fullscreen))

    def system_event(self, event: pygame.event.Event) -> bool:
        """Handle window resizes and F11. Returns True if the event was used."""
        if event.type == pygame.VIDEORESIZE:
            self.set_screen(current_surface())
            return True
        if event.type == pygame.KEYDOWN and event.key == pygame.K_F11:
            self.toggle_fullscreen()
            return True
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            tag = pointer.HINTS.at(event.pos)
            if isinstance(tag, tuple) and tag[0] == "key":
                press = pointer.key_event(tag[1])
                if press is not None:
                    pygame.event.post(press)  # a clicked hint is the key it shows
                    return True
        if event.type == pygame.KEYDOWN and event.key == pygame.K_F1:
            self.toggle_hints()
            return True
        return False

    def toggle_hints(self) -> None:
        """F1: hide the key hints, or bring them back. Remembered between runs."""
        chrome.set_hints(not chrome.hints_visible())
        with contextlib.suppress(OSError):
            saved.save_section("video", {"hints": chrome.hints_visible()})

    # -- the mouse -----------------------------------------------------------

    def present(self, idle_hide: bool = False) -> None:
        """Draw the drumstick cursor over the finished frame and show it.
        `idle_hide` lets the cursor fade out when the mouse is still (in play)."""
        now = time.perf_counter()
        here = pygame.mouse.get_pos()
        down = bool(pygame.mouse.get_pressed()[0])
        over = pygame.mouse.get_focused()
        still = self.config.reduce_motion
        pointer.POINTER.update(here, down, now, still, over)
        if over:
            pointer.POINTER.draw(self.screen, here, self.text.scale, now, down, idle_hide)
        pointer.HINTS.swap()
        pads.PADS.tick(self, self.pad_keys, now)
        if self.background_music:
            menu_music.MUSIC.tick(now)
        pygame.display.flip()

    def hover(self, event: pygame.event.Event) -> object | None:
        """The click target under a mouse event, if any."""
        return self.zones.at(event.pos) if hasattr(event, "pos") else None

    def draw_lines(
        self, lines: list[tuple[str, int, ui.Color]], x: int, y: int, width: int, gap: int = 8
    ) -> int:
        """Draw left-aligned lines of (text, size, colour) downwards from y,
        each shortened to fit `width`. Returns the y below the last line."""
        for line, size, color in lines:
            self.text.draw(self.screen, self.text.fit(line, size, width), size, (x, y), color)
            y += self.text.font(size).get_linesize() + self.px(gap)
        return y
