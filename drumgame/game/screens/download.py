"""Get songs from the Furukon repository: search, look, listen, download.

Everything that touches the network runs on a thread and leaves its answer for
the next frame, so the screen never stops moving.
"""

from __future__ import annotations

import io
import math
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pygame

from drumgame.config import Config
from drumgame.game import art, chrome, menu_music, pads, song_view, theme, ui, video
from drumgame.game.audio import AudioEngine, build_program, load_music
from drumgame.game.screens.base import Screen
from drumgame.sources import furukon

ROW_H = 54
ROW_PITCH = 62
PANEL_W = 470
BANNER = 190
REST_S = 0.5  # rest on a song this long before its art, size and preview are fetched
PAGE = 6
MAX_QUERY = 40
BAR_W = 16  # the list's slider
RETRY_S = 3.0  # a cover that failed is asked for again after this long
ATTEMPTS = 3  # each time the song is chosen
NOTICE = (
    "These charts are made by fans and shared on dtx.furukon.com. Many include songs that "
    "belong to their artists. Download only what you have the right to use."
)


class Job:
    """One piece of work on a thread. `done`, then `value` or `error`."""

    def __init__(self, work: Callable[[], Any]) -> None:
        self.value: Any = None
        self.error: str | None = None
        self.done = False
        self._thread = threading.Thread(target=self._run, args=(work,), daemon=True)
        self._thread.start()

    def _run(self, work: Callable[[], Any]) -> None:
        try:
            self.value = work()
        except furukon.SourceError as exc:
            self.error = str(exc)
        except Exception as exc:  # a failed fetch must never take the game down
            self.error = f"{type(exc).__name__}: {exc}"
        self.done = True

    def wait(self, timeout: float = 10.0) -> None:
        self._thread.join(timeout)


class Download(Job):
    """A song on its way; `fraction` and `bytes_done` move as it arrives."""

    def __init__(self, song: furukon.Song, songs_dir: Path, record_dir: Path,
                 install: Callable, with_video: bool = True) -> None:  # fmt: skip
        self.song = song
        self.bytes_done = 0
        self.total = 0
        self.cancelled = False
        super().__init__(
            lambda: install(
                song,
                songs_dir,
                self._progress,
                lambda: self.cancelled,
                record_dir=record_dir,
                video=with_video,
            )
        )

    def _progress(self, done: int, total: int) -> None:
        self.bytes_done, self.total = done, total

    @property
    def fraction(self) -> float:
        return min(1.0, self.bytes_done / self.total) if self.total else 0.0


class DownloadScreen(Screen):
    pad_keys = pads.DOWNLOAD_KEYS
    background_music = True

    def __init__(
        self,
        screen: pygame.Surface,
        config: Config,
        songs_dir: str | Path,
        audio: AudioEngine | None = None,
        data_dir: Path | None = None,
        source: Any = furukon,
    ) -> None:
        self.songs_dir = Path(songs_dir)
        self.audio = audio
        self.source = source
        self.data_dir = data_dir or source.default_dir()
        self.record = source.load_record(self.data_dir)
        self.library: list[furukon.Song] = source.cached_catalog(self.data_dir)
        self.query = ""
        self.sort_mode = source.SORT_MODES[0]
        self.songs = list(self.library)
        self.selected = 0
        self.added = 0  # songs downloaded while this screen was open
        self.quit_requested = False
        self.asking = False  # the one-time note about rights is up
        # Which of the two downloads Enter takes, for a song that has a video.
        self.want_video = config.song_video != "off" and video.ffmpeg_path() is not None
        self.notice = ("", ui.TEXT)
        self.notice_until = 0.0
        self.refresh: Job | None = None
        self.download: Download | None = None
        self._rested = (-1.0, "")  # (since when, which song)
        self._banners: dict[str, Job] = {}
        self._tries = 0  # at the chosen song's cover
        self._retry_at: float | None = None
        self._track = pygame.Rect(0, 0, 0, 0)  # the slider and its thumb, as last drawn
        self._thumb = pygame.Rect(0, 0, 0, 0)
        self._drag: int | None = None  # while held: where on the thumb the mouse took it
        self._contents: dict[str, Job] = {}
        self._preview: Job | None = None
        self._preview_for = ""
        self._previewing = False
        self._pictures: dict = {}
        self._tmp = tempfile.TemporaryDirectory(prefix="drumgame-preview-")
        super().__init__(screen, config)

    def arrange(self) -> None:
        self.backdrop = theme.Backdrop(self.screen.get_size())
        self._pictures = {}

    # -- state ---------------------------------------------------------------

    @property
    def song(self) -> furukon.Song | None:
        return self.songs[self.selected] if self.songs else None

    def say(self, words: str, color: ui.Color = ui.TEXT, seconds: float = 8.0) -> None:
        self.notice = (words, color)
        self.notice_until = time.perf_counter() + seconds

    def _filter(self) -> None:
        keep = self.song
        found = self.source.search(self.library, self.query)
        self.songs = self.source.sort(found, self.sort_mode)
        self.selected = self.songs.index(keep) if keep in self.songs else 0

    def move(self, delta: int) -> None:
        if self.songs:
            before = self.selected
            self.selected = max(0, min(len(self.songs) - 1, self.selected + delta))
            if self.selected != before:
                self.sounds.move()

    def grab(self, y: int) -> None:
        """Take hold of the slider. A press off the thumb brings the thumb there."""
        on_thumb = self._thumb.top <= y < self._thumb.bottom
        self._drag = y - self._thumb.top if on_thumb else self._thumb.h // 2
        self.drag_to(y)

    def drag_to(self, y: int) -> None:
        travel = self._track.h - self._thumb.h
        if self._drag is None or travel <= 0 or not self.songs:
            return
        where = min(1.0, max(0.0, (y - self._drag - self._track.top) / travel))
        self.selected = round(where * (len(self.songs) - 1))

    def set_sort(self, mode: str) -> None:
        """A new order, keeping the chosen song chosen."""
        if mode != self.sort_mode:
            self.sort_mode = mode
            self._filter()
            self.sounds.move()

    def cycle_sort(self) -> None:
        modes = self.source.SORT_MODES
        self.set_sort(modes[(modes.index(self.sort_mode) + 1) % len(modes)])

    def type_char(self, ch: str) -> None:
        if ch.isprintable() and len(self.query) < MAX_QUERY and (self.query or not ch.isspace()):
            self.query += ch
            self._filter()

    def has(self, song: furukon.Song) -> bool:
        return self.source.installed(song, self.songs_dir, self.record)

    # -- downloading ---------------------------------------------------------

    def ask_download(self) -> None:
        """Enter or the button: the note about rights the first time, then go."""
        song = self.song
        if song is None:
            return
        if self.download is not None and not self.download.done:
            self.say("One song at a time: this one is still coming.", ui.WARN)
            self.sounds.deny()
        elif self.has(song):
            self.say(f"{song.title} is already in your songs.", ui.TEXT)
            self.sounds.deny()
        elif not self.record["agreed"]:
            self.asking = True
            self.sounds.move()
        else:
            self.sounds.select()
            self.download = Download(
                song, self.songs_dir, self.data_dir, self.source.install, self.want_video
            )

    def video_bytes(self, song: furukon.Song) -> int:
        """How much of the song's download is video, as far as is known yet."""
        job = self._contents.get(song.drive_id)
        return job.value.video if job is not None and job.done and job.value else 0

    def agree(self, yes: bool) -> None:
        self.asking = False
        if not yes:
            self.sounds.back()
            return
        self.record["agreed"] = True
        self.source.save_record(self.record, self.data_dir)
        self.ask_download()

    def back(self) -> bool:
        """Esc: close the note, stop a download, clear the search, then leave.
        Returns False when the screen should close."""
        self.sounds.back()
        if self.asking:
            self.asking = False
        elif self.download is not None and not self.download.done:
            self.download.cancelled = True
        elif self.query:
            self.query = ""
            self._filter()
        else:
            return False
        return True

    # -- work in the background ----------------------------------------------

    def update(self, wall: float) -> None:
        """Take in whatever the threads have finished, and start what is due."""
        if self.refresh is not None and self.refresh.done:
            if self.refresh.error is None:
                self.library = self.refresh.value
                self._filter()
            elif self.library:
                self.say("Could not refresh the list; showing the copy from last time.", ui.WARN)
            else:
                self.say(self.refresh.error, ui.WARN, 3600)
            self.refresh = None
        self._finish_download()
        song = self.song
        ident = song.drive_id if song else ""
        if ident != self._rested[1]:
            self._rested = (wall, ident)
            self._tries, self._retry_at = 0, None
            job = self._banners.get(ident)
            if job is not None and job.done and job.error:
                del self._banners[ident]  # choosing it again asks again
            self._stop_preview()
        if song is None or self._drag is not None or wall - self._rested[0] < REST_S:
            return
        self._update_banner(song, wall)
        if ident not in self._contents:
            self._contents[ident] = Job(lambda: self.source.contents_of(song))
        self._update_preview(song)

    def _update_banner(self, song: furukon.Song, wall: float) -> None:
        if not song.banner:
            return
        job = self._banners.get(song.drive_id)
        if job is not None:
            if not (job.done and job.error) or self._tries >= ATTEMPTS:
                return
            if self._retry_at is None:
                self._retry_at = wall + RETRY_S
            if wall < self._retry_at:
                return
        self._tries += 1
        self._retry_at = None
        url = song.art_url(song.banner)
        self._banners[song.drive_id] = Job(lambda: self.source.fetch(url))

    def _finish_download(self) -> None:
        job = self.download
        if job is None or not job.done:
            return
        self.download = None
        if job.error is not None:
            cancelled = job.cancelled
            words = "Download cancelled." if cancelled else job.error
            self.say(words, ui.TEXT if cancelled else ui.WARN)
            return
        self.added += len(job.value.folders)
        self.record = self.source.load_record(self.data_dir)
        self.say(job.value.summary(), ui.OK)
        self.sounds.select()

    def _fetch_preview(self, song: furukon.Song, rate: int):
        data = self.source.fetch(song.art_url(song.preview))
        path = Path(self._tmp.name) / f"preview{Path(song.preview).suffix.lower()}"
        path.write_bytes(data)
        return load_music(path, rate)

    def _update_preview(self, song: furukon.Song) -> None:
        audio = self.audio
        if audio is None or not song.preview:
            return
        # While a preview is coming the menu music stays out of the way.
        failed = self._preview is not None and self._preview.done and self._preview.error
        menu_music.MUSIC.hold = not failed
        if self._preview is None:
            rate = audio.sample_rate
            self._preview_for = song.drive_id
            self._preview = Job(lambda: self._fetch_preview(song, rate))
            return
        ready = self._preview.done and not self._preview.error
        if not ready or self._preview_for != song.drive_id:
            return
        if not self._previewing:
            pcm = self._preview.value
            audio.load(build_program(audio.sample_rate, 0.0, music=pcm), 0.0)
            audio.play()
            self._previewing = True
        elif audio.at_end:
            audio.play()

    def _stop_preview(self) -> None:
        self._preview = None
        menu_music.MUSIC.hold = False
        if self._previewing and self.audio is not None:
            self.audio.stop()
        self._previewing = False

    def close(self) -> None:
        self._stop_preview()
        if self.download is not None:
            self.download.cancelled = True
            self.download.wait()
        self._tmp.cleanup()

    # -- running -------------------------------------------------------------

    def run(self, max_seconds: float | None = None) -> int:
        """Show the screen until the player leaves. Returns how many songs were added."""
        clock = pygame.time.Clock()
        started = time.perf_counter()
        self.refresh = Job(lambda: self.source.refresh_catalog(self.data_dir))
        pygame.key.set_repeat(350, 45)
        running = True
        try:
            while running:
                wall = time.perf_counter()
                for event in pygame.event.get():
                    if not self.system_event(event):
                        running = self.handle(event) and running
                self.update(wall)
                self.draw(wall)
                self.present()
                clock.tick(60)
                if max_seconds is not None and wall - started >= max_seconds:
                    running = False
        finally:
            pygame.key.set_repeat()
            self.close()
        return self.added

    def handle(self, event: pygame.event.Event) -> bool:
        """One event. False when the screen should close."""
        if event.type == pygame.QUIT:
            self.quit_requested = True
            return False
        if event.type == pygame.KEYDOWN:
            return self._key(event)
        if event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            self._drag = None
        elif event.type == pygame.MOUSEMOTION and self._drag is not None:
            self.drag_to(event.pos[1])
        elif event.type == pygame.MOUSEWHEEL and event.y and not self.asking:
            self.move(-3 * event.y)
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button in (1, 3):
            tag = self.hover(event)
            if event.button == 3 or tag == "back":
                return self.back()
            if tag == "slider":
                self.grab(event.pos[1])
            elif tag in ("yes", "no"):
                self.agree(tag == "yes")
            elif tag == "get":
                self.ask_download()
            elif tag in ("get video", "get lean"):
                self.want_video = tag == "get video"
                self.ask_download()
            elif tag == "sort":
                self.cycle_sort()
            elif isinstance(tag, tuple) and tag[0] == "sort":
                self.set_sort(tag[1])
            elif isinstance(tag, tuple) and tag[0] == "song" and tag[1] != self.selected:
                self.selected = tag[1]
                self.sounds.move()
        return True

    def _key(self, event: pygame.event.Event) -> bool:
        key = event.key
        if self.asking:
            if key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self.agree(True)
            elif key in (pygame.K_ESCAPE, pygame.K_BACKSPACE):
                self.agree(False)
            return True
        if key == pygame.K_ESCAPE:
            return self.back()
        steps = {pygame.K_UP: -1, pygame.K_DOWN: 1, pygame.K_PAGEUP: -PAGE,
                 pygame.K_PAGEDOWN: PAGE}  # fmt: skip
        if key in steps:
            self.move(steps[key])
        elif key == pygame.K_HOME:
            self.move(-len(self.songs))
        elif key == pygame.K_END:
            self.move(len(self.songs))
        elif key in (pygame.K_LEFT, pygame.K_RIGHT):
            if self.song is not None and self.video_bytes(self.song):
                self.want_video = key == pygame.K_LEFT
                self.sounds.move()
        elif key == pygame.K_TAB:
            self.cycle_sort()
        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self.ask_download()
        elif key == pygame.K_BACKSPACE:
            self.query = self.query[:-1]
            self._filter()
        else:
            self.type_char(event.unicode or "")
        return True

    # -- drawing -------------------------------------------------------------

    def draw(self, now: float) -> None:
        screen, text, px = self.screen, self.text, self.px
        self.zones.clear()
        self.backdrop.draw(screen, 0.0 if self.config.reduce_motion else now)
        pick = "Left Right video    " if self.song and self.video_bytes(self.song) else ""
        hints = (  # the last ones are dropped first when the window is narrow
            f"Up Down choose    {pick}Enter download    Esc back    "
            "Tab sort    PgUp PgDn page    Home End jump"
        )
        notice = self.notice if self.notice[0] and time.perf_counter() < self.notice_until else None
        plate, content = chrome.screen_frame(screen, text, "GET SONGS", hints, notice=notice)
        self.zones.add(plate, "back")
        panel_w = min(px(PANEL_W), content.width * 2 // 5)
        panel = pygame.Rect(content.right - panel_w, px(20), panel_w, content.bottom - px(20))
        listing = pygame.Rect(content.left, content.top, panel.left - content.left - px(24),
                              content.bottom - content.top)  # fmt: skip
        self._draw_list(listing, now)
        self._draw_song(panel, now)
        if self.asking:
            self.zones.clear()
            chrome.dialog(screen, text, "Download songs?", NOTICE, self.zones)

    def _draw_list(self, area: pygame.Rect, now: float) -> None:
        screen, text, px = self.screen, self.text, self.px
        search = pygame.Rect(area.left, area.top, area.w, px(38))
        count = f"{len(self.songs)} songs" if self.library else "loading..."
        song_view.draw_search(
            screen, text, search, self.query, "Type to search the repository", count, now
        )
        sort_row = pygame.Rect(area.left, search.bottom + px(8), area.w - px(12), px(34))
        tabs = song_view.draw_sort(screen, text, sort_row, self.sort_mode, self.source.SORT_MODES)
        for name in self.source.SORT_MODES:
            self.zones.add(tabs[name], ("sort", name))
        if "Tab" in tabs:
            self.zones.add(tabs["Tab"], "sort")
        top = sort_row.bottom + px(12)
        pitch = px(ROW_PITCH)
        rows = max(1, (area.bottom - top) // pitch)
        if not self.songs:
            if self.library:
                words = f'No songs match "{self.query}"'
            elif self.refresh is not None:
                words = f"Fetching the list from {furukon.SITE}..."
            else:
                words = f"Could not reach {furukon.SITE}."
            chrome.message(screen, text, words, (area.left, top), area.w, ui.TEXT, "topleft")
            return
        first = max(0, min(self.selected - rows // 2, len(self.songs) - rows))
        bar_w = 0
        self._track = self._thumb = pygame.Rect(0, 0, 0, 0)
        if len(self.songs) > rows:
            bar_w = px(BAR_W)
            self._draw_slider(area.right - bar_w, top, rows * pitch - (pitch - px(ROW_H)), rows)
        for i in range(first, min(first + rows, len(self.songs))):
            song = self.songs[i]
            chosen = i == self.selected
            rect = pygame.Rect(
                area.left, top + (i - first) * pitch, area.w - px(12) - bar_w, px(ROW_H)
            )
            x = chrome.list_row(screen, text, rect, chosen, art.GREEN)
            self.zones.add(rect, ("song", i))
            right = rect.right - px(20)
            if self.has(song):
                badge = text.draw(screen, "IN YOUR SONGS", ui.CAPTION, (right, rect.centery),
                                  chrome.row_ink(chosen), "midright", display=True)  # fmt: skip
                right = badge.left - px(14)
            room = right - x
            title = text.fit(song.title, ui.BODY, room, True)
            text.draw(screen, title, ui.BODY, (x, rect.top + rect.h * 0.34), chrome.row_ink(chosen),
                      "midleft", display=True)  # fmt: skip
            line = f"{song.number}  {song.artist}".strip()
            text.draw(screen, text.fit(line, ui.CAPTION, room), ui.CAPTION,
                      (x, rect.top + rect.h * 0.74), chrome.row_ink(chosen, strong=False),
                      "midleft")  # fmt: skip

    def _draw_slider(self, x: int, y: int, height: int, rows: int) -> None:
        screen, px = self.screen, self.px
        track = pygame.Rect(x, y, px(BAR_W), height)
        thumb_h = max(px(44), height * rows // len(self.songs))
        at = self.selected / max(1, len(self.songs) - 1)
        thumb = pygame.Rect(x, y + round((height - thumb_h) * at), track.w, thumb_h)
        pygame.draw.rect(screen, art.INK, track, border_radius=track.w // 2)
        color = art.GOLD if self._drag is not None else ui.TEXT
        pygame.draw.rect(screen, color, thumb.inflate(-px(6), -px(4)), border_radius=track.w // 2)
        self._track, self._thumb = track, thumb
        self.zones.add(track.inflate(px(10), 0), "slider")  # easier to hit than it looks

    def _status(self, song: furukon.Song) -> tuple[str, bool]:
        """What is being fetched for the chosen song: (words, still busy)."""
        cover = self._banners.get(song.drive_id)
        inside = self._contents.get(song.drive_id)
        if self._cover_pending(song, cover) or inside is None or not inside.done:
            return "Fetching song details...", True
        if self.audio is None:
            return "", False
        if not song.preview:
            return "No preview for this song", False
        if self._previewing:
            return "Playing preview", False
        if self._preview is not None and self._preview.done and self._preview.error:
            return "Preview could not be loaded", False
        return "Loading preview...", True

    def _cover_pending(self, song: furukon.Song, job: Job | None) -> bool:
        if not song.banner:
            return False
        if job is None or not job.done:
            return True
        return job.error is not None and self._tries < ATTEMPTS

    def _spinner(self, center: tuple[int, int], radius: int, now: float) -> None:
        """A ring of dots, the lit one going round."""
        head = 0 if self.config.reduce_motion else int(now * 10) % 8
        for i in range(8):
            angle = i * math.tau / 8
            pos = (center[0] + radius * math.cos(angle), center[1] + radius * math.sin(angle))
            behind = (head - i) % 8
            shade = art.GOLD if behind == 0 else ui.TEXT if behind < 4 else ui.TEXT_DIM
            pygame.draw.circle(self.screen, shade, pos, max(2, radius // 4 - behind // 3))

    def _banner(self, song: furukon.Song, side: int) -> pygame.Surface | None:
        job = self._banners.get(song.drive_id)
        if job is None or not job.done or job.error:
            return None
        key = (song.drive_id, side)
        if key not in self._pictures:
            try:
                picture = pygame.image.load(io.BytesIO(job.value), song.banner)
                self._pictures[key] = pygame.transform.smoothscale(
                    picture.convert_alpha(), (side, side)
                )
            except (pygame.error, ValueError):
                self._pictures[key] = None
        return self._pictures[key]

    def _draw_song(self, rect: pygame.Rect, now: float) -> None:
        screen, text, px = self.screen, self.text, self.px
        inner = art.panel(screen, rect, text.scale, accent=art.GREEN)
        song = self.song
        if song is None:
            return
        side = min(px(BANNER), inner.h * 2 // 5, inner.w - px(20))
        jacket = pygame.Rect(0, inner.top + px(8), side, side)
        jacket.centerx = inner.centerx
        pygame.draw.rect(screen, art.GOLD, jacket.inflate(px(8), px(8)))
        picture = self._banner(song, side)
        if picture is not None:
            screen.blit(picture, jacket)
        else:
            pygame.draw.rect(screen, theme.COBALT, jacket)
            if self._cover_pending(song, self._banners.get(song.drive_id)):
                self._spinner(jacket.center, px(26), now)
            else:
                ui.fancy(text, screen, (song.title[:1] or "?").upper(), 90, jacket.center,
                         ui.CHROME_FILL, "center")  # fmt: skip
        room = inner.w - px(24)
        y = jacket.bottom + px(16)
        for words, size, color, step, big in (
            (song.title, ui.TITLE, ui.TEXT, 30, True),
            (song.artist, ui.BODY, ui.TEXT_DIM, 24, False),
            (song.comment.split("|")[0].strip(), ui.CAPTION, ui.TEXT_DIM, 20, False),
        ):
            if words:
                shown = text.fit(words, size, room, big)
                text.draw(screen, shown, size, (inner.centerx, y), color, "midtop", display=big)
                y += px(step)
        foot = inner.bottom - px(6)
        button = pygame.Rect(inner.left + px(8), foot - px(60), inner.w - px(16), px(60))
        n = max(1, len(song.levels))
        box_w = min(px(92), (inner.w - px(8)) // n - px(6))
        boxes_top = button.top - px(92)
        words, busy = self._status(song)
        if words and y + px(26) <= boxes_top:
            line_y = (y + boxes_top) // 2
            r = text.draw(screen, words, ui.CAPTION, (inner.centerx, line_y),
                          ui.TEXT if busy else ui.TEXT_DIM, "center")  # fmt: skip
            if busy:
                self._spinner((r.left - px(18), line_y), px(9), now)
        if boxes_top >= y:
            x = inner.centerx - (n * (box_w + px(6)) - px(6)) // 2
            for i, (label, level) in enumerate(song.levels):
                box = pygame.Rect(x + i * (box_w + px(6)), boxes_top, box_w, px(66))
                song_view.level_box(screen, text, box, level, song_view.diff_color(i, label),
                                    ui.TITLE)  # fmt: skip
                name = text.fit(label.upper(), ui.CAPTION, box_w, True)
                text.draw(screen, name, ui.CAPTION, (box.centerx, box.bottom + px(10)), ui.TEXT,
                          "center", display=True)  # fmt: skip
        self._draw_button(song, button)

    def _draw_choice(self, rect: pygame.Rect, found: furukon.Contents) -> None:
        """Two buttons, with the video and without, each saying its size."""
        screen, text, px = self.screen, self.text, self.px
        half = (rect.w - px(12)) // 2
        for i, (with_video, words, size) in enumerate(
            ((True, "WITH VIDEO", found.total), (False, "NO VIDEO", found.lean))
        ):
            box = pygame.Rect(rect.left + i * (half + px(12)), rect.top, half, rect.h)
            chosen = with_video == self.want_video
            color = art.ORANGE if chosen else art.BLUE
            art.button(screen, box, color, text.scale, lit=chosen, skew=12)
            text.draw(screen, words, ui.CAPTION, (box.centerx, box.top + box.h * 0.3), ui.TEXT,
                      "center", display=True)  # fmt: skip
            ui.fancy(text, screen, f"{size / 1e6:.0f} MB", ui.TITLE,
                     (box.centerx, box.top + box.h * 0.68), ui.CHROME_FILL, "center")  # fmt: skip
            self.zones.add(box, "get video" if with_video else "get lean")

    def _draw_button(self, song: furukon.Song, rect: pygame.Rect) -> None:
        screen, text, px = self.screen, self.text, self.px
        job = self.download
        if job is not None and not job.done and job.song == song:
            pygame.draw.rect(screen, art.INK, rect, border_radius=px(8))
            fill = rect.inflate(-px(8), -px(8))
            fill.w = max(px(4), round(fill.w * job.fraction))
            pygame.draw.rect(screen, art.GOLD, fill, border_radius=px(6))
            done = job.bytes_done / 1e6
            words = f"{done:.0f} of {job.total / 1e6:.0f} MB" if job.total else f"{done:.0f} MB"
            if job.total and job.bytes_done >= job.total:
                words = "UNPACKING"
            ui.fancy(text, screen, words, ui.TITLE, rect.center, ui.CHROME_FILL, "center")
            return
        if self.has(song):
            art.button(screen, rect, art.GREEN, text.scale, skew=18)
            ui.fancy(text, screen, "IN YOUR SONGS", ui.TITLE, rect.center, ui.CHROME_FILL, "center")
            return
        inside = self._contents.get(song.drive_id)
        found = inside.value if inside is not None and inside.done else None
        if found is not None and found.video:
            self._draw_choice(rect, found)
            return
        art.button(screen, rect, art.ORANGE, text.scale, lit=True, skew=18)
        words = "DOWNLOAD"
        if found is not None and found.total:
            words += f"   {found.total / 1e6:.0f} MB"
        ui.fancy(text, screen, words, ui.TITLE, rect.center, ui.CHROME_FILL, "center")
        self.zones.add(rect, "get")
