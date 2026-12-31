"""After a warm-up set: go round again, faster if you like."""

from __future__ import annotations

import time

import pygame

from drumgame.chart.warmups import clamp_bpm
from drumgame.config import Config
from drumgame.game import art, chrome, pads, theme, ui
from drumgame.game.screens.base import Screen

STEP = 5  # how much faster the next round is offered


class RoundScreen(Screen):
    pad_keys = pads.MENU_KEYS
    background_music = True

    def __init__(self, screen: pygame.Surface, config: Config) -> None:
        self.number, self.played, self.accuracy = 1, 90, 0.0
        self.bpm = self.played + STEP  # for the next round
        self.quit_requested = False
        super().__init__(screen, config)

    def arrange(self) -> None:
        self.backdrop = theme.Backdrop(self.screen.get_size())

    def offer(self, number: int, played: int, accuracy: float) -> None:
        """Round `number` has just been played at `played` BPM."""
        self.number, self.played, self.accuracy = number, played, accuracy
        self.bpm = clamp_bpm(played + STEP)

    def change_bpm(self, delta: int) -> None:
        self.bpm = clamp_bpm(self.bpm + delta)
        self.sounds.move()

    def run(self, max_seconds: float | None = None) -> int | None:
        """Ask for the next round's tempo; None to stop."""
        clock = pygame.time.Clock()
        started = time.perf_counter()
        result = None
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
                    step = 10 if event.mod & pygame.KMOD_SHIFT else 1
                    if event.key == pygame.K_ESCAPE:
                        running = False
                        self.sounds.back()
                    elif event.key == pygame.K_LEFT:
                        self.change_bpm(-step)
                    elif event.key == pygame.K_RIGHT:
                        self.change_bpm(step)
                    elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                        result, running = self.bpm, False
                        self.sounds.select()
                elif event.type == pygame.MOUSEBUTTONDOWN and event.button in (1, 3):
                    tag = self.hover(event)
                    if event.button == 3 or tag in ("back", "stop"):
                        running = False
                        self.sounds.back()
                    elif tag == "go":
                        result, running = self.bpm, False
                        self.sounds.select()
                    elif tag in ("slower", "faster"):
                        self.change_bpm(-1 if tag == "slower" else 1)
            self.draw(wall)
            self.present()
            clock.tick(60)
            if max_seconds is not None and wall - started >= max_seconds:
                running = False
        return result

    def draw(self, now: float) -> None:
        screen, text, px = self.screen, self.text, self.px
        self.zones.clear()
        self.backdrop.draw(screen, 0.0 if self.config.reduce_motion else now)
        hint = "Left Right tempo    Shift 10 BPM    Enter next round    Esc stop"
        plate, content = chrome.screen_frame(screen, text, f"ROUND {self.number} DONE", hint)
        self.zones.add(plate, "back")
        panel = pygame.Rect(0, 0, min(px(620), content.width), min(px(330), content.height))
        panel.center = content.center
        art.plate(screen, panel, text.scale)
        x, h = panel.centerx, panel.height
        played = f"{self.accuracy * 100:.1f}% at {self.played} BPM"
        text.draw(screen, played, ui.BODY, (x, panel.top + h * 0.13), ui.TEXT, "center")
        chrome.label(screen, text, "Next round", (x, panel.top + round(h * 0.30)), anchor="center")
        number = text.draw(screen, f"{self.bpm} BPM", ui.SCORE, (x, panel.top + h * 0.50),
                           art.GOLD, "center", display=True)  # fmt: skip
        for tag, way in (("slower", -1), ("faster", 1)):
            tip = x + way * (number.width // 2 + px(44))
            d = px(14)
            pts = [(tip, number.centery), (tip - way * d, number.centery - d),
                   (tip - way * d, number.centery + d)]  # fmt: skip
            pygame.draw.polygon(screen, art.ORANGE, pts)
            hit = pygame.Rect(0, 0, px(56), px(56))
            hit.center = (tip - way * px(7), number.centery)
            self.zones.add(hit, tag)
        width = min(px(230), panel.width // 2 - px(24))
        for tag, color, key, word, left in (
            ("go", art.GREEN, "Enter", "GO", x - px(10) - width),
            ("stop", art.BLUE, "Esc", "STOP", x + px(10)),
        ):
            rect = pygame.Rect(left, panel.top + round(h * 0.74), width, px(52))
            chrome.button(screen, text, rect, color, key, word, lit=tag == "go")
            self.zones.add(rect, tag)
