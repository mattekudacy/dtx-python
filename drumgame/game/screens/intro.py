"""The screen between choosing a song and playing it: the jacket, the title,
the difficulty and your best, then a fade into the game."""

from __future__ import annotations

import time
from collections.abc import Callable

import pygame

from drumgame.config import Config
from drumgame.game import art, chrome, song_view, theme, ui
from drumgame.game.screens.base import Screen
from drumgame.library import ChartEntry, SongEntry
from drumgame.scores import Best
from drumgame.songlist import stars

SHOW_S = 3.0  # how long it stays before moving on by itself
FADE_S = 0.35  # the fade to black at the end
CARD_W = 1080
CARD_H = 500


def progress(elapsed: float) -> float:
    """How far through the wait, 0 to 1."""
    return max(0.0, min(1.0, elapsed / SHOW_S))


def fade_alpha(elapsed: float) -> int:
    """How black the screen is (0 to 255): clear until the last FADE_S of the wait."""
    t = (elapsed - (SHOW_S - FADE_S)) / FADE_S
    return round(255 * max(0.0, min(1.0, t)))


class SongIntroScreen(Screen):
    def __init__(
        self,
        screen: pygame.Surface,
        config: Config,
        song: SongEntry,
        chart: ChartEntry,
        chart_index: int,
        best: Best | None,
        cover: Callable[[tuple[int, int]], pygame.Surface] | None = None,
        mode: str = "",
    ) -> None:
        self.song = song
        self.chart = chart
        self.chart_index = chart_index
        self.best = best
        self.cover = cover
        self.mode = mode  # "PRACTICE", "SPEED TRAINER" ... or ""
        self.quit_requested = False
        self._started = 0.0
        super().__init__(screen, config)

    def arrange(self) -> None:
        self.backdrop = theme.Backdrop(self.screen.get_size(), dim=0.35)

    # -- running -------------------------------------------------------------

    def run(self, max_seconds: float | None = None) -> bool:
        """Show the screen. True to go on and play (it ran out, or Enter or a click),
        False to go back to the song list (Esc, Backspace, right click)."""
        clock = pygame.time.Clock()
        wall0 = self._started = time.perf_counter()
        skip_at: float | None = None  # set when the player asks to go now
        self.sounds.select()
        while True:
            now = time.perf_counter()
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    self.quit_requested = True
                    return False
                if self.system_event(event):
                    continue
                if event.type == pygame.KEYDOWN:
                    if event.key in (pygame.K_ESCAPE, pygame.K_BACKSPACE):
                        self.sounds.back()
                        return False
                    if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                        skip_at = skip_at or now
                elif event.type == pygame.MOUSEBUTTONDOWN:
                    if event.button == 3:
                        self.sounds.back()
                        return False
                    if event.button == 1:
                        skip_at = skip_at or now
            elapsed = now - wall0
            if skip_at is not None:  # asked to go: finish the fade quickly
                elapsed = max(elapsed, SHOW_S - FADE_S + (now - skip_at) * 3)
            self.draw(now, elapsed)
            self.present()
            clock.tick(60)
            if elapsed >= SHOW_S or (max_seconds is not None and now - wall0 >= max_seconds):
                return True

    # -- drawing -------------------------------------------------------------

    def draw(self, now: float, elapsed: float | None = None) -> None:
        elapsed = now - self._started if elapsed is None else elapsed
        screen, text, px = self.screen, self.text, self.px
        w, h = screen.get_size()
        still = self.config.reduce_motion
        self.backdrop.draw(screen, 0.0 if still else now)
        lift = 0.0 if still else 1.0 - theme.entrance(self._started + elapsed, self._started, 0)
        card = pygame.Rect(0, 0, min(px(CARD_W), w - px(60)), min(px(CARD_H), h - px(170)))
        card.center = (w // 2, h // 2 - px(24) + round(px(70) * lift))
        inner = art.panel(screen, card, text.scale, accent=art.GOLD)

        pad = px(26)
        side = min(inner.h - 2 * pad, inner.w * 2 // 5)
        jacket = pygame.Rect(inner.left + pad, inner.top + pad, side, side)
        self._draw_jacket(jacket)

        x = jacket.right + px(34)
        room = inner.right - pad - x
        chrome.label(
            screen, text, f"UP NEXT   {self.mode}".strip(), (x, inner.top + pad), (255, 206, 90)
        )
        size = ui.VALUE + 10  # the biggest that fits on one line, down to a floor
        while size > ui.TITLE and text.width(self.song.title, size, True) > room:
            size -= 4
        title = text.fit(self.song.title, size, room, True)
        r = ui.fancy(text, screen, title, size, (x, inner.top + pad + px(32)))
        y = r.bottom + px(6)
        info = "    ".join(
            p for p in (self.song.artist, f"{self.song.bpm:g} BPM" if self.song.bpm else "") if p
        )
        if info:
            text.draw(screen, text.fit(info, ui.BODY, room), ui.BODY, (x, y), ui.TEXT)
            y += text.font(ui.BODY).get_linesize() + px(14)
        self._draw_difficulty(pygame.Rect(x, y, room, px(62)))
        self._draw_best(pygame.Rect(x, jacket.bottom - px(132), room, px(132)))

        self._draw_bar(card.bottom + px(34), w, elapsed)
        shade = fade_alpha(elapsed)
        if shade:
            veil = pygame.Surface((w, h))
            veil.set_alpha(shade)
            screen.blit(veil, (0, 0))

    def _draw_jacket(self, rect: pygame.Rect) -> None:
        screen, text, px = self.screen, self.text, self.px
        art.glow_frame(screen, rect.inflate(px(10), px(10)), art.GOLD, text.scale)
        if self.cover is not None:
            screen.blit(self.cover(rect.size), rect)
        else:
            screen.fill((18, 22, 52), rect)
        pygame.draw.rect(screen, (214, 220, 232), rect, max(2, px(3)))

    def _draw_difficulty(self, area: pygame.Rect) -> None:
        screen, text, px = self.screen, self.text, self.px
        chart = self.chart
        tab = pygame.Rect(area.left, area.top, min(px(190), area.w // 2), px(62))
        color = song_view.diff_color(self.chart_index, chart.label)
        song_view.draw_tab(screen, text, tab, chart.label, color, True, chart.level)
        lit = stars(chart.level)
        if lit is not None:
            song_view.draw_stars(screen, area.right, tab.centery, px(11), lit)

    def _draw_best(self, area: pygame.Rect) -> None:
        screen, text, px = self.screen, self.text, self.px
        art.plate(screen, area, text.scale, cut=12)
        best = self.best
        d = min(area.h - px(24), px(100))
        center = (area.left + d // 2 + px(18), area.centery)
        song_view.draw_medal(screen, text, center, d, best.grade if best else "-")
        x = area.left + d + px(44)
        chrome.label(screen, text, "YOUR BEST", (x, area.top + px(14)), (255, 206, 90))
        if best is None:
            text.draw(screen, "No score yet. Set the first one!", ui.BODY,
                      (x, area.top + px(54)), ui.TEXT_DIM)  # fmt: skip
            return
        rows = (("SCORE", f"{best.score:,}"), ("ACCURACY", f"{best.accuracy * 100:.1f}%"),
                ("MAX COMBO", str(best.max_combo)))  # fmt: skip
        y = area.top + px(40)
        for name, value in rows:
            text.draw(screen, name, ui.CAPTION, (x, y), ui.TEXT_DIM)
            text.tabular(screen, value, ui.CAPTION + 2, (area.right - px(24), y - px(1)),
                         ui.TEXT, "right")  # fmt: skip
            y += px(28)

    def _draw_bar(self, y: int, w: int, elapsed: float) -> None:
        screen, text, px = self.screen, self.text, self.px
        bar = pygame.Rect(0, y, min(px(CARD_W), w - px(60)), px(22))
        bar.centerx = w // 2
        pygame.draw.rect(screen, (14, 18, 40), bar, border_radius=px(11))
        fill = bar.inflate(-px(6), -px(6))
        fill.w = max(px(16), round(fill.w * progress(elapsed)))
        pygame.draw.rect(screen, (255, 196, 60), fill, border_radius=px(8))
        pygame.draw.rect(screen, (200, 206, 222), bar, max(1, px(2)), border_radius=px(11))
        text.draw(screen, "GET READY", ui.CAPTION, (bar.left, bar.top - px(10)), ui.TEXT,
                  "bottomleft", display=True)  # fmt: skip
        chrome.key_hints(screen, text, "Enter start now    Esc back", (bar.right, bar.top - px(24)),
                         bar.w // 2, "right", ui.TEXT)  # fmt: skip
