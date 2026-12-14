"""Pick a warm-up and its tempo."""

from __future__ import annotations

import time

import pygame

from drumgame.chart.warmups import EXERCISES, clamp_bpm
from drumgame.config import Config
from drumgame.game import theme, ui
from drumgame.game.screens.base import Screen
from drumgame.game.screens.hub import wrap

MARGIN = 70
ROW_H = 58
ROW_GAP = 10
ROW_W = 640
SKEW = 20


class WarmupScreen(Screen):
    def __init__(self, screen: pygame.Surface, config: Config) -> None:
        self.row = 0
        self.bpm = {e.name: e.bpm for e in EXERCISES}  # each remembers its tempo
        self.quit_requested = False
        super().__init__(screen, config)

    def arrange(self) -> None:
        self.backdrop = theme.Backdrop(self.screen.get_size())

    @property
    def exercise(self):
        return EXERCISES[self.row]

    def move(self, delta: int) -> None:
        self.row = (self.row + delta) % len(EXERCISES)
        self.sounds.move()

    def change_bpm(self, delta: int) -> None:
        name = self.exercise.name
        self.bpm[name] = clamp_bpm(self.bpm[name] + delta)
        self.sounds.move()

    def choice(self) -> tuple[str, int]:
        return self.exercise.name, self.bpm[self.exercise.name]

    def run(self, max_seconds: float | None = None) -> tuple[str, int] | None:
        """Show the list until one is chosen (name and tempo) or the player leaves."""
        clock = pygame.time.Clock()
        started = time.perf_counter()
        pygame.key.set_repeat(350, 45)
        result = None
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
                        step = 10 if event.mod & pygame.KMOD_SHIFT else 1
                        if key == pygame.K_ESCAPE:
                            running = False
                            self.sounds.back()
                        elif key == pygame.K_UP:
                            self.move(-1)
                        elif key == pygame.K_DOWN:
                            self.move(1)
                        elif key == pygame.K_LEFT:
                            self.change_bpm(-step)
                        elif key == pygame.K_RIGHT:
                            self.change_bpm(step)
                        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                            result = self.choice()
                            running = False
                            self.sounds.select()
                self.draw(wall)
                pygame.display.flip()
                clock.tick(60)
                if max_seconds is not None and wall - started >= max_seconds:
                    running = False
        finally:
            pygame.key.set_repeat()
        return result

    def draw(self, now: float) -> None:
        screen, text, px = self.screen, self.text, self.px
        w, h = screen.get_size()
        self.backdrop.draw(screen, 0.0 if self.config.reduce_motion else now)
        x = px(MARGIN)
        r = text.draw(screen, "WARM-UPS", ui.VALUE, (x, px(44)), theme.TEXT_GLOW, display=True)
        line_y = r.bottom + px(6)
        pygame.draw.line(
            screen, theme.PINK, (r.left, line_y), (r.left + px(240), line_y), max(2, px(3))
        )
        width = min(px(ROW_W), w - 2 * x)
        y = px(130)
        for i, ex in enumerate(EXERCISES):
            chosen = i == self.row
            rect = pygame.Rect(x + (px(30) if chosen else 0), y, width - px(30), px(ROW_H))
            theme.neon_card(screen, rect, theme.CYAN if chosen else theme.PINK, px(SKEW),
                            0.7 + 0.3 * theme.pulse(now) if chosen else 0.25)  # fmt: skip
            color = theme.TEXT_GLOW if chosen else ui.TEXT_DIM
            room = rect.width - px(2 * SKEW + 190)
            name = text.fit(ex.name.upper(), ui.BODY, room, True)
            text.draw(screen, name, ui.BODY, (rect.left + px(SKEW + 22), rect.centery),
                      color, "midleft", display=True)  # fmt: skip
            text.draw(screen, f"{self.bpm[ex.name]} BPM", ui.BODY,
                      (rect.right - px(SKEW + 24), rect.centery),
                      theme.YELLOW if chosen else ui.TEXT, "midright", display=True)  # fmt: skip
            y += px(ROW_H + ROW_GAP)
        y += px(8)
        for line in wrap(self.exercise.blurb, text.font(ui.CAPTION + 2), width):
            text.draw(screen, line, ui.CAPTION + 2, (x, y), ui.TEXT_DIM)
            y += px(26)
        hint = "Up Down exercise    Left Right tempo (Shift: 10)    Enter start    Esc back"
        text.draw(
            screen,
            text.fit(hint, ui.CAPTION, w - 2 * x),
            ui.CAPTION,
            (x, h - px(30)),
            ui.TEXT_DIM,
            "midleft",
        )
