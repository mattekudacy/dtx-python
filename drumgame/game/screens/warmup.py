"""Pick a warm-up and its tempo."""

from __future__ import annotations

import time

import pygame

from drumgame.chart.warmups import EXERCISES, clamp_bpm
from drumgame.config import Config
from drumgame.game import art, chrome, theme, ui
from drumgame.game.screens.base import Screen
from drumgame.game.screens.hub import wrap

ROW_H = 56
ROW_GAP = 8
ROW_W = 640
SLIDE = 18  # how far the chosen row moves in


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
        self.backdrop.draw(screen, 0.0 if self.config.reduce_motion else now)
        hint = "Up Down exercise    Left Right tempo    Shift 10 BPM    Enter start    Esc back"
        _plate, content = chrome.screen_frame(screen, text, "WARM-UPS", hint)
        list_w = min(px(ROW_W), content.width)
        side = content.width - list_w - px(24)
        if side < px(300):
            list_w, side = content.width, 0
        rows = len(EXERCISES)
        help_h = 0 if side else px(84)
        step = min(px(ROW_H + ROW_GAP), (content.height - help_h) // rows)
        row_h = max(px(28), step - px(8))
        size = ui.BODY if row_h >= px(40) else ui.CAPTION + 2
        y = content.top
        for i, ex in enumerate(EXERCISES):
            chosen = i == self.row
            rect = pygame.Rect(content.left + (px(SLIDE) if chosen else 0), y, list_w - px(SLIDE),
                               row_h)  # fmt: skip
            x = chrome.list_row(screen, text, rect, chosen, art.GREEN)
            bpm = text.draw(
                screen,
                f"{self.bpm[ex.name]} BPM",
                size,
                (rect.right - px(22), rect.centery),
                theme.GOLD if chosen else ui.TEXT,
                "midright",
                display=True,
            )
            name = text.fit(ex.name.upper(), size, bpm.left - x - px(16), True)
            text.draw(
                screen,
                name,
                size,
                (x, rect.centery),
                ui.TEXT if chosen else ui.TEXT_DIM,
                "midleft",
                display=True,
            )
            y += step
        if side:
            room = pygame.Rect(content.right - side, content.top, side, content.height)
            chrome.help_panel(screen, text, room, self.exercise.name.upper(), self.exercise.blurb,
                              art.GREEN)  # fmt: skip
        else:
            y += px(8)
            for line in wrap(self.exercise.blurb, text.font(ui.CAPTION + 2), list_w)[:3]:
                text.draw(screen, line, ui.CAPTION + 2, (content.left, y), ui.TEXT)
                y += px(26)
