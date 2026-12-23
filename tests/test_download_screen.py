"""The Get songs screen, driven with a stand-in source."""

from __future__ import annotations

import io
import os
import threading
import time
import wave

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import numpy as np
import pygame
import pytest

from drumgame.config import load_config
from drumgame.game import menu_music
from drumgame.game.screens.download import DownloadScreen
from drumgame.importer import ImportResult
from drumgame.sources import furukon

SONGS = [
    furukon.Song(
        f"ID{i}", f"{i:03d} - Song {i}", f"Song {i}", "Band", "OP | link",
        (("Basic", 21), ("Extreme", 74)), "banner.png", "preview.wav",
    )
    for i in range(1, 13)
]  # fmt: skip


def picture() -> bytes:
    out = io.BytesIO()
    pygame.image.save(pygame.Surface((8, 8)), out, "banner.png")
    return out.getvalue()


def clip() -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(2)
        f.setsampwidth(2)
        f.setframerate(44100)
        f.writeframes(np.zeros((200, 2), np.int16).tobytes())
    return out.getvalue()


class Source:
    """What the screen asks of a source."""

    Song = furukon.Song
    search = staticmethod(furukon.search)
    sort = staticmethod(furukon.sort)
    SORT_MODES = furukon.SORT_MODES
    load_record = staticmethod(furukon.load_record)
    save_record = staticmethod(furukon.save_record)
    installed = staticmethod(furukon.installed)

    def __init__(self, cached=(), fresh=SONGS, error: str = "") -> None:
        self.cached, self.fresh, self.error = list(cached), fresh, error
        self.gate = threading.Event()
        self.gate.set()

    def default_dir(self):
        raise AssertionError("tests pass their own folder")

    def cached_catalog(self, folder):
        return self.cached

    def refresh_catalog(self, folder):
        if self.error:
            raise furukon.SourceError(self.error)
        return list(self.fresh)

    def fetch(self, url):
        return picture() if url.endswith(".png") else clip()

    video_bytes = 0

    def contents_of(self, song):
        return furukon.Contents(12_000_000 + self.video_bytes, self.video_bytes)

    def install(self, song, songs_dir, progress, cancelled, record_dir, video=True):
        self.asked_video = video
        progress(5, 10)
        while not self.gate.wait(0.01):
            if cancelled():
                raise furukon.Cancelled("download cancelled")
        folder = songs_dir / song.folder
        folder.mkdir(parents=True)
        record = furukon.load_record(record_dir)
        record["songs"][song.drive_id] = [folder.name]
        furukon.save_record(record, record_dir)
        return ImportResult("x.zip", [folder])


class Audio:
    sample_rate = 44100

    def __init__(self) -> None:
        self.playing = False
        self.at_end = False

    def load(self, program, lead_in):
        pass

    def play(self):
        self.playing = True

    def stop(self):
        self.playing = False


@pytest.fixture(autouse=True)
def display():
    pygame.init()
    yield
    menu_music.MUSIC.hold = False
    pygame.quit()


def make(tmp_path, source=None, audio=None, size=(1280, 720)):
    surface = pygame.display.set_mode(size)
    return DownloadScreen(
        surface,
        load_config(),
        tmp_path / "songs",
        audio,
        tmp_path / "data",
        source or Source(SONGS),
    )


def key(k, ch=""):
    return pygame.event.Event(pygame.KEYDOWN, key=k, unicode=ch, mod=0, scancode=0)


def click(screen, tag, button=1):
    rect = screen.zones.find(tag)
    return pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=button, pos=rect.center)


def step(screen, wall=None):
    wall = time.perf_counter() if wall is None else wall
    screen.update(wall)
    screen.draw(wall)


def settle(screen, job):
    job.wait()
    step(screen)


def test_the_note_about_rights_is_asked_once(tmp_path):
    screen = make(tmp_path)
    step(screen)
    screen.handle(key(pygame.K_RETURN))
    assert screen.asking and screen.download is None
    screen.draw(0.0)
    screen.handle(key(pygame.K_ESCAPE))
    assert not screen.asking and not furukon.load_record(tmp_path / "data")["agreed"]
    screen.handle(key(pygame.K_RETURN))
    screen.handle(key(pygame.K_RETURN))
    assert furukon.load_record(tmp_path / "data")["agreed"]
    settle(screen, screen.download)
    assert screen.added == 1 and screen.has(SONGS[0])
    screen.handle(key(pygame.K_RETURN))  # already there: nothing starts
    assert screen.download is None and "already" in screen.notice[0]
    screen.close()


def test_one_download_at_a_time_and_esc_cancels(tmp_path):
    source = Source(SONGS)
    source.gate.clear()
    screen = make(tmp_path, source)
    screen.record["agreed"] = True
    step(screen)
    screen.handle(click(screen, "get"))
    job = screen.download
    step(screen)
    screen.handle(key(pygame.K_DOWN))
    screen.handle(key(pygame.K_RETURN))
    assert screen.download is job and "One song" in screen.notice[0]
    screen.handle(key(pygame.K_UP))
    step(screen)
    assert job.fraction == 0.5
    assert screen.handle(key(pygame.K_ESCAPE))
    settle(screen, job)
    assert screen.download is None and screen.added == 0
    assert screen.notice[0] == "Download cancelled."
    screen.close()


def test_typing_searches_and_esc_clears_before_leaving(tmp_path):
    screen = make(tmp_path)
    for ch in "song 12":
        screen.handle(key(ord(ch), ch))
    assert [s.title for s in screen.songs] == ["Song 12"]
    screen.handle(key(pygame.K_BACKSPACE))
    assert len(screen.songs) == 4  # "song 1": 1, 10, 11, 12
    screen.handle(key(ord("z"), "z"))
    step(screen)
    assert screen.song is None
    screen.handle(key(pygame.K_RETURN))
    assert not screen.asking
    assert screen.handle(key(pygame.K_ESCAPE)) and len(screen.songs) == 12
    assert not screen.handle(key(pygame.K_ESCAPE))


def test_mouse_keys_and_wheel_move_through_the_list(tmp_path):
    screen = make(tmp_path)
    step(screen)
    screen.handle(click(screen, ("song", 2)))
    assert screen.selected == 2
    screen.handle(key(pygame.K_PAGEDOWN))
    screen.handle(pygame.event.Event(pygame.MOUSEWHEEL, y=-9, x=0))
    assert screen.selected == len(SONGS) - 1
    step(screen)
    assert not screen.handle(click(screen, "back"))
    assert not screen.handle(pygame.event.Event(pygame.QUIT))
    assert screen.quit_requested


def test_resting_on_a_song_brings_its_art_size_and_preview(tmp_path):
    audio = Audio()
    screen = make(tmp_path, audio=audio)
    start = time.perf_counter()
    step(screen, start)
    assert not screen._banners
    step(screen, start + 1)
    for job in (screen._banners["ID1"], screen._contents["ID1"], screen._preview):
        job.wait()
    step(screen, start + 1.1)
    assert audio.playing and menu_music.MUSIC.hold
    audio.at_end = True
    step(screen, start + 1.2)
    screen.move(1)
    step(screen, start + 1.3)
    assert not audio.playing and not menu_music.MUSIC.hold
    screen.close()


def test_without_a_copy_it_says_loading_then_shows_the_list(tmp_path):
    screen = make(tmp_path, Source())
    assert screen.run(max_seconds=0.3) == 0
    assert len(screen.songs) == 12


@pytest.mark.parametrize(("cached", "words"), [((), "no network"), (SONGS, "from last time")])
def test_offline(tmp_path, cached, words):
    screen = make(tmp_path, Source(cached, error="no network"), size=(1024, 600))
    screen.run(max_seconds=0.3)
    assert words in screen.notice[0]
    screen.draw(0.0)
    assert len(screen.songs) == len(cached)


def test_tab_and_the_tabs_change_the_order_keeping_the_song(tmp_path):
    screen = make(tmp_path)
    step(screen)
    screen.move(2)
    chosen = screen.song
    screen.handle(key(pygame.K_TAB))
    assert screen.sort_mode == "Title" and screen.song == chosen
    assert [s.title for s in screen.songs[:3]] == ["Song 1", "Song 10", "Song 11"]
    step(screen)
    screen.handle(click(screen, ("sort", "Level")))
    step(screen)
    screen.handle(click(screen, "sort"))  # the Tab key cap, if the hints show
    assert screen.sort_mode == "Newest" and screen.song == chosen


def test_home_and_end(tmp_path):
    screen = make(tmp_path)
    screen.handle(key(pygame.K_END))
    assert screen.selected == len(SONGS) - 1
    screen.handle(key(pygame.K_HOME))
    assert screen.selected == 0


def test_a_cover_that_fails_is_asked_for_again(tmp_path):
    class Flaky(Source):
        calls = 0

        def fetch(self, url):
            self.calls += 1
            raise furukon.SourceError("hiccup")

    source = Flaky(SONGS)
    screen = make(tmp_path, source)
    start = time.perf_counter()
    step(screen, start)

    def rest(wall):
        step(screen, wall)
        screen._banners["ID1"].wait()

    rest(start + 1)
    step(screen, start + 1.1)  # notices the failure
    assert source.calls == 1
    for later in (5, 6, 10, 11, 20, 30):
        rest(start + later)
    assert source.calls == 3  # then it gives up
    screen.move(1)
    step(screen, start + 31)
    screen.move(-1)
    step(screen, start + 32)
    rest(start + 33)
    assert source.calls >= 4  # choosing it again starts over
    screen.close()


def mouse(kind, pos, **extra):
    return pygame.event.Event(kind, pos=pos, **extra)


def test_the_slider_can_be_dragged_and_clicked(tmp_path):
    screen = make(tmp_path)
    step(screen)
    track, thumb = screen._track, screen._thumb
    assert track.h > thumb.h > 0
    screen.handle(mouse(pygame.MOUSEBUTTONDOWN, thumb.center, button=1))
    assert screen.selected == 0  # taking hold of the thumb moves nothing
    screen.handle(mouse(pygame.MOUSEMOTION, (0, track.bottom + 200), rel=(0, 0), buttons=(1,)))
    assert screen.selected == len(SONGS) - 1
    step(screen, time.perf_counter() + 5)
    assert not screen._contents  # nothing is fetched for songs dragged past
    screen.handle(mouse(pygame.MOUSEBUTTONUP, thumb.center, button=1))
    screen.handle(mouse(pygame.MOUSEMOTION, track.midtop, rel=(0, 0), buttons=(0,)))
    assert screen.selected == len(SONGS) - 1  # let go
    step(screen)
    screen.handle(mouse(pygame.MOUSEBUTTONDOWN, (track.centerx, track.top + 1), button=1))
    assert screen.selected == 0


def test_no_slider_when_everything_fits(tmp_path):
    screen = make(tmp_path, Source(SONGS[:2]))
    step(screen)
    assert screen.zones.find("slider") is None


def test_the_panel_says_what_it_is_fetching(tmp_path):
    screen = make(tmp_path, audio=Audio())
    start = time.perf_counter()
    step(screen, start)
    assert screen._status(SONGS[0]) == ("Fetching song details...", True)
    step(screen, start + 1)
    screen._banners["ID1"].wait()
    screen._contents["ID1"].wait()
    screen._preview.wait()
    assert screen._status(SONGS[0]) == ("Loading preview...", True)
    step(screen, start + 1.1)
    assert screen._status(SONGS[0]) == ("Playing preview", False)
    screen.close()


@pytest.mark.parametrize("size", [(1280, 720), (1024, 600)])
def test_a_song_with_video_offers_both_downloads(tmp_path, size):
    source = Source(SONGS)
    source.video_bytes = 300_000_000
    screen = make(tmp_path, source, size=size)
    screen.record["agreed"] = True
    start = time.perf_counter()
    step(screen, start)
    step(screen, start + 1)
    screen._contents["ID1"].wait()
    step(screen, start + 1.1)
    screen.handle(key(pygame.K_RIGHT))
    assert not screen.want_video
    screen.handle(key(pygame.K_LEFT))
    assert screen.want_video
    step(screen, start + 1.2)
    screen.handle(click(screen, "get lean"))
    settle(screen, screen.download)
    assert source.asked_video is False
    screen.close()
