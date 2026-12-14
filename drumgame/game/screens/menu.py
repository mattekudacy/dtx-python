"""The song list.

Up and down choose a song, left and right its difficulty, Enter plays. Typing
searches titles and artists; Tab changes the sort; Esc clears a search, then
goes back. The song's preview clip plays once you rest on it. The list keeps its
place between songs, so `run()` can be called again after a song is played.
"""

from __future__ import annotations

import threading
import time
from typing import Any

import pygame

from drumgame.config import Config
from drumgame.game import song_view, theme, ui
from drumgame.game.audio import AudioEngine, build_program, load_music
from drumgame.game.screens.base import Screen
from drumgame.library import ChartEntry, SongEntry
from drumgame.scores import Scores
from drumgame.songlist import filter_songs, next_sort, sort_songs, stars

MARGIN = 70
CARD_H = 72
CARD_PITCH = 64  # cards overlap a little, like a fanned stack
CARD_W = 700
SLIDE = 56  # how far the chosen card is pulled out of the stack
ART_SIDE = 300
ART_SKEW = 34
PREVIEW_DELAY_S = 0.4  # rest on a song this long before its preview starts
PREVIEW_MAX_S = 45.0
PAGE = 6
MAX_QUERY = 40


class MenuScreen(Screen):
    def __init__(
        self,
        screen: pygame.Surface,
        config: Config,
        songs: list[SongEntry],
        scores: Scores,
        audio: AudioEngine | None = None,
        songs_dir: str = "",
    ) -> None:
        if not songs:
            raise ValueError("the menu needs at least one song")
        self.library = list(songs)
        self.scores = scores
        self.audio = audio
        self.songs_dir = songs_dir
        self.query = ""
        self.sort_mode = "Title"
        self.songs: list[SongEntry] = []  # what is shown: searched, then sorted
        self.selected = 0
        self.chart_index: dict[SongEntry, int] = {}  # the difficulty last chosen per song
        self._images: dict = {}
        self._cache: dict = {}
        self._message = ""
        self._message_until = 0.0
        self.quit_requested = False  # the window was closed, not just Esc
        # preview: what is wanted, what has been started, what has been decoded
        self._preview_want: object = None
        self._preview_since = 0.0
        self._preview_gen = 0
        self._preview_started = False
        self._decoded: tuple[int, Any] | None = None
        self.refresh()
        self._focus = float(self.selected)  # eases toward `selected`, so the fan glides
        self._born: float | None = None  # when the list opened, for the slide-in
        self._last: float | None = None
        super().__init__(screen, config)

    def arrange(self) -> None:
        self.backdrop = theme.Backdrop(self.screen.get_size())
        self._cache = {}

    # -- state ---------------------------------------------------------------

    @property
    def song(self) -> SongEntry | None:
        return self.songs[self.selected] if self.songs else None

    @property
    def chart(self) -> int:
        song = self.song
        if song is None:
            return 0
        return min(self.chart_index.get(song, 0), len(song.charts) - 1)

    def best_score(self, song: SongEntry) -> int | None:
        scores = [b.score for c in song.charts if (b := self.scores.best(c.path)) is not None]
        return max(scores) if scores else None

    def refresh(self) -> None:
        """Search and sort again, keeping the chosen song if it is still shown."""
        keep = self.song
        shown = filter_songs(self.library, self.query)
        self.songs = sort_songs(shown, self.sort_mode, self.best_score)
        self.selected = self.songs.index(keep) if keep in self.songs else 0

    def move(self, delta: int) -> None:
        if self.songs:
            before = self.selected
            self.selected = max(0, min(len(self.songs) - 1, self.selected + delta))
            if self.selected != before:
                self.sounds.move()

    def choose_chart(self, delta: int) -> None:
        song = self.song
        if song is not None:
            self.chart_index[song] = (self.chart + delta) % len(song.charts)
            if len(song.charts) > 1:
                self.sounds.move()

    def type_char(self, ch: str) -> None:
        """Add a typed character to the search."""
        if (
            not ch.isprintable()
            or (ch.isspace() and not self.query)
            or len(self.query) >= MAX_QUERY
        ):
            return
        self.query += ch
        self.refresh()

    def backspace(self) -> None:
        if self.query:
            self.query = self.query[:-1]
            self.refresh()

    def clear_query(self) -> bool:
        """Drop the search. False if there was none."""
        if not self.query:
            return False
        self.query = ""
        self.refresh()
        return True

    def cycle_sort(self) -> None:
        self.sort_mode = next_sort(self.sort_mode)
        self.refresh()
        self.sounds.move()

    def show_message(self, message: str, seconds: float = 6.0) -> None:
        """A line of warning text along the bottom, for a few seconds."""
        self._message = message
        self._message_until = time.perf_counter() + seconds

    def choice(self) -> tuple[SongEntry, ChartEntry] | None:
        song = self.song
        return None if song is None else (song, song.charts[self.chart])

    # -- running -------------------------------------------------------------

    def run(self, max_seconds: float | None = None) -> tuple[SongEntry, ChartEntry] | None:
        """Show the list until a chart is chosen (returned) or the player leaves (None)."""
        frame_clock = pygame.time.Clock()
        started = time.perf_counter()
        self._born = None  # the cards slide in again each time the list is shown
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
                    elif self.system_event(event):
                        pass
                    elif event.type == pygame.KEYDOWN:
                        key = event.key
                        if key == pygame.K_ESCAPE:
                            running = self.clear_query()  # Esc clears a search first
                            self.sounds.back()
                        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                            result = self.choice()
                            running = result is None
                            if result is not None:
                                self.sounds.select()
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
                            self.selected = max(0, len(self.songs) - 1)
                        elif key == pygame.K_LEFT:
                            self.choose_chart(-1)
                        elif key == pygame.K_RIGHT:
                            self.choose_chart(1)
                        elif key == pygame.K_TAB:
                            self.cycle_sort()
                        elif key == pygame.K_BACKSPACE:
                            self.backspace()
                        else:
                            self.type_char(event.unicode or "")
                self._update_preview(wall)
                self.draw(wall)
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
        song = self.song
        want = song.preview if song else None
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

    # -- drawing

    # -- pictures ------------------------------------------------------------

    def _picture(self, path, side: int) -> pygame.Surface | None:
        """The picture at `path` scaled to fit a `side` square, or None."""
        if path is None:
            return None
        if path not in self._images:
            try:
                self._images[path] = pygame.image.load(str(path)).convert_alpha()
            except (pygame.error, OSError):
                self._images[path] = None
        src = self._images[path]
        if src is None:
            return None
        key = ("fit", path, side)
        if key not in self._cache:
            w, h = src.get_size()
            k = side / max(w, h)
            self._cache[key] = pygame.transform.smoothscale(
                src, (max(1, round(w * k)), max(1, round(h * k)))
            )
        return self._cache[key]

    def _art(self, song: SongEntry, side: int, skew: int) -> pygame.Surface:
        """The jacket picture sheared to fit the frame; a lettered tile if there is none."""
        key = ("art", song.banner, song.title if song.banner is None else "", side, skew)
        if key not in self._cache:
            tile = pygame.Surface((side, side), pygame.SRCALPHA)
            tile.fill((22, 12, 48))
            pic = self._picture(song.banner, side)
            if pic is not None:
                tile.blit(pic, pic.get_rect(center=tile.get_rect().center))
            else:
                initial = (song.title.strip()[:1] or "?").upper()
                self.text.draw(
                    tile, initial, ui.DISPLAY, tile.get_rect().center, theme.CARD_EDGE, "center",
                    display=True,
                )  # fmt: skip
            self._cache[key] = song_view.shear(tile, skew)
        return self._cache[key]

    # -- drawing -------------------------------------------------------------

    def draw(self, now: float) -> None:
        screen, text, px = self.screen, self.text, self.px
        w, h = screen.get_size()
        still = self.config.reduce_motion
        self.backdrop.draw(screen, 0.0 if still else now)
        if self._born is None:
            self._born = now
        dt = 0.0 if self._last is None else now - self._last
        self._last = now
        self._focus = (
            float(self.selected) if still else theme.approach(self._focus, self.selected, dt)
        )
        self._draw_header()
        self._draw_art(now)
        self._draw_best()
        right = w - px(MARGIN)
        left = max(px(MARGIN + ART_SIDE + ART_SKEW + 90), right - px(CARD_W))
        self._draw_controls(left, right, now)
        self._draw_cards(left, right, now)
        song = self.song
        if song is not None:
            start = pygame.Rect(0, 0, px(270), px(76))
            start.bottomright = (right - px(14), h - px(56))
            song_view.draw_start(screen, text, start, now)
        hints = (
            "Up Down song    Left Right difficulty    type to search    "
            "Tab sort    Enter play    Esc back"
        )
        text.draw(screen, text.fit(hints, ui.CAPTION, w - px(2 * MARGIN)), ui.CAPTION,
                  (px(MARGIN), h - px(30)), ui.TEXT_DIM, "midleft")  # fmt: skip
        if self._message and time.perf_counter() < self._message_until:
            text.draw(screen, text.fit(self._message, ui.BODY, w - px(2 * MARGIN)), ui.BODY,
                      (px(MARGIN), h - px(62)), theme.YELLOW, "midleft")  # fmt: skip

    def _draw_header(self) -> None:
        screen, text, px = self.screen, self.text, self.px
        x, y = px(MARGIN), px(44)
        pygame.draw.polygon(
            screen, theme.CYAN, [(x, y + px(20)), (x + px(26), y + px(2)), (x + px(26), y + px(38))]
        )
        r = text.draw(
            screen, "SONG SELECTION", ui.VALUE, (x + px(44), y), theme.TEXT_GLOW, display=True
        )
        pygame.draw.line(
            screen,
            theme.PINK,
            (r.left, r.bottom + px(6)),
            (r.left + px(240), r.bottom + px(6)),
            max(2, px(3)),
        )
        pygame.draw.line(
            screen,
            theme.CYAN,
            (r.left + px(250), r.bottom + px(6)),
            (r.left + px(290), r.bottom + px(6)),
            max(2, px(3)),
        )

    def _draw_art(self, now: float) -> None:
        screen, text, px = self.screen, self.text, self.px
        song = self.song
        side, skew = px(ART_SIDE), px(ART_SKEW)
        frame = pygame.Rect(px(MARGIN), px(132), side + skew, side)
        if song is None:
            theme.skewed(screen, frame, skew, theme.CARD, theme.CARD_EDGE, 200)
            return
        theme.glow(screen, frame, theme.CYAN, px(16), 0.5 + 0.2 * theme.pulse(now), skew)
        screen.blit(self._art(song, side, skew), frame.topleft)
        pygame.draw.polygon(screen, theme.CYAN, theme.skew_points(frame, skew), max(2, px(3)))
        ribbon = pygame.Rect(
            frame.left - px(10), frame.bottom - px(76), frame.width + px(46), px(96)
        )
        theme.skewed(screen, ribbon, px(22), (10, 4, 26), theme.PINK, 238, max(2, px(2)))
        room = ribbon.width - px(60)
        text.draw(
            screen,
            text.fit(song.title, ui.TITLE, room, True),
            ui.TITLE,
            (ribbon.left + px(34), ribbon.top + px(12)),
            theme.TEXT_GLOW,
            display=True,
        )
        info = "    ".join(p for p in (song.artist, f"{song.bpm:g} BPM" if song.bpm else "") if p)
        if info:
            text.draw(screen, text.fit(info, ui.CAPTION + 2, room), ui.CAPTION + 2,
                      (ribbon.left + px(34), ribbon.top + px(56)), ui.TEXT_DIM)  # fmt: skip

    def _draw_best(self) -> None:
        screen, text, px = self.screen, self.text, self.px
        song = self.song
        if song is None:
            return
        x = px(MARGIN)
        y = px(132) + px(ART_SIDE) + px(34)
        w = px(ART_SIDE + ART_SKEW) + px(40)
        text.draw(screen, "YOUR BEST", ui.CAPTION, (x, y), theme.CYAN, display=True)
        y += px(30)
        _h = screen.get_height()
        for i, chart in enumerate(song.charts):
            if y > _h - px(110):
                break
            best = self.scores.best(chart.path)
            chosen = i == self.chart
            color = song_view.diff_color(i)
            pygame.draw.rect(
                screen, color, pygame.Rect(x, y + px(5), px(5), px(18)), border_radius=px(2)
            )
            name_color = theme.TEXT_GLOW if chosen else ui.TEXT_DIM
            text.draw(
                screen,
                text.fit(chart.label, ui.CAPTION + 2, px(130)),
                ui.CAPTION + 2,
                (x + px(14), y),
                name_color,
            )
            if best is None:
                text.draw(
                    screen,
                    "no score yet",
                    ui.CAPTION,
                    (x + w, y + px(2)),
                    ui.TEXT_FAINT,
                    "topright",
                )
            else:
                text.draw(
                    screen,
                    best.grade,
                    ui.BODY,
                    (x + px(160), y - px(2)),
                    theme.YELLOW,
                    display=True,
                )
                text.tabular(
                    screen,
                    f"{best.accuracy * 100:.1f}%",
                    ui.CAPTION + 2,
                    (x + px(230), y),
                    ui.TEXT,
                    "right",
                )
                text.tabular(
                    screen, f"{best.score}", ui.CAPTION + 2, (x + w, y), ui.TEXT_DIM, "right"
                )
            y += px(30)

    def _draw_controls(self, left: int, right: int, now: float) -> None:
        screen, text, px = self.screen, self.text, self.px
        sort_w = px(230)
        search = pygame.Rect(left, px(48), right - left - sort_w - px(16), px(44))
        count = (
            f"{len(self.songs)} / {len(self.library)}"
            if self.query
            else f"{len(self.library)} songs"
        )
        song_view.draw_search(
            screen, text, search, self.query, "Type to search title or artist", count, now
        )
        song_view.draw_sort(
            screen, text, pygame.Rect(search.right + px(16), px(48), sort_w, px(44)), self.sort_mode
        )
        song = self.song
        if song is None:
            return
        x = left
        for i, chart in enumerate(song.charts):
            label = text.fit(chart.label.upper(), ui.CAPTION, px(150), True)
            tab_w = text.font(ui.CAPTION, True).size(label)[0] + px(52)
            if x + tab_w > right:
                break
            song_view.draw_tab(
                screen,
                text,
                pygame.Rect(x, px(116), tab_w, px(40)),
                label,
                song_view.diff_color(i),
                i == self.chart,
            )
            x += tab_w + px(6)

    def _draw_cards(self, left: int, right: int, now: float) -> None:
        screen, text, px = self.screen, self.text, self.px
        _w, h = screen.get_size()
        top, bottom = px(176), h - px(136)
        pitch = px(CARD_PITCH)
        if not self.songs:
            msg = f'No songs match "{self.query}"' if self.query else "No songs yet"
            text.draw(
                screen,
                msg,
                ui.TITLE,
                ((left + right) // 2, top + px(60)),
                ui.TEXT_DIM,
                "midtop",
                display=True,
            )
            if not self.query and self.songs_dir:
                note = f"Put charts in {self.songs_dir} to see them here."
                text.draw(
                    screen,
                    note,
                    ui.BODY,
                    ((left + right) // 2, top + px(110)),
                    ui.TEXT_FAINT,
                    "midtop",
                )
            return
        rows = max(1, (bottom - top - px(CARD_H - CARD_PITCH)) // pitch)
        first = max(0, min(self.selected - rows // 2, len(self.songs) - rows))
        last = min(first + rows, len(self.songs))
        order = sorted(range(first, last), key=lambda i: -abs(i - self.selected))  # chosen on top
        width = min(px(CARD_W), right - left)
        for i in order:
            song = self.songs[i]
            d = abs(i - self.selected)
            shift = round(px(SLIDE) * max(0.0, 1 - abs(i - self._focus) / 4.5))
            slide = (
                1.0
                if self.config.reduce_motion
                else theme.entrance(now, self._born or now, i - first, 0.04)
            )
            away = round(px(160) * (1 - slide))  # cards arrive from the right
            rect = pygame.Rect(
                right - width - shift + away, top + (i - first) * pitch, width, px(CARD_H)
            )
            chart_i = min(self.chart_index.get(song, 0), len(song.charts) - 1)
            chart = song.charts[chart_i]
            cleared = any(self.scores.best(c.path) is not None for c in song.charts)
            song_view.draw_card(
                screen, text, rect, title=song.title, artist=song.artist,
                thumb=self._picture(song.banner, px(CARD_H - 16)),
                diff_label=chart.label, diff_index=chart_i, stars_lit=stars(chart.level),
                cleared=cleared, lit=1.0 if i == self.selected else max(0.0, 1 - d / 3), now=now,
            )  # fmt: skip
        if len(self.songs) > rows:  # a thin neon scroll bar
            track = pygame.Rect(right + px(18), top, px(4), bottom - top)
            pygame.draw.rect(screen, theme.CARD_EDGE, track, border_radius=px(2))
            span = max(1, len(self.songs) - 1)
            thumb_h = max(px(26), track.height * rows // len(self.songs))
            y = track.top + (track.height - thumb_h) * self.selected // span
            pygame.draw.rect(
                screen,
                theme.CYAN,
                pygame.Rect(track.left, y, track.width, thumb_h),
                border_radius=px(2),
            )
