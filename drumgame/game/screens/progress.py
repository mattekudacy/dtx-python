"""Practice time over the last two weeks, and how each song has improved."""

from __future__ import annotations

import datetime
import time
from collections.abc import Callable
from pathlib import Path

import pygame

from drumgame.config import Config
from drumgame.game import art, chrome, pads, theme, ui
from drumgame.game.screens.base import Screen
from drumgame.progress import Progress, Song, spoken

DAYS = 14
ROW_H = 74
RECENT = 20  # runs drawn in a song's line


class ProgressScreen(Screen):
    pad_keys = pads.MENU_KEYS
    background_music = True

    def __init__(
        self,
        screen: pygame.Surface,
        config: Config,
        progress: Progress,
        title_of: Callable[[Path | None], str],
        today: datetime.date | None = None,
    ) -> None:
        self.progress = progress
        self.today = today or datetime.date.today()
        self._title_of = title_of
        self._titles: dict[Path | None, str] = {}
        self.selected, self._top = 0, 0
        self.quit_requested = False
        super().__init__(screen, config)

    def arrange(self) -> None:
        self.backdrop = theme.Backdrop(self.screen.get_size())

    def title(self, song: Song) -> str:
        if song.chart not in self._titles:  # a chart is read once, when first shown
            self._titles[song.chart] = self._title_of(song.chart)
        return self._titles[song.chart]

    def move(self, delta: int) -> None:
        moved = max(0, min(len(self.progress.songs) - 1, self.selected + delta))
        if moved != self.selected:
            self.selected = moved
            self.sounds.move()

    def run(self, max_seconds: float | None = None) -> None:
        clock = pygame.time.Clock()
        started = time.perf_counter()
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
                    if event.key in (pygame.K_ESCAPE, pygame.K_BACKSPACE, pygame.K_RETURN):
                        running = False
                        self.sounds.back()
                    elif event.key == pygame.K_UP:
                        self.move(-1)
                    elif event.key == pygame.K_DOWN:
                        self.move(1)
                elif event.type == pygame.MOUSEWHEEL and event.y:
                    self.move(-1 if event.y > 0 else 1)
                elif event.type == pygame.MOUSEBUTTONDOWN and (
                    event.button == 3 or (event.button == 1 and self.hover(event) == "back")
                ):
                    running = False
                    self.sounds.back()
            self.draw(wall)
            self.present()
            clock.tick(60)
            if max_seconds is not None and wall - started >= max_seconds:
                running = False

    def draw(self, now: float) -> None:
        screen, text, px = self.screen, self.text, self.px
        self.zones.clear()
        self.backdrop.draw(screen, 0.0 if self.config.reduce_motion else now)
        plate, content = chrome.screen_frame(screen, text, "PROGRESS", "Up Down choose    Esc back")
        self.zones.add(plate, "back")
        left = pygame.Rect(content.left, content.top, content.w * 2 // 5, content.h)
        right = pygame.Rect(left.right + px(16), content.top, 0, content.h)
        right.width = content.right - right.left
        self._draw_time(left)
        self._draw_songs(right)

    def _draw_time(self, rect: pygame.Rect) -> None:
        screen, text, px = self.screen, self.text, self.px
        art.plate(screen, rect, text.scale)
        x, y = rect.left + px(22), rect.top + px(20)
        week = self.today - datetime.timedelta(days=6)
        for word, seconds in (
            ("Today", self.progress.days.get(self.today, 0.0)),
            ("Last 7 days", self.progress.since(week)),
            ("All time", sum(self.progress.days.values())),
        ):
            chrome.label(screen, text, word, (x, y))
            text.draw(screen, spoken(seconds), ui.VALUE, (x, y + px(22)), ui.TEXT, display=True)
            y += px(78)
        chrome.label(screen, text, f"Minutes a day, last {DAYS} days", (x, y + px(6)))
        bars = pygame.Rect(x, y + px(50), rect.w - px(44), 0)
        bars.height = rect.bottom - px(46) - bars.top
        if bars.height < px(30):
            return
        days = [self.today - datetime.timedelta(days=i) for i in range(DAYS - 1, -1, -1)]
        minutes = [self.progress.days.get(d, 0.0) / 60 for d in days]
        peak = max(*minutes, 1.0)
        step = bars.w / DAYS
        for i, (day, value) in enumerate(zip(days, minutes, strict=True)):
            bar = pygame.Rect(bars.left + round(i * step), 0, max(1, round(step) - px(4)), 0)
            bar.height = max(px(3), round(bars.h * value / peak))
            bar.bottom = bars.bottom
            color = ui.TRACK if not value else art.GOLD if day == self.today else art.ORANGE
            pygame.draw.rect(screen, color, bar)
        text.draw(screen, f"{peak:.0f}", ui.CAPTION, (bars.right, bars.top - px(12)),
                  ui.TEXT_DIM, "midright")  # fmt: skip
        for day, at, anchor in (
            (days[0], bars.left, "midleft"),
            (days[-1], bars.right, "midright"),
        ):
            text.draw(screen, f"{day.day} {day:%b}", ui.CAPTION, (at, bars.bottom + px(20)),
                      ui.TEXT_DIM, anchor)  # fmt: skip

    def _draw_songs(self, rect: pygame.Rect) -> None:
        screen, text, px = self.screen, self.text, self.px
        songs = self.progress.songs
        if not songs:
            art.plate(screen, rect, text.scale)
            text.draw(screen, text.fit("Play a song and it shows up here.", ui.BODY, rect.w),
                      ui.BODY, rect.center, ui.TEXT, "center")  # fmt: skip
            return
        pitch = px(ROW_H + 8)
        shown = max(1, (rect.h + px(8)) // pitch)
        self._top = max(self.selected - shown + 1, min(self._top, self.selected))
        for i, song in enumerate(songs[self._top : self._top + shown], self._top):
            row = pygame.Rect(rect.left, rect.top + (i - self._top) * pitch, rect.w, px(ROW_H))
            self._draw_song(row, song, i == self.selected)

    def _draw_song(self, row: pygame.Rect, song: Song, chosen: bool) -> None:
        screen, text, px = self.screen, self.text, self.px
        art.card(screen, row, text.scale, chosen)
        line = pygame.Rect(0, row.top + px(14), px(130), row.h - px(28))
        line.right = row.right - px(150)
        x, room = row.left + px(18), line.left - row.left - px(34)
        name = text.fit(self.title(song), ui.BODY + 2, room, True)
        text.draw(screen, name, ui.BODY + 2, (x, row.top + px(24)), chrome.row_ink(chosen),
                  "midleft", display=True)  # fmt: skip
        plays = f"{song.runs} run{'' if song.runs == 1 else 's'}, {spoken(song.seconds)}"
        text.draw(screen, text.fit(plays, ui.CAPTION, room), ui.CAPTION, (x, row.top + px(52)),
                  chrome.row_ink(chosen, False), "midleft")  # fmt: skip
        values = song.accuracies[-RECENT:]
        right = row.right - px(18)
        if not values:
            text.draw(screen, "no full run", ui.CAPTION, (right, row.centery),
                      chrome.row_ink(chosen, False), "midright")  # fmt: skip
            return
        if len(values) > 1:
            low, high = min(values), max(values)
            span = max(high - low, 0.05)
            points = [
                (
                    line.left + line.w * i / (len(values) - 1),
                    line.bottom - line.h * (v - low) / span,
                )
                for i, v in enumerate(values)
            ]
            pygame.draw.lines(screen, art.ORANGE, False, points, max(2, px(3)))
        text.draw(screen, f"{values[-1] * 100:.1f}%", ui.BODY + 2, (right, row.top + px(24)),
                  chrome.row_ink(chosen), "midright", display=True)  # fmt: skip
        change = (values[-1] - song.accuracies[0]) * 100
        words = f"{change:+.1f} since first" if len(song.accuracies) > 1 else "first full run"
        text.draw(screen, words, ui.CAPTION, (right, row.top + px(52)),
                  chrome.row_ink(chosen, False), "midright")  # fmt: skip
