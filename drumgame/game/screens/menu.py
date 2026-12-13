"""The song-select menu.

Up and down choose a song, left and right its difficulty, Enter plays, Esc
quits. Typing letters jumps to a title that starts with them. The song's
preview clip plays once you rest on it. The menu keeps its place between
songs, so `run()` can be called again after a song is played.
"""

from __future__ import annotations

import threading
import time
from typing import Any

import pygame

from drumgame.game import ui
from drumgame.game.audio import AudioEngine, build_program, load_music
from drumgame.game.display import current_surface, open_display
from drumgame.library import ChartEntry, SongEntry
from drumgame.scores import Scores

ROW_H = 68
MARGIN = 40
LIST_W = 560
PREVIEW_DELAY_S = 0.4  # rest on a song this long before its preview starts
PREVIEW_MAX_S = 45.0
TYPE_RESET_S = 1.0
BANNER_SIDE = 300
PAGE = 8


class MenuScreen:
    def __init__(
        self,
        screen: pygame.Surface,
        config,
        songs: list[SongEntry],
        scores: Scores,
        audio: AudioEngine | None = None,
        songs_dir: str = "",
    ) -> None:
        if not songs:
            raise ValueError("the menu needs at least one song")
        self.config = config
        self.songs = songs
        self.scores = scores
        self.audio = audio
        self.songs_dir = songs_dir
        self.selected = 0
        self.chart_index: dict[int, int] = {}  # the difficulty last chosen for each song
        self.fullscreen = bool(screen.get_flags() & pygame.FULLSCREEN)
        self._banners: dict = {}
        self._typed = ""
        self._typed_at = 0.0
        self._message = ""
        self._message_until = 0.0
        self.quit_requested = False  # the window was closed, not just Esc
        # preview: what is wanted, what has been started, what has been decoded
        self._preview_want: object = None
        self._preview_since = 0.0
        self._preview_gen = 0
        self._preview_started = False
        self._decoded: tuple[int, Any] | None = None
        self.set_screen(screen)

    # -- layout --------------------------------------------------------------

    def set_screen(self, screen: pygame.Surface) -> None:
        self.screen = screen
        w, h = screen.get_size()
        self.text = ui.Text(ui.fit_scale(w, h, self.config.ui_scale))
        px = self.text.px
        self.list_rect = pygame.Rect(px(MARGIN), px(MARGIN), px(LIST_W), h - px(2 * MARGIN + 36))
        self.detail_rect = pygame.Rect(
            self.list_rect.right + px(MARGIN), px(MARGIN),
            w - self.list_rect.right - px(2 * MARGIN), self.list_rect.height,
        )  # fmt: skip
        self._fitted: dict = {}

    def toggle_fullscreen(self) -> None:
        self.fullscreen = not self.fullscreen
        self.set_screen(open_display(self.config.width, self.config.height, self.fullscreen))

    # -- state ---------------------------------------------------------------

    @property
    def song(self) -> SongEntry:
        return self.songs[self.selected]

    @property
    def chart(self) -> int:
        return min(self.chart_index.get(self.selected, 0), len(self.song.charts) - 1)

    def move(self, delta: int) -> None:
        self.selected = max(0, min(len(self.songs) - 1, self.selected + delta))

    def choose_chart(self, delta: int) -> None:
        n = len(self.song.charts)
        self.chart_index[self.selected] = (self.chart + delta) % n

    def type_char(self, ch: str, now: float) -> None:
        """Jump to the first title starting with what was typed in the last second."""
        if not ch.isprintable() or ch.isspace():
            return
        self._typed = (self._typed if now - self._typed_at < TYPE_RESET_S else "") + ch.casefold()
        self._typed_at = now
        for i, s in enumerate(self.songs):
            if s.sort_key.startswith(self._typed):
                self.selected = i
                return

    def show_message(self, message: str, seconds: float = 6.0) -> None:
        """A line of warning text along the bottom, for a few seconds."""
        self._message = message
        self._message_until = time.perf_counter() + seconds

    def choice(self) -> tuple[SongEntry, ChartEntry]:
        return self.song, self.song.charts[self.chart]

    # -- running -------------------------------------------------------------

    def run(self, max_seconds: float | None = None) -> tuple[SongEntry, ChartEntry] | None:
        """Show the menu until a chart is chosen (returned) or the player quits (None)."""
        frame_clock = pygame.time.Clock()
        started = time.perf_counter()
        pygame.key.set_repeat(350, 45)  # holding up or down scrolls
        result = None
        try:
            running = True
            while running:
                wall = time.perf_counter()
                for event in pygame.event.get():
                    if event.type == pygame.QUIT:
                        self.quit_requested = True
                        running = False
                    elif event.type == pygame.VIDEORESIZE:
                        self.set_screen(current_surface())
                    elif event.type == pygame.KEYDOWN:
                        key = event.key
                        if key == pygame.K_ESCAPE:
                            running = False
                        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                            result = self.choice()
                            running = False
                        elif key == pygame.K_UP:
                            self.move(-1)
                        elif key == pygame.K_DOWN:
                            self.move(1)
                        elif key == pygame.K_PAGEUP:
                            self.move(-PAGE)
                        elif key == pygame.K_PAGEDOWN:
                            self.move(PAGE)
                        elif key == pygame.K_HOME:
                            self.selected = 0
                        elif key == pygame.K_END:
                            self.selected = len(self.songs) - 1
                        elif key == pygame.K_LEFT:
                            self.choose_chart(-1)
                        elif key == pygame.K_RIGHT:
                            self.choose_chart(1)
                        elif key == pygame.K_F11:
                            self.toggle_fullscreen()
                        else:
                            self.type_char(event.unicode or "", wall)
                self._update_preview(wall)
                self.draw()
                pygame.display.flip()
                frame_clock.tick(60)
                if max_seconds is not None and wall - started >= max_seconds:
                    running = False
        finally:
            pygame.key.set_repeat()  # off again: the game wants one hit per press
            self._stop_preview()
        return result

    # -- the preview clip ----------------------------------------------------

    def _stop_preview(self) -> None:
        self._preview_gen += 1  # anything still decoding is now stale
        self._preview_started = False
        self._decoded = None
        if self.audio is not None:
            self.audio.stop()

    def _update_preview(self, wall: float) -> None:
        if self.audio is None:
            return
        want = self.song.preview
        if want != self._preview_want:  # the selection moved: silence, and start waiting
            self._preview_want = want
            self._preview_since = wall
            self._stop_preview()
            return
        if want is None:
            return
        if self._decoded is not None and self._decoded[0] == self._preview_gen:
            pcm = self._decoded[1]
            self._decoded = None
            if pcm is not None and len(pcm):
                limit = int(PREVIEW_MAX_S * self.audio.sample_rate)
                self.audio.load(build_program(self.audio.sample_rate, 0.0, music=pcm[:limit]), 0.0)
                self.audio.play()
            return
        if not self._preview_started and wall - self._preview_since >= PREVIEW_DELAY_S:
            self._preview_started = True
            gen, rate = self._preview_gen, self.audio.sample_rate

            def work() -> None:
                try:
                    pcm = load_music(want, rate)
                except Exception:  # a clip that will not decode is just silent
                    pcm = None
                self._decoded = (gen, pcm)

            threading.Thread(target=work, daemon=True).start()
        elif self.audio.playing and self.audio.at_end:
            self.audio.play()  # loop the clip

    # -- drawing -------------------------------------------------------------

    def _banner(self, path, side: int) -> pygame.Surface | None:
        if path is None:
            return None
        if path not in self._banners:
            try:
                self._banners[path] = pygame.image.load(str(path)).convert_alpha()
            except (pygame.error, OSError):
                self._banners[path] = None
        src = self._banners[path]
        if src is None:
            return None
        key = (path, side)
        if key not in self._fitted:
            w, h = src.get_size()
            k = side / max(w, h)
            self._fitted[key] = pygame.transform.smoothscale(
                src, (max(1, round(w * k)), max(1, round(h * k)))
            )
        return self._fitted[key]

    def draw(self) -> None:
        screen, text, px = self.screen, self.text, self.text.px
        screen.fill(ui.BG)
        self._draw_list()
        self._draw_detail()
        w, h = screen.get_size()
        hints = "Up Down song    Left Right difficulty    Enter play    type to jump    Esc quit"
        text.draw(screen, text.fit(hints, ui.CAPTION, w - px(2 * MARGIN)), ui.CAPTION,
                  (px(MARGIN), h - px(MARGIN) - px(8)), ui.TEXT_DIM)  # fmt: skip
        if self._message and time.perf_counter() < self._message_until:
            text.draw(screen, text.fit(self._message, ui.BODY, w - px(2 * MARGIN)), ui.BODY,
                      (px(MARGIN), h - px(MARGIN) - px(44)), ui.WARN)  # fmt: skip

    def _draw_list(self) -> None:
        screen, text, px, r = self.screen, self.text, self.text.px, self.list_rect
        rows = max(1, r.height // px(ROW_H))
        first = max(0, min(self.selected - rows // 2, len(self.songs) - rows))
        for slot, i in enumerate(range(first, min(first + rows, len(self.songs)))):
            song = self.songs[i]
            row = pygame.Rect(r.left, r.top + slot * px(ROW_H), r.width, px(ROW_H - 6))
            current = i == self.selected
            if current:
                ui.panel(screen, row, px(8))
                pygame.draw.rect(
                    screen,
                    ui.ACCENT,
                    pygame.Rect(row.left, row.top + px(8), px(4), row.height - px(16)),
                )
            inner = row.width - px(36)
            title_color = ui.TEXT if current else ui.TEXT_DIM
            title = text.fit(song.title, ui.TITLE, inner)
            text.draw(screen, title, ui.TITLE, (row.left + px(20), row.top + px(6)), title_color)
            sub = song.artist or " "
            n = len(song.charts)
            if n > 1:
                sub = f"{sub}    {n} charts" if song.artist else f"{n} charts"
            text.draw(screen, text.fit(sub, ui.CAPTION, inner), ui.CAPTION,
                      (row.left + px(20), row.top + px(38)), ui.TEXT_FAINT)  # fmt: skip
        if len(self.songs) > rows:  # a thin scroll bar
            track = pygame.Rect(r.right + px(10), r.top, px(4), r.height)
            pygame.draw.rect(screen, ui.TRACK, track, border_radius=px(2))
            span = max(1, len(self.songs) - 1)
            thumb_h = max(px(24), track.height * rows // len(self.songs))
            y = track.top + (track.height - thumb_h) * self.selected // span
            pygame.draw.rect(screen, ui.TEXT_DIM, pygame.Rect(track.left, y, track.width, thumb_h),
                             border_radius=px(2))  # fmt: skip

    def _draw_detail(self) -> None:
        screen, text, px, r = self.screen, self.text, self.text.px, self.detail_rect
        song, y = self.song, r.top
        side = min(px(BANNER_SIDE), r.width, r.height // 2)
        banner = self._banner(song.banner, side)
        if banner is not None:
            screen.blit(banner, (r.left, y))
            y += banner.get_height() + px(20)
        text.draw(screen, text.fit(song.title, ui.VALUE, r.width), ui.VALUE, (r.left, y))
        y += px(54)
        info = "    ".join(p for p in (song.artist, f"{song.bpm:g} BPM" if song.bpm else "") if p)
        if info:
            text.draw(screen, text.fit(info, ui.BODY, r.width), ui.BODY, (r.left, y), ui.TEXT_DIM)
        y += px(48)

        # The difficulties, the chosen one lit.
        x = r.left
        for i, chart in enumerate(song.charts):
            chosen = i == self.chart
            label = text.fit(chart.label, ui.BODY, r.width)
            w = text.font(ui.BODY).size(label)[0] + px(28)
            if x + w > r.right and x > r.left:
                x, y = r.left, y + px(46)
            chip = pygame.Rect(x, y, w, px(38))
            pygame.draw.rect(screen, ui.ACCENT if chosen else ui.TRACK, chip, border_radius=px(8))
            text.draw(
                screen, label, ui.BODY, chip.center, ui.BG if chosen else ui.TEXT_DIM, "center"
            )
            x += w + px(10)
        y += px(62)

        best = self.scores.best(song.charts[self.chart].path)
        if best is None:
            text.draw(screen, "No score yet", ui.BODY, (r.left, y), ui.TEXT_FAINT)
        else:
            text.draw(screen, f"Best  {best.grade}", ui.TITLE, (r.left, y))
            detail = f"{best.accuracy * 100:.1f}%    {best.score} points    combo {best.max_combo}"
            text.draw(
                screen,
                text.fit(detail, ui.BODY, r.width),
                ui.BODY,
                (r.left, y + px(44)),
                ui.TEXT_DIM,
            )
        if len(self.songs) == 1 and self.songs_dir:
            note = f"Put charts in {self.songs_dir} to see them here."
            text.draw(screen, text.fit(note, ui.CAPTION, r.width), ui.CAPTION,
                      (r.left, r.bottom - px(8)), ui.TEXT_DIM, "bottomleft")  # fmt: skip
