"""The settings screen: audio offset, scroll speed, layout, reduced motion and
the keyboard keys. Changes are written to saved.json when the screen closes."""

from __future__ import annotations

import time

import pygame

from drumgame.config import Config
from drumgame.game import theme, ui
from drumgame.game.screens.base import Screen
from drumgame.game.screens.hub import wrap
from drumgame.lanes import LANES
from drumgame.settings import Settings

MARGIN = 70
ROW_H = 58
ROW_GAP = 12
ROW_W = 760
SKEW = 20
ROWS = (
    "offset", "scroll", "layout", "motion", "diag",
    "music", "click", "hits", "hitmode", "menu", "keys",
)  # fmt: skip
VOLUME_ROWS = {
    "music": "music_volume",
    "click": "click_volume",
    "hits": "hit_volume",
    "menu": "menu_volume",
}
LABELS = {
    "offset": "Audio offset",
    "scroll": "Scroll speed",
    "layout": "Lane layout",
    "motion": "Reduce motion",
    "diag": "Diagnostics overlay",
    "music": "Music volume",
    "click": "Click volume",
    "hits": "Hit sound volume",
    "hitmode": "Hit sounds",
    "menu": "Menu sound volume",
    "keys": "Keyboard keys",
}
HELP = {
    "offset": "Positive judges and draws everything later. Calibrate measures this for you; "
    "nudge it here by ear. Hold Shift for steps of 10.",
    "scroll": "Seconds a note takes to fall to the hit line. Lower is faster. "
    "Hold Shift for bigger steps.",
    "layout": "Full shows all ten lanes. Compact folds them into six.",
    "motion": "On: no hit beams, and judgement text and pad targets stay still.",
    "diag": "Show the timing overlay (frame times, input delay, clock error) from the start "
    "of every song. F3 toggles it while playing either way.",
    "music": "How loud the backing song is, 0 to 100. Hold Shift for steps of 20.",
    "click": "How loud the metronome click and count-in are, 0 to 100.",
    "hits": "How loud the drum sounds are when you hit a key, 0 to 100.",
    "hitmode": "Keyboard: only keys make a sound, since an e-kit already makes its own. "
    "Always: pads too. Off: silence.",
    "menu": "How loud the small sounds are when you move around the menus. 0 is silent.",
    "keys": "Which keyboard key plays which lane, for playing without a kit. Enter to change.",
}


class SettingsScreen(Screen):
    def __init__(self, screen: pygame.Surface, config: Config) -> None:
        self.original = Settings.from_config(config)
        self.values = self.original.copy()
        self.row = 0
        self.keys_open = False  # editing the key map
        self.lane = 0
        self.capturing = False  # waiting for the key to bind
        self.quit_requested = False
        self._message = ""
        self._message_until = 0.0
        super().__init__(screen, config)

    def arrange(self) -> None:
        self.backdrop = theme.Backdrop(self.screen.get_size())

    # -- editing ------------------------------------------------------------

    def show_message(self, message: str, seconds: float = 4.0) -> None:
        self._message = message
        self._message_until = time.perf_counter() + seconds

    @property
    def changes(self) -> dict:
        return self.values.changes(self.original)

    def adjust(self, direction: int, big: bool = False) -> None:
        name = ROWS[self.row]
        self.sounds.move()
        if name == "offset":
            self.values.step_offset(direction, big)
        elif name == "scroll":
            self.values.step_scroll(direction, big)
        elif name == "layout":
            self.values.step_layout(direction)
        elif name == "motion":
            self.values.toggle_motion()
        elif name == "diag":
            self.values.toggle_diagnostics()
        elif name in VOLUME_ROWS:
            self.values.step_volume(VOLUME_ROWS[name], direction, big)
        elif name == "hitmode":
            self.values.step_hit_sounds(direction)

    def bind(self, key: int) -> None:
        """The key pressed while waiting for a lane's new key."""
        name = pygame.key.name(key)
        try:
            note = self.values.assign(LANES[self.lane], name)
        except ValueError as exc:
            self.show_message(f"Not that one: {exc}.")
            self.sounds.deny()
            return
        self.capturing = False
        self.sounds.select()
        self.show_message(f"{LANES[self.lane].replace('_', ' ')} is now {name}"
                          + (f" ({note}, now unbound)" if note else ""))  # fmt: skip

    def _keys_event(self, key: int) -> None:
        if self.capturing:
            if key == pygame.K_ESCAPE:
                self.capturing = False
                self.sounds.back()
            else:
                self.bind(key)
        elif key == pygame.K_ESCAPE:
            self.keys_open = False
            self.sounds.back()
        elif key == pygame.K_UP:
            self.lane = (self.lane - 1) % len(LANES)
            self.sounds.move()
        elif key == pygame.K_DOWN:
            self.lane = (self.lane + 1) % len(LANES)
            self.sounds.move()
        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self.capturing = True
            self.sounds.select()
        elif key in (pygame.K_BACKSPACE, pygame.K_DELETE):
            self.values.clear(LANES[self.lane])
            self.sounds.back()

    def run(self, max_seconds: float | None = None) -> dict:
        """Show the screen until the player leaves. Returns the sections to save
        (empty if nothing changed)."""
        clock = pygame.time.Clock()
        started = time.perf_counter()
        pygame.key.set_repeat(350, 45)
        try:
            running = True
            while running:
                wall = time.perf_counter()
                for event in pygame.event.get():
                    if event.type == pygame.QUIT:
                        self.quit_requested = True
                        running = False
                    elif self.system_event(event):
                        pass
                    elif event.type == pygame.KEYDOWN:
                        key = event.key
                        if self.keys_open:
                            self._keys_event(key)
                        elif key == pygame.K_ESCAPE:
                            running = False
                            self.sounds.back()
                        elif key == pygame.K_UP:
                            self.row = (self.row - 1) % len(ROWS)
                            self.sounds.move()
                        elif key == pygame.K_DOWN:
                            self.row = (self.row + 1) % len(ROWS)
                            self.sounds.move()
                        elif key in (pygame.K_LEFT, pygame.K_RIGHT):
                            self.adjust(
                                -1 if key == pygame.K_LEFT else 1,
                                bool(event.mod & pygame.KMOD_SHIFT),
                            )
                        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                            if ROWS[self.row] == "keys":
                                self.keys_open = True
                                self.sounds.select()
                            else:
                                self.adjust(1)
                self.draw(wall)
                pygame.display.flip()
                clock.tick(60)
                if max_seconds is not None and wall - started >= max_seconds:
                    running = False
        finally:
            pygame.key.set_repeat()
        return self.changes

    # -- drawing ------------------------------------------------------------

    def value_text(self, name: str) -> str:
        v = self.values
        return {
            "offset": f"{v.offset_ms:+d} ms",
            "scroll": f"{v.scroll_seconds:.1f} s",
            "layout": v.layout.title(),
            "motion": "On" if v.reduce_motion else "Off",
            "diag": "On" if v.diagnostics else "Off",
            "music": f"{v.music_volume}%",
            "click": f"{v.click_volume}%",
            "hits": f"{v.hit_volume}%",
            "hitmode": v.hit_sounds.title(),
            "menu": f"{v.menu_volume}%",
            "keys": f"{len(v.keyboard)} keys",
        }[name]

    def draw(self, now: float) -> None:
        screen, text, px = self.screen, self.text, self.px
        w, h = screen.get_size()
        self.backdrop.draw(screen, 0.0 if self.config.reduce_motion else now)
        x = px(MARGIN)
        title = "KEYBOARD KEYS" if self.keys_open else "SETTINGS"
        r = text.draw(screen, title, ui.VALUE, (x, px(44)), theme.TEXT_GLOW, display=True)
        pygame.draw.line(
            screen,
            theme.PINK,
            (r.left, r.bottom + px(6)),
            (r.left + px(240), r.bottom + px(6)),
            max(2, px(3)),
        )
        if self.keys_open:
            self._draw_keys(x, px(130), min(px(ROW_W), w - 2 * x))
            hint = "Up Down lane    Enter set key    Backspace unbind    Esc back"
            if self.capturing:
                hint = "Press the new key    Esc cancel"
        else:
            self._draw_rows(x, px(130), min(px(ROW_W), w - 2 * x), now)
            hint = "Up Down setting    Left Right change    Shift bigger steps    Esc save and back"
        text.draw(
            screen,
            text.fit(hint, ui.CAPTION, w - 2 * x),
            ui.CAPTION,
            (x, h - px(30)),
            ui.TEXT_DIM,
            "midleft",
        )
        if self._message and time.perf_counter() < self._message_until:
            text.draw(
                screen,
                text.fit(self._message, ui.BODY, w - 2 * x),
                ui.BODY,
                (x, h - px(62)),
                theme.YELLOW,
                "midleft",
            )

    def _draw_rows(self, x: int, y: int, width: int, now: float) -> None:
        screen, text, px = self.screen, self.text, self.px
        # Ten rows have to fit: shrink them (and their text) on a short window.
        room = screen.get_height() - y - px(150)
        step = min(px(ROW_H + ROW_GAP), room // len(ROWS))
        row_h = max(px(30), step - px(8))
        size = ui.BODY if row_h >= px(46) else ui.CAPTION + 2
        for i, name in enumerate(ROWS):
            chosen = i == self.row
            rect = pygame.Rect(x + (px(30) if chosen else 0), y, width - px(30), row_h)
            theme.neon_card(screen, rect, theme.CYAN if chosen else theme.PINK,
                            px(SKEW), 0.7 + 0.3 * theme.pulse(now) if chosen else 0.25)  # fmt: skip
            color = theme.TEXT_GLOW if chosen else ui.TEXT_DIM
            text.draw(
                screen,
                LABELS[name].upper(),
                size,
                (rect.left + px(SKEW + 22), rect.centery),
                color,
                "midleft",
                display=True,
            )
            value = self.value_text(name)
            arrows = name not in ("motion", "diag", "keys")
            vx = rect.right - px(SKEW + 24)
            shown = text.draw(
                screen,
                value,
                size,
                (vx - (px(26) if arrows else 0), rect.centery),
                theme.YELLOW if chosen else ui.TEXT,
                "midright",
                display=True,
            )
            if arrows and chosen:
                text.draw(
                    screen, ">", size, (vx, rect.centery), theme.CYAN, "midright", display=True
                )
                text.draw(
                    screen,
                    "<",
                    size,
                    (shown.left - px(14), rect.centery),
                    theme.CYAN,
                    "midright",
                    display=True,
                )
            y += step
        y += px(10)
        help_lines = HELP[ROWS[self.row]]
        for line in wrap(help_lines, text.font(ui.CAPTION + 2), width):
            text.draw(screen, line, ui.CAPTION + 2, (x, y), ui.TEXT_DIM)
            y += px(26)

    def _draw_keys(self, x: int, y: int, width: int) -> None:
        screen, text, px = self.screen, self.text, self.px
        top = y
        row_h = px(40)
        avail = screen.get_height() - top - px(90)
        step = min(row_h, avail // len(LANES))
        for i, lane in enumerate(LANES):
            chosen = i == self.lane
            rect = pygame.Rect(x, top + i * step, width, step - px(4))
            theme.skewed(
                screen, rect, px(12), theme.CARD, theme.CYAN if chosen else theme.CARD_EDGE, 225
            )
            label = lane.replace("_", " ").title()
            text.draw(
                screen,
                label,
                ui.CAPTION + 2,
                (rect.left + px(30), rect.centery),
                theme.TEXT_GLOW if chosen else ui.TEXT_DIM,
                "midleft",
            )
            if chosen and self.capturing:
                shown, color = "press a key...", theme.YELLOW
            else:
                keys = self.values.keys_for(lane)
                shown, color = (
                    (", ".join(keys) if keys else "not bound"),
                    ui.TEXT if keys else ui.TEXT_FAINT,
                )
            text.draw(
                screen,
                shown,
                ui.CAPTION + 2,
                (rect.right - px(30), rect.centery),
                color,
                "midright",
            )
