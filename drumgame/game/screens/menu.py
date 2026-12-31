"""The song list.

Up and down choose a song, left and right its difficulty, Enter plays. Typing
searches titles and artists; Tab changes the sort; Esc clears a search, then
goes back. The song's preview clip plays once you rest on it. The list keeps its
place between songs, so `run()` can be called again after a song is played.
"""

from __future__ import annotations

import math
import threading
import time
from typing import Any

import pygame

from drumgame.config import Config
from drumgame.favourites import Favourites
from drumgame.game import art, chrome, menu_music, pads, song_view, theme, ui
from drumgame.game.audio import AudioEngine, build_program, load_music
from drumgame.game.screens.base import Screen
from drumgame.library import ChartEntry, SongEntry
from drumgame.scores import Scores
from drumgame.songlist import SORT_MODES, filter_songs, next_sort, sort_songs

MARGIN = 40
STATUS_H = 52
TOP = 108  # below the title and the sort tabs
CARD_H = 56
CARD_PITCH = 66
LIST_W = 610
SLIDE = 26  # how far the chosen card is pulled out of the list
JACKET = 330  # the jacket's side
DIFF_H = 46  # a row of the difficulty stack
DIFF_PITCH = 56
PREVIEW_DELAY_S = 0.5  # rest on a song this long before its preview starts
PREVIEW_MAX_S = 45.0
PAGE = 6
MAX_QUERY = 40


class MenuScreen(Screen):
    pad_keys = pads.SONG_KEYS
    background_music = True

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
        self.favourites = Favourites()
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
        self._preview_failed: object = None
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
        self.backdrop = theme.Backdrop(self.screen.get_size(), stage=(0.15, 0.36))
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
        self.songs = sort_songs(shown, self.sort_mode, self.best_score, self.is_favourite)
        self.selected = self.songs.index(keep) if keep in self.songs else 0

    def is_favourite(self, song: SongEntry) -> bool:
        return self.favourites.has(song.charts[0].path)

    def toggle_favourite(self) -> None:
        song = self.song
        if song is not None:
            self.favourites.toggle(song.charts[0].path)
            self.refresh()  # sorted by favourite, it moves; the choice goes with it
            self.sounds.select()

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
                self.sounds.difficulty(song.charts[self.chart].label, self.chart)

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

    def set_sort(self, mode: str) -> None:
        if mode != self.sort_mode:
            self.sort_mode = mode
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
        self.sounds.prepare_difficulties()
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
                                self.sounds.lock()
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
                        elif key == pygame.K_F2:
                            self.toggle_favourite()
                        elif key == pygame.K_BACKSPACE:
                            self.backspace()
                        else:
                            self.type_char(event.unicode or "")
                    elif event.type == pygame.MOUSEMOTION:
                        self._hover(event)
                    elif event.type == pygame.MOUSEWHEEL and event.y:
                        self.move(-3 * event.y)
                    elif event.type == pygame.MOUSEBUTTONDOWN and event.button in (1, 3):
                        picked = self._click(event)
                        if picked == "back":
                            running = self.clear_query()
                            self.sounds.back()
                        elif picked is not None:
                            result = picked
                            running = False
                            self.sounds.lock()
                self._update_preview(wall)
                self.draw(wall)
                self.present()
                frame_clock.tick(60)
                if max_seconds is not None and wall - started >= max_seconds:
                    running = False
        finally:
            pygame.key.set_repeat()  # off again: the game wants one hit per press
            self._stop_preview()
            menu_music.MUSIC.hold = False
        return result

    # -- the mouse ----------------------------------------------------------

    def _hover(self, event: pygame.event.Event) -> None:
        """Moving over a song card chooses it, as the Up and Down keys would."""
        tag = self.hover(event)
        if isinstance(tag, tuple) and tag[0] == "song" and tag[1] != self.selected:
            self.selected = tag[1]
            self.sounds.move()

    def _click(self, event: pygame.event.Event):
        """Act on a click. Returns "back", a (song, chart) to play, or None."""
        tag = self.hover(event)
        if event.button == 3:
            return "back"
        if tag == "back":
            return "back"
        if tag == "start":
            return self.choice()
        if tag == "sort":
            self.cycle_sort()
        elif isinstance(tag, tuple) and tag[0] == "sort":
            self.set_sort(tag[1])
        elif isinstance(tag, tuple) and tag[0] == "chart":
            song = self.song
            if song is not None and self.chart_index.get(song, 0) != tag[1]:
                self.chart_index[song] = tag[1]
                self.sounds.difficulty(song.charts[self.chart].label, self.chart)
        elif isinstance(tag, tuple) and tag[0] == "song":
            if tag[1] == self.selected:
                return self.choice()  # a click on the chosen song plays it
            self.selected = tag[1]
            self.sounds.move()
        return None

    # -- the preview clip ----------------------------------------------------

    def _stop_preview(self) -> None:
        """Drop the preview. The menu music, if it is what is playing, carries on."""
        self._preview_gen += 1  # anything still decoding is now stale
        self._preview_started = False
        self._decoded = None
        if self.audio is not None and not menu_music.MUSIC.owns_audio():
            self.audio.stop()

    def _update_preview(self, wall: float) -> None:
        if self.audio is None:
            return
        song = self.song
        want = song.preview if song else None
        # While a song with a preview is highlighted the menu music stays out of the way.
        menu_music.MUSIC.hold = want is not None and want != self._preview_failed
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
            if pcm is None or not len(pcm):
                self._preview_failed = want  # nothing to play: the menu music may come back
            else:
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

    def cover(self, song: SongEntry, size: tuple[int, int]) -> pygame.Surface:
        """The jacket picture cropped to fill `size`; a lettered tile if there is none."""
        key = ("cover", song.banner, song.title if song.banner is None else "", size)
        if key not in self._cache:
            w, h = size
            tile = pygame.Surface(size)
            tile.blit(
                ui.gradient_surface(
                    size,
                    (
                        (0.0, (255, 84, 24)),
                        (0.5, (255, 84, 24)),
                        (0.51, (22, 38, 226)),
                        (1.0, (22, 38, 226)),
                    ),
                ),
                (0, 0),
            )
            src = None
            if song.banner is not None:
                self._picture(song.banner, 1)  # loads it
                src = self._images.get(song.banner)
            if src is not None:
                sw, sh = src.get_size()
                k = max(w / sw, h / sh)
                pic = pygame.transform.smoothscale(
                    src, (max(1, round(sw * k)), max(1, round(sh * k)))
                )
                tile.blit(pic, pic.get_rect(center=(w // 2, h // 2)))
            else:
                initial = (song.title.strip()[:1] or "?").upper()
                size_ = max(ui.TITLE, round(h / self.text.scale * 0.9))
                ui.fancy(self.text, tile, initial, size_, (w // 2, h // 2), ui.CHROME_FILL,
                         "center")  # fmt: skip
            self._cache[key] = tile.convert()
        return self._cache[key]

    # -- drawing -------------------------------------------------------------

    def draw(self, now: float) -> None:
        screen, text, px = self.screen, self.text, self.px
        w, _h = screen.get_size()
        still = self.config.reduce_motion
        self.zones.clear()
        self.backdrop.draw(screen, 0.0 if still else now)
        if self._born is None:
            self._born = now
        dt = 0.0 if self._last is None else now - self._last
        self._last = now
        self._focus = (
            float(self.selected) if still else theme.approach(self._focus, self.selected, dt)
        )
        # The song on the left, the list on the right.
        right = w - px(MARGIN)
        left = max(w * 45 // 100, right - px(LIST_W))
        bar = chrome.status_bar(screen, text, STATUS_H)
        self.zones.add(chrome.title_plate(screen, text, "SONG SELECT"), "back")
        self._draw_song(pygame.Rect(px(MARGIN), px(TOP), left - px(MARGIN + 50 + SLIDE),
                                    bar.top - px(TOP + 18)))  # fmt: skip
        self._draw_controls(left, right, now)
        self._draw_cards(left, right, bar.top - px(96), now)
        hints = (
            "Up Down song    Left Right difficulty    type to search    "
            "Tab sort    F2 favourite    Enter play    Esc back"
        )
        chrome.key_hints(screen, text, hints, (px(MARGIN), bar.centery), w - 2 * px(MARGIN))
        if self.song is not None:
            start = pygame.Rect(0, 0, px(290), px(62))
            start.bottomright = (right, bar.top - px(20))
            song_view.draw_start(screen, text, start, 0.0 if still else now)
            self.zones.add(start, "start")
        if self._message and time.perf_counter() < self._message_until:
            chrome.message(screen, text, self._message, (px(MARGIN), bar.top - px(40)),
                           w - px(2 * MARGIN + 310))  # fmt: skip

    def _draw_song(self, area: pygame.Rect) -> None:
        """The chosen song: its jacket, tempo and your best beside it, and its
        difficulties stacked below, the hardest on top."""
        screen, text, px = self.screen, self.text, self.px
        song = self.song
        if song is None:
            return
        n = len(song.charts)
        rows = max(1, min(n, 4))  # more than fit: the chosen one and its neighbours
        pitch = px(DIFF_PITCH)
        gap = px(22)
        # The jacket gives way when the window is short or the column narrow.
        column = min(px(196), area.w * 2 // 5)
        side = max(px(120), min(px(JACKET), area.h - rows * pitch - gap, area.w - column - px(20)))
        jacket = pygame.Rect(area.left, area.top, side, side)
        rim = px(6)
        pygame.draw.rect(screen, art.INK, jacket.inflate(2 * rim, 2 * rim).move(px(9), px(9)))
        pygame.draw.rect(screen, art.ORANGE, jacket.inflate(2 * rim, 2 * rim))
        pygame.draw.rect(screen, art.GOLD, jacket.inflate(rim, rim))
        screen.blit(self.cover(song, jacket.size), jacket)
        self._draw_best(pygame.Rect(jacket.right + px(26), area.top - rim, column, side + 2 * rim))

        first = max(0, min(self.chart - rows // 2, n - rows))
        top = jacket.bottom + gap
        width = area.w
        for slot, i in enumerate(reversed(range(first, first + rows))):
            chart = song.charts[i]
            row = pygame.Rect(area.left, top + slot * pitch, width, px(DIFF_H))
            best = self.scores.best(chart.path)
            song_view.draw_difficulty(
                screen, text, row, chart.label, song_view.diff_color(i, chart.label),
                i == self.chart, chart.level,
                f"{best.grade}  {best.accuracy * 100:.1f}%" if best else "",
            )  # fmt: skip
            self.zones.add(row, ("chart", i))

    def _draw_best(self, rect: pygame.Rect) -> None:
        """Beside the jacket: the tempo, then your best on this difficulty."""
        screen, text, px = self.screen, self.text, self.px
        song = self.song
        assert song is not None
        tempo = pygame.Rect(rect.left, rect.top, rect.w, px(48))
        art.plate(screen, tempo, text.scale)
        chrome.label(screen, text, "BPM", (tempo.left + px(14), tempo.centery), anchor="midleft")
        ui.fancy(text, screen, f"{song.bpm:g}" if song.bpm else "--", ui.VALUE,
                 (tempo.right - px(14), tempo.centery), ui.CHROME_FILL, "midright",
                 outline=ui.WELL)  # fmt: skip
        box = pygame.Rect(
            rect.left, tempo.bottom + px(10), rect.w, rect.bottom - tempo.bottom - px(10)
        )
        inner = art.panel(screen, box, text.scale, accent=art.GOLD)
        best = self.scores.best(song.charts[self.chart].path)
        chrome.label(screen, text, "YOUR BEST", (inner.centerx, inner.top + px(4)), anchor="midtop")
        rows = [("SCORE", f"{best.score:,}"), ("COMBO", str(best.max_combo))] if best else []
        line = px(28)
        foot = inner.bottom - (len(rows) if best else 1) * line - px(4)
        top = inner.top + px(32)
        d = min(inner.w - px(16), foot - top - px(8))
        if d >= px(50):
            center = (inner.centerx, top + (foot - top) // 2)
            song_view.draw_medal(screen, text, center, d, best.grade if best else "-")
        if best is None:
            text.draw(screen, "No score yet", ui.CAPTION, (inner.centerx, foot + line // 2),
                      ui.TEXT_DIM, "center")  # fmt: skip
        for i, (name, value) in enumerate(rows):
            cy = foot + i * line + line // 2
            text.draw(screen, name, ui.CAPTION, (inner.left + px(4), cy), ui.TEXT_DIM, "midleft")
            text.draw(screen, value, ui.CAPTION + 2, (inner.right - px(4), cy), ui.TEXT, "midright",
                      display=True)  # fmt: skip

    def _draw_star(self, at: tuple[int, int]) -> None:
        """The mark on a favourite's card."""
        outer, inner = self.px(13), self.px(6)
        points = [
            (
                at[0] + (inner if i % 2 else outer) * math.sin(i * math.pi / 5),
                at[1] - (inner if i % 2 else outer) * math.cos(i * math.pi / 5),
            )
            for i in range(10)
        ]
        pygame.draw.polygon(self.screen, art.GOLD, points)
        pygame.draw.polygon(self.screen, art.INK, points, max(1, self.px(2)))

    def _draw_controls(self, left: int, right: int, now: float) -> None:
        """The sort tabs in the top right corner, and the search box under them."""
        screen, text, px = self.screen, self.text, self.px
        tabs = song_view.draw_sort(
            screen, text, pygame.Rect(left, px(16), right - left, px(36)), self.sort_mode
        )
        for name in SORT_MODES:
            self.zones.add(tabs[name], ("sort", name))
        if "Tab" in tabs:
            self.zones.add(tabs["Tab"], "sort")
        count = (
            f"{len(self.songs)} / {len(self.library)}"
            if self.query
            else f"{len(self.library)} songs"
        )
        search = pygame.Rect(left, px(62), right - left, px(38))
        song_view.draw_search(
            screen, text, search, self.query, "Type to search title or artist", count, now
        )

    def _draw_cards(self, left: int, right: int, bottom: int, now: float) -> None:
        screen, text, px = self.screen, self.text, self.px
        top = px(TOP + 6)
        pitch = px(CARD_PITCH)
        if not self.songs:
            msg = f'No songs match "{self.query}"' if self.query else "No songs yet"
            box = pygame.Rect(left, top + px(20), right - left, px(150))
            inner = art.panel(screen, box, text.scale, accent=art.ORANGE)
            text.draw(
                screen,
                text.fit(msg, ui.TITLE, inner.w - px(40), True),
                ui.TITLE,
                (inner.centerx, inner.top + px(20)),
                ui.TEXT,
                "midtop",
                display=True,
            )
            if not self.query and self.songs_dir:
                note = f"Put charts in {self.songs_dir} to see them here."
                text.draw(screen, text.fit(note, ui.BODY, inner.w - px(40)), ui.BODY,
                          (inner.centerx, inner.top + px(80)), ui.TEXT_DIM, "midtop")  # fmt: skip
            return
        rows = max(1, (bottom - top + px(CARD_PITCH - CARD_H)) // pitch)
        first = max(0, min(self.selected - rows // 2, len(self.songs) - rows))
        last = min(first + rows, len(self.songs))
        for i in range(first, last):
            song = self.songs[i]
            shift = round(px(SLIDE) * max(0.0, 1 - abs(i - self._focus)))
            slide = (
                1.0
                if self.config.reduce_motion
                else theme.entrance(now, self._born or now, i - first, 0.04)
            )
            away = round(px(160) * (1 - slide))  # cards arrive from the right
            rect = pygame.Rect(
                left - shift + away, top + (i - first) * pitch, right - left, px(CARD_H)
            )
            chart_i = min(self.chart_index.get(song, 0), len(song.charts) - 1)
            chart = song.charts[chart_i]
            song_view.draw_card(
                screen, text, rect, title=song.title, artist=song.artist,
                thumb=self._picture(song.banner, px(CARD_H - 8)),
                diff_label=chart.label, diff_index=chart_i,
                cleared=any(self.scores.best(c.path) is not None for c in song.charts),
                chosen=i == self.selected, level=chart.level,
            )  # fmt: skip
            self.zones.add(rect, ("song", i))
            if self.is_favourite(song):
                self._draw_star((rect.left + px(4), rect.top + px(4)))
        if len(self.songs) > rows:
            track = pygame.Rect(right + px(14), top, px(10), rows * pitch - px(CARD_PITCH - CARD_H))
            pygame.draw.rect(screen, art.INK, track, border_radius=px(5))
            span = max(1, len(self.songs) - 1)
            thumb_h = max(px(26), track.height * rows // len(self.songs))
            y = track.top + (track.height - thumb_h) * self.selected // span
            pygame.draw.rect(
                screen,
                art.GOLD,
                pygame.Rect(track.left + px(2), y + px(2), track.width - px(4), thumb_h - px(4)),
                border_radius=px(3),
            )
