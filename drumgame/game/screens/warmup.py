"""Pick a warm-up and its tempo."""

from __future__ import annotations

import time

import pygame

from drumgame.chart.warmups import EXERCISES, GROUPS, clamp_bpm
from drumgame.config import Config
from drumgame.game import art, chrome, theme, ui
from drumgame.game.screens.base import Screen
from drumgame.game.screens.hub import wrap

ROW_H = 56
ROW_GAP = 8
ROW_W = 640
TAB_H = 40
SLIDE = 18  # how far the chosen row moves in


class WarmupScreen(Screen):
    background_music = True

    def __init__(self, screen: pygame.Surface, config: Config) -> None:
        self.group = 0
        self.row = 0
        self.bpm = {e.name: e.bpm for e in EXERCISES}  # each remembers its tempo
        self.quit_requested = False
        super().__init__(screen, config)

    def arrange(self) -> None:
        self.backdrop = theme.Backdrop(self.screen.get_size())

    @property
    def listed(self):
        """The exercises of the group on screen."""
        return [e for e in EXERCISES if e.group == GROUPS[self.group]]

    @property
    def exercise(self):
        return self.listed[self.row]

    def show_group(self, group: int) -> None:
        self.group, self.row = group % len(GROUPS), 0
        self.sounds.move()

    def move(self, delta: int) -> None:
        self.row = (self.row + delta) % len(self.listed)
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
                        elif key == pygame.K_TAB:
                            self.show_group(
                                self.group + (-1 if event.mod & pygame.KMOD_SHIFT else 1)
                            )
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
                    elif event.type == pygame.MOUSEMOTION:
                        tag = self.hover(event)
                        if isinstance(tag, tuple) and tag[0] == "row" and tag[1] != self.row:
                            self.row = tag[1]
                            self.sounds.move()
                    elif event.type == pygame.MOUSEWHEEL and event.y:
                        self.move(-1 if event.y > 0 else 1)
                    elif event.type == pygame.MOUSEBUTTONDOWN and event.button in (1, 3):
                        tag = self.hover(event)
                        if event.button == 3 or tag == "back":
                            running = False
                            self.sounds.back()
                        elif isinstance(tag, tuple):
                            kind, i = tag
                            if kind == "group":
                                self.show_group(i)
                            elif kind in ("dec", "inc"):
                                self.row = i
                                self.change_bpm(-1 if kind == "dec" else 1)
                            elif i != self.row:
                                self.row = i
                                self.sounds.move()
                            else:  # a click on the chosen exercise starts it
                                result = self.choice()
                                running = False
                                self.sounds.select()
                self.draw(wall)
                self.present()
                clock.tick(60)
                if max_seconds is not None and wall - started >= max_seconds:
                    running = False
        finally:
            pygame.key.set_repeat()
        return result

    def _draw_tabs(self, room: pygame.Rect) -> None:
        screen, text, px = self.screen, self.text, self.px
        width = room.width // len(GROUPS)
        for i, name in enumerate(GROUPS):
            rect = pygame.Rect(room.left + i * width, room.top, width - px(4), room.height)
            chosen = i == self.group
            art.button(screen, rect, art.ORANGE if chosen else art.BLUE, text.scale, chosen, 12)
            words = text.fit(name.upper(), ui.CAPTION, rect.width - px(16), True)
            text.draw(screen, words, ui.CAPTION, rect.center, ui.TEXT, "center", display=True)
            self.zones.add(rect, ("group", i))

    def draw(self, now: float) -> None:
        screen, text, px = self.screen, self.text, self.px
        self.zones.clear()
        self.backdrop.draw(screen, 0.0 if self.config.reduce_motion else now)
        hint = (
            "Tab group    Up Down exercise    Left Right tempo    Shift 10 BPM    "
            "Enter start    Esc back"
        )
        plate, content = chrome.screen_frame(screen, text, "WARM-UPS", hint)
        self.zones.add(plate, "back")
        list_w = min(px(ROW_W), content.width)
        side = content.width - list_w - px(24)
        if side < px(300):
            list_w, side = content.width, 0
        listed = self.listed
        rows = max(len(listed), 7)  # so rows keep their size from group to group
        help_h = 0 if side else px(84)
        self._draw_tabs(pygame.Rect(content.left, content.top, list_w, px(TAB_H)))
        top = content.top + px(TAB_H + ROW_GAP)
        step = min(px(ROW_H + ROW_GAP), (content.bottom - top - help_h) // rows)
        row_h = max(px(22), step - px(8))
        size = ui.BODY if row_h >= px(40) else ui.CAPTION + 2
        y = top
        for i, ex in enumerate(listed):
            chosen = i == self.row
            rect = pygame.Rect(content.left + (px(SLIDE) if chosen else 0), y, list_w - px(SLIDE),
                               row_h)  # fmt: skip
            x = chrome.list_row(screen, text, rect, chosen, art.GREEN)
            self.zones.add(rect, ("row", i))
            bpm = text.draw(
                screen,
                f"{self.bpm[ex.name]} BPM",
                size,
                (rect.right - px(40), rect.centery),
                chrome.row_ink(chosen, strong=False),
                "midright",
                display=True,
            )
            if chosen:  # arrows to change the tempo with the mouse
                for tip, way, kind in (
                    (bpm.right + px(10), 1, "inc"),
                    (bpm.left - px(10), -1, "dec"),
                ):
                    d = px(7)
                    pts = [(tip, rect.centery), (tip - way * d, rect.centery - d),
                           (tip - way * d, rect.centery + d)]  # fmt: skip
                    pygame.draw.polygon(screen, art.ORANGE, pts)
                    hit = pygame.Rect(0, 0, px(34), rect.h)
                    hit.center = (tip - way * px(5), rect.centery)
                    self.zones.add(hit, (kind, i))
            name = text.fit(ex.name.upper(), size, bpm.left - x - px(40), True)
            text.draw(
                screen,
                name,
                size,
                (x, rect.centery),
                chrome.row_ink(chosen),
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
            art.plate(screen, pygame.Rect(content.left, y - px(4), list_w, px(84)), text.scale)
            for line in wrap(self.exercise.blurb, text.font(ui.CAPTION + 2), list_w - px(24))[:3]:
                text.draw(screen, line, ui.CAPTION + 2, (content.left + px(12), y), ui.TEXT)
                y += px(26)
