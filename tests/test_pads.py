"""Menus from the kit, and favourite songs."""

import queue
from pathlib import Path

import pygame
import pytest

from drumgame.favourites import Favourites
from drumgame.game import pads
from drumgame.game.display import open_display
from drumgame.input.events import HitEvent
from drumgame.lanes import LANES
from drumgame.library import ChartEntry, SongEntry
from drumgame.songlist import sort_songs


@pytest.fixture(autouse=True)
def headless(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    pygame.init()
    open_display(640, 360, False)
    pygame.event.clear()
    yield
    pads.PADS.queue = None
    pygame.quit()


def keys_posted():
    return [e.key for e in pygame.event.get(pygame.KEYDOWN)]


def hit(lane, source="midi", velocity=80):
    return HitEvent(0.0, lane, velocity, source)


def make_pads():
    kit = pads.Pads()
    kit.queue = queue.Queue()
    return kit


def test_every_key_names_a_real_lane_and_key():
    for table in (pads.MENU_KEYS, pads.SONG_KEYS, pads.DRILL_KEYS, pads.DOWNLOAD_KEYS):
        assert set(table) <= set(LANES)
        assert all(pads.pointer.key_event(name) for name in table.values())


def test_hits_count_only_once_the_screen_has_been_up_a_moment():
    kit, screen = make_pads(), object()
    kit.queue.put(hit("snare"))
    kit.tick(screen, pads.MENU_KEYS, 10.0)
    assert keys_posted() == []
    for now in (10.2, 10.4, 10.65):
        kit.tick(screen, pads.MENU_KEYS, now)
    kit.queue.put(hit("tom_mid"))
    kit.queue.put(hit("snare"))  # in the same frame: dropped, the screen may change
    kit.tick(screen, pads.MENU_KEYS, 10.66)
    assert keys_posted() == [pygame.K_DOWN]


def test_a_new_screen_or_a_return_to_one_waits_again():
    kit, first, second = make_pads(), object(), object()
    kit.tick(first, pads.MENU_KEYS, 1.0)
    for screen, now in ((second, 1.1), (second, 5.0)):
        kit.queue.put(hit("snare"))
        kit.tick(screen, pads.MENU_KEYS, now)
    assert keys_posted() == []


def test_soft_hits_keys_and_unused_pads_do_nothing():
    kit, screen = make_pads(), object()
    kit.tick(screen, pads.MENU_KEYS, 1.0)
    kit._seen = 2.0
    for h in (hit("snare", velocity=5), hit("snare", source="keyboard"), hit("kick")):
        kit.queue.put(h)
    kit.tick(screen, pads.MENU_KEYS, 2.0)
    assert keys_posted() == []


def test_a_screen_without_pad_keys_leaves_the_hits_for_the_game():
    kit = make_pads()
    kit.queue.put(hit("snare"))
    kit.tick(object(), None, 1.0)
    assert kit.queue.qsize() == 1


def song(title, folder):
    return SongEntry(title, "", (ChartEntry("Basic", Path(folder) / "a.dtx", 10),), Path(folder))


def test_favourites_are_remembered_and_sort_first(tmp_path):
    a, b = song("A", tmp_path / "a"), song("B", tmp_path / "b")
    marks = Favourites()
    assert marks.toggle(b.charts[0].path)
    again = Favourites()
    assert again.has(b.charts[0].path) and not again.has(a.charts[0].path)
    order = sort_songs([a, b], "Favourite", lambda s: None, lambda s: again.has(s.charts[0].path))
    assert [s.title for s in order] == ["B", "A"]
    assert not again.toggle(b.charts[0].path) and not Favourites().has(b.charts[0].path)


def test_a_broken_file_starts_empty(tmp_path):
    path = tmp_path / "f.json"
    path.write_text("{")
    assert not Favourites(path).has(None)


def test_f2_marks_the_chosen_song_and_draws_its_star(tmp_path):
    from drumgame.config import load_config
    from drumgame.game.screens.menu import MenuScreen
    from drumgame.scores import Scores

    songs = [song("A", tmp_path / "a"), song("B", tmp_path / "b")]
    menu = MenuScreen(open_display(1280, 720, False), load_config(), songs, Scores())
    menu.move(1)
    pygame.event.post(pads.pointer.key_event("F2"))
    menu.run(max_seconds=0.1)
    assert menu.is_favourite(songs[1])
    menu.set_sort("Favourite")
    assert menu.songs[0].title == "B" and menu.song.title == "B"
    menu.draw(1.0)


@pytest.mark.parametrize("state, lane, key", [
    ("paused", "snare", pygame.K_RETURN), ("paused", "crash_l", pygame.K_ESCAPE),
    ("done", "crash_l", pygame.K_ESCAPE), ("paused", "kick", None),
])  # fmt: skip
def test_the_pause_card_and_results_answer_the_pads(state, lane, key):
    from test_auto_play import make

    screen = make()
    screen.toggle_pause()
    if state == "done":
        screen.finished = True
    screen._watch_pads(10.0)
    screen._pad_menu(hit(lane), 10.1)  # too soon
    screen._pad_menu(hit(lane), 13.0)
    assert keys_posted() == ([key] if key else [])


def test_nothing_is_posted_while_the_song_plays():
    from test_auto_play import make

    screen = make()
    screen._watch_pads(10.0)
    screen._pad_menu(hit("crash_l"), 20.0)
    assert keys_posted() == []
