"""The game plays chosen drums, to learn one limb at a time."""

import queue

import numpy as np
import pygame
import pytest

from drumgame import history
from drumgame.chart.demo import rock_beat
from drumgame.config import load_config
from drumgame.game.audio import AudioEngine
from drumgame.game.display import open_display
from drumgame.game.judge import Judgement
from drumgame.game.screens.play import PlayScreen
from drumgame.input.events import HitEvent
from drumgame.input.keyboard_in import KeyboardInput


@pytest.fixture(autouse=True)
def headless(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    pygame.init()
    yield
    pygame.quit()


def make(**kwargs):
    hits: queue.Queue = queue.Queue()
    screen = PlayScreen(
        open_display(1280, 720, False), rock_beat(), load_config(), hits,
        KeyboardInput(hits, {pygame.K_d: "snare"}), "test", True, **kwargs,
    )  # fmt: skip
    screen.start()
    return screen


def key(code):
    return pygame.event.Event(pygame.KEYDOWN, key=code, mod=0, repeat=False, scancode=0)


def hand_over(screen, *lanes):
    screen.toggle_pause()
    screen.open_auto()
    for lane in lanes:
        screen._toggle_auto(lane, 0.0)
    screen.close_auto(keep=True)


def test_its_notes_are_neither_scored_nor_missed():
    screen = make()
    total = screen.judge.stats.total
    kicks = sum(n.lane == "kick" for n in screen.notes)
    hand_over(screen, "kick")
    assert screen.judge.stats.total == total - kicks
    screen._play_auto(screen.end_time, 0.0)
    screen.judge.update(screen.end_time)
    assert screen.judge.stats.miss == total - kicks
    assert screen.judge.stats.score == 0
    assert screen.used_practice and screen.practising and not screen.can_export


def test_hitting_its_pad_costs_nothing():
    screen = make()
    hand_over(screen, "snare")
    screen.hits.put(HitEvent(lane="snare", velocity=100, time=0.0, source="midi"))
    screen._drain_hits(0.0)
    assert screen.judge.stats.stray == 0 and not screen.recorded


def test_the_card_takes_drum_keys_and_the_mouse():
    screen = make()
    screen.open_auto()
    assert screen.picking is None  # only from pause
    screen.toggle_pause()
    assert screen._practice_key(pygame.K_a) and screen.picking == set()
    assert screen._auto_event(key(pygame.K_d))
    screen._drain_hits(0.0)
    assert screen.picking == {"snare"}
    screen._toggle_auto("snare", 0.0)  # a rattle
    screen.draw(0.0, 0.0)
    rect, lane = screen._pick_rows[0]
    screen._auto_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=rect.center))
    assert screen.picking == {"snare", lane}
    screen._auto_event(key(pygame.K_ESCAPE))
    assert screen.picking is None and not screen.auto
    screen.open_auto()
    screen._toggle_auto("hihat", 1.0)
    screen._auto_event(key(pygame.K_RETURN))
    assert screen.auto == {"hihat"}
    screen.draw(0.0, 0.0)


def test_the_history_leaves_its_drums_out():
    past = history.History(None, "x")
    screen = make(past=past)
    hand_over(screen, "kick")
    note = next(n for n in screen.notes if n.lane == "hihat")
    screen._judge_hit("hihat", note.time, 0.0)
    screen._play_auto(screen.end_time, 0.0)
    screen.judge.update(screen.end_time)
    screen._keep_run(complete=True)
    (letters,) = past.recent()
    for n, letter in zip(screen.notes, letters, strict=True):
        assert (letter == history.UNPLAYED) is (n.lane == "kick")


def test_its_drums_are_mixed_into_the_song():
    engine = AudioEngine(44100, 256)
    screen = make(audio=engine)
    before = len(engine.program), np.abs(engine.program.astype(int)).sum()
    hand_over(screen, "kick")
    kick = next(n for n in screen.notes if n.lane == "kick")
    at = round((kick.time + screen.lead_in) * 44100)
    assert engine.program[at : at + 2000].any()
    assert np.abs(engine.program.astype(int)).sum() > before[1]


def test_a_drum_the_game_plays_says_auto():
    screen = make()
    hand_over(screen, "kick")
    screen._play_auto(screen.end_time, 5.0)
    highway = screen.highway
    assert highway.autos == {"kick": 5.0}
    said = []
    real = highway._popup
    highway._popup = lambda j, *a: said.append(j) or real(j, *a)
    highway.register("kick", Judgement.STRAY, 5.01)  # playing along keeps the word
    screen.draw(0.0, 5.05)
    assert said and set(said) == {None}
    screen.start()
    assert not highway.autos
