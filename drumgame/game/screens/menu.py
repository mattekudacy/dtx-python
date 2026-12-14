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

from drumgame import brand
from drumgame.config import Config
from drumgame.game import art, chrome, menu_music, song_view, theme, ui
from drumgame.game.audio import AudioEngine, build_program, load_music
from drumgame.game.screens.base import Screen
from drumgame.library import ChartEntry, SongEntry
from drumgame.scores import Scores
from drumgame.songlist import filter_songs, next_sort, sort_songs, stars

MARGIN = 40
HEADER_H = 80
STATUS_H = 56
CARD_H = 76
CARD_PITCH = 72  # cards overlap a little, like a fanned stack
CARD_W = 700
SLIDE = 56  # how far the chosen card is pulled out of the stack
JACKET_W = 440
PREVIEW_DELAY_S = 0.5  # rest on a song this long before its preview starts
PREVIEW_MAX_S = 45.0
PAGE = 6
MAX_QUERY = 40


class MenuScreen(Screen):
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
                            self.sounds.select()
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
        elif isinstance(tag, tuple) and tag[0] == "chart":
            song = self.song
            if song is not None and self.chart_index.get(song, 0) != tag[1]:
                self.chart_index[song] = tag[1]
                self.sounds.move()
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

    def _cover(self, song: SongEntry, size: tuple[int, int]) -> pygame.Surface:
        """The jacket picture cropped to fill `size`; a lettered tile if there is none."""
        key = ("cover", song.banner, song.title if song.banner is None else "", size)
        if key not in self._cache:
            w, h = size
            tile = pygame.Surface(size)
            tile.blit(ui.gradient_surface(size, ((0.0, (34, 40, 96)), (1.0, (12, 10, 34)))), (0, 0))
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
                ui.fancy(self.text, tile, initial, ui.GRADE, (w // 2, h // 2 - h // 10),
                         ui.CHROME_FILL, "center", outline=(10, 16, 40))  # fmt: skip
            ramp = pygame.Surface((w, h // 2), pygame.SRCALPHA)
            for y in range(h // 2):
                ramp.fill((4, 6, 18, round(235 * (y / max(1, h // 2 - 1)) ** 1.4)), (0, y, w, 1))
            tile.blit(ramp, (0, h - h // 2))
            self._cache[key] = tile.convert()
        return self._cache[key]

    # -- drawing -------------------------------------------------------------

    def draw(self, now: float) -> None:
        screen, text, px = self.screen, self.text, self.px
        w, h = screen.get_size()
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
        right = w - px(MARGIN)
        jacket_w = min(px(JACKET_W), w * 2 // 5)
        left = max(px(MARGIN) + jacket_w + px(40), right - px(CARD_W))
        self._draw_header(left, right)
        self._draw_controls(left, right, now, jacket_w)
        self._draw_jacket(pygame.Rect(px(MARGIN), px(HEADER_H + 82), jacket_w,
                                      h - px(HEADER_H + 82 + STATUS_H + 14)))  # fmt: skip
        self._draw_cards(left, right, now)
        bar = chrome.status_bar(screen, text, STATUS_H)
        hints = (
            "Up Down song    Left Right difficulty    type to search    "
            "Tab sort    Enter play    Esc back"
        )
        chrome.key_hints(screen, text, hints, (bar.left + px(20), bar.centery), bar.w - px(40))
        song = self.song
        if song is not None:
            start = pygame.Rect(0, 0, px(300), px(80))
            start.bottomright = (right - px(10), bar.top - px(14))
            song_view.draw_start(screen, text, start, now)
            self.zones.add(start, "start")
        if self._message and time.perf_counter() < self._message_until:
            msg = text.fit(self._message, ui.BODY, w - px(2 * MARGIN) - px(400))
            box = pygame.Rect(
                px(MARGIN), bar.top - px(62), text.width(msg, ui.BODY) + px(48), px(46)
            )
            art.plate(screen, box, text.scale, edge=ui.WARN, lit=0.6)
            text.draw(screen, msg, ui.BODY, (box.left + px(24), box.centery), ui.WARN, "midleft")

    def _draw_header(self, left: int, right: int) -> None:
        screen, text, px = self.screen, self.text, self.px
        w, _h = screen.get_size()
        bar = pygame.Rect(-px(4), -px(4), w + px(8), px(HEADER_H) - px(6))
        inner = art.panel(screen, bar, text.scale, cut=14, frame=9)
        cy = inner.centery
        arrow = [(px(MARGIN), cy), (px(MARGIN) + px(20), cy - px(14)),
                 (px(MARGIN) + px(20), cy + px(14))]  # fmt: skip
        pygame.draw.polygon(screen, (255, 206, 80), arrow)
        pygame.draw.polygon(screen, (60, 30, 0), arrow, max(1, px(2)))
        title = ui.fancy(text, screen, brand.TITLE.upper(), ui.TITLE, (px(MARGIN) + px(36), cy),
                         ui.CHROME_FILL, "midleft", outline=(10, 16, 40))  # fmt: skip
        self.zones.add(pygame.Rect(0, 0, title.right + px(20), inner.bottom), "back")
        plaque = pygame.Rect(0, 0, min(px(460), w // 2), px(HEADER_H) + px(6))
        plaque.midtop = (w // 2, -px(4))
        pin = art.panel(screen, plaque, text.scale, accent=art.GOLD, cut=20)
        ui.fancy(text, screen, "SONG SELECT", ui.VALUE, (pin.centerx, pin.centery + px(3)),
                 anchor="center")  # fmt: skip
        count = (
            f"{len(self.songs)} / {len(self.library)} SONGS"
            if self.query
            else f"{len(self.library)} SONGS"
        )
        text.draw(screen, count, ui.CAPTION + 2, (right, inner.centery), ui.TEXT, "midright",
                  display=True)  # fmt: skip

    def _draw_jacket(self, frame: pygame.Rect) -> None:
        """The chosen song's jacket in a steel frame, with your best on it."""
        screen, text, px = self.screen, self.text, self.px
        song = self.song
        inner = art.panel(screen, frame, text.scale, accent=art.GOLD)
        if song is None:
            return
        chart = song.charts[self.chart]
        best_h = px(128) if inner.h >= px(330) else px(96)
        pic = pygame.Rect(inner.left + px(10), inner.top + px(12), inner.w - px(20),
                          inner.h - best_h - px(22))  # fmt: skip
        if pic.h > px(60):
            screen.blit(self._cover(song, pic.size), pic)
            pygame.draw.rect(screen, (200, 206, 220), pic, max(1, px(2)))
            room = pic.w - px(28)
            x = pic.left + px(14)
            y = pic.bottom - px(14)
            info = "    ".join(
                p for p in (song.artist, f"{song.bpm:g} BPM" if song.bpm else "") if p
            )
            if info:
                text.draw(screen, text.fit(info, ui.CAPTION + 2, room), ui.CAPTION + 2, (x, y),
                          ui.TEXT, "bottomleft")  # fmt: skip
                y -= px(28)
            ui.fancy(text, screen, text.fit(song.title, ui.TITLE, room, True), ui.TITLE,
                     (x, y), anchor="bottomleft")  # fmt: skip
        # your best on this difficulty
        area = pygame.Rect(
            inner.left + px(10), inner.bottom - best_h - px(6), inner.w - px(20), best_h
        )
        best = self.scores.best(chart.path)
        d = min(best_h - px(10), px(110))
        song_view.draw_medal(screen, text, (area.left + d // 2 + px(4), area.centery), d,
                             best.grade if best else "-")  # fmt: skip
        x = area.left + d + px(22)
        level = f"Lv {song_view.level_text(chart.level)}" if chart.level is not None else ""
        head = f"YOUR BEST  {chart.label.upper()}"
        chrome.label(screen, text, text.fit(head, ui.CAPTION, area.right - x - px(70), True),
                     (x, area.top + px(4)), (255, 206, 90))  # fmt: skip
        if level:
            text.draw(screen, level, ui.CAPTION, (area.right, area.top + px(4)), ui.TEXT_DIM,
                      "topright")  # fmt: skip
        y = area.top + px(34)
        if best is None:
            text.draw(screen, "No score yet", ui.BODY, (x, y), ui.TEXT_FAINT)
            return
        rows = [("SCORE", f"{best.score:,}"), ("ACCURACY", f"{best.accuracy * 100:.1f}%"),
                ("MAX COMBO", str(best.max_combo))]  # fmt: skip
        line = px(28) if best_h >= px(120) else px(22)
        for name, value in rows[: 3 if best_h >= px(120) else 2]:
            text.draw(screen, name, ui.CAPTION, (x, y), ui.TEXT_DIM)
            text.tabular(screen, value, ui.CAPTION + 2, (area.right - px(96), y - px(1)), ui.TEXT,
                         "right")  # fmt: skip
            y += line
        song_view.clear_badge(screen, text, (area.right - px(44), area.bottom - px(28)))

    def _draw_controls(self, left: int, right: int, now: float, jacket_w: int) -> None:
        screen, text, px = self.screen, self.text, self.px
        top = px(HEADER_H + 14)
        sort_w = px(230)
        search = pygame.Rect(left, top, right - left - sort_w - px(20), px(50))
        count = (
            f"{len(self.songs)} / {len(self.library)}"
            if self.query
            else f"{len(self.library)} songs"
        )
        song_view.draw_search(
            screen, text, search, self.query, "Type to search title or artist", count, now
        )
        sort = pygame.Rect(search.right + px(20), top, sort_w, px(50))
        song_view.draw_sort(screen, text, sort, self.sort_mode)
        self.zones.add(sort, "sort")
        song = self.song
        if song is None:
            return
        n = len(song.charts)
        room = jacket_w + px(10)
        gap = px(8)
        tab_w = min(px(150), (room - (n - 1) * gap) // max(n, 1))
        if tab_w < px(70):  # too many to fit: show the chosen one and its neighbours
            tab_w = px(110)
        shown = max(1, (room + gap) // (tab_w + gap))
        first = max(0, min(self.chart - shown // 2, n - shown))
        for slot, i in enumerate(range(first, min(n, first + shown))):
            chart = song.charts[i]
            rect = pygame.Rect(px(MARGIN) + slot * (tab_w + gap), top - px(2), tab_w, px(58))
            song_view.draw_tab(
                screen,
                text,
                rect,
                chart.label,
                song_view.diff_color(i, chart.label),
                i == self.chart,
                chart.level,
            )
            self.zones.add(rect, ("chart", i))

    def _draw_cards(self, left: int, right: int, now: float) -> None:
        screen, text, px = self.screen, self.text, self.px
        _w, h = screen.get_size()
        top, bottom = px(HEADER_H + 84), h - px(STATUS_H + 112)
        pitch = px(CARD_PITCH)
        if not self.songs:
            msg = f'No songs match "{self.query}"' if self.query else "No songs yet"
            box = pygame.Rect(left, top + px(20), right - left, px(150))
            inner = art.panel(screen, box, text.scale)
            text.draw(
                screen,
                text.fit(msg, ui.TITLE, inner.w - px(40), True),
                ui.TITLE,
                (inner.centerx, inner.top + px(24)),
                ui.TEXT,
                "midtop",
                display=True,
            )
            if not self.query and self.songs_dir:
                note = f"Put charts in {self.songs_dir} to see them here."
                text.draw(screen, text.fit(note, ui.BODY, inner.w - px(40)), ui.BODY,
                          (inner.centerx, inner.top + px(74)), ui.TEXT_DIM, "midtop")  # fmt: skip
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
                right - width - shift + away, top + (i - first) * pitch, width,
                px(CARD_H),
            )  # fmt: skip
            chart_i = min(self.chart_index.get(song, 0), len(song.charts) - 1)
            chart = song.charts[chart_i]
            cleared = any(self.scores.best(c.path) is not None for c in song.charts)
            song_view.draw_card(
                screen, text, rect, title=song.title, artist=song.artist,
                thumb=self._picture(song.banner, px(CARD_H - 28)),
                diff_label=chart.label, diff_index=chart_i, stars_lit=stars(chart.level),
                cleared=cleared, lit=1.0 if i == self.selected else max(0.0, 1 - d / 3), now=now,
                level=chart.level,
            )  # fmt: skip
            self.zones.add(rect, ("song", i))
        if len(self.songs) > rows:  # a scroll bar in a steel track
            track = pygame.Rect(right + px(14), top, px(8), bottom - top)
            pygame.draw.rect(screen, (20, 24, 40), track, border_radius=px(4))
            pygame.draw.rect(screen, (120, 130, 150), track, 1, border_radius=px(4))
            span = max(1, len(self.songs) - 1)
            thumb_h = max(px(26), track.height * rows // len(self.songs))
            y = track.top + (track.height - thumb_h) * self.selected // span
            pygame.draw.rect(screen, (255, 200, 70), pygame.Rect(track.left + 1, y, track.width - 2,
                             thumb_h), border_radius=px(4))  # fmt: skip
