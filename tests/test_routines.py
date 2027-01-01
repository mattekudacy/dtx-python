import queue

import pytest

from drumgame.chart.model import TimedNote
from drumgame.game import routines as r

BARS = [float(2 * i) for i in range(8)]


def bar(i, *lanes):
    return [TimedNote(2.0 * i + n * 0.25, lane) for n, lane in enumerate(lanes)]


def song():
    rock = ("kick", "hihat", "snare", "hihat", "kick", "hihat", "snare", "hihat")
    ride = ("kick", "ride", "snare", "ride", "kick", "ride", "snare", "ride")
    fill = ("tom_hi", "tom_hi", "tom_mid", "tom_floor")
    notes = []
    for i, what in enumerate((rock, rock, rock, fill, ride, ride, ride, ride)):
        notes += bar(i, *what)
    return notes


def test_fills_and_changes_are_found():
    bars = r.bar_contents(song(), BARS)
    assert r.find_fills(bars) == [3]
    assert r.find_changes(bars) == [4]


def test_the_four_modes():
    build, fills, changes, watch = r.routines(song(), BARS)
    assert build.span == (0, 0)
    build.record(False)
    build.record(True)
    assert build.span == (0, 1) and "2 of 8" in build.describe()
    for _ in range(20):
        build.record(True)
    assert build.span == (0, 7)
    assert fills.spans == [(2, 3)] and changes.spans == [(3, 4)]
    changes.record(True)
    assert changes.at == 0 and "1 of 1" in changes.describe()
    assert watch.watching and "watch" in watch.describe()
    watch.record(True)
    assert not watch.watching and watch.span == (0, 1)
    watch.record(False)
    assert watch.watching and watch.span == (0, 1)
    watch.record(True)
    watch.record(True)
    assert watch.span == (2, 3)


def test_named_sections_and_a_marked_stretch():
    titles = [m.title for m in r.routines(song(), BARS, [0.0, 8.0], (0, 1))]
    assert titles == ["Build up", "Watch then play"]
    modes = r.routines(song(), BARS, [0.0, 2.0])
    assert modes[2].spans == [(0, 1)]
    assert r.routines([], BARS) == []


@pytest.fixture
def screen(monkeypatch):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    import pygame

    from drumgame.chart.demo import rock_beat
    from drumgame.config import load_config
    from drumgame.game.audio import AudioEngine
    from drumgame.game.display import open_display
    from drumgame.game.screens.play import PlayScreen
    from drumgame.input.keyboard_in import KeyboardInput

    pygame.init()
    config = load_config()
    hits = queue.Queue()
    return PlayScreen(
        open_display(800, 450, False), rock_beat(bars=4), config, hits,
        KeyboardInput(hits, {}), "t", False, AudioEngine(config.sample_rate),
    )  # fmt: skip


def finish_pass(screen):
    screen._check_practice(0.0, screen.practice.window[1])


def test_m_steps_through_the_modes_and_off_again(screen):
    import pygame

    screen.start()
    screen.toggle_pause()
    seen = []
    for _ in range(8):
        assert screen._practice_key(pygame.K_m)
        assert screen.paused
        screen.draw(screen.clock.now(), 0.0)
        if screen.routine is None:
            break
        seen.append(screen.routine.title)
    assert seen[0] == "Build up" and seen[-1] == "Watch then play"
    assert not screen.auto and screen.practice.window is None


def test_watching_hands_the_drums_to_the_game_and_back(screen):
    screen.auto = {"kick"}
    screen.start()
    while screen.routine is None or not screen.routine.watching:
        screen.next_routine()
    assert screen.auto == set(screen.layout.lanes) and screen.judge.stats.total == 0
    finish_pass(screen)
    assert screen.auto == {"kick"} and screen.judge.stats.total > 0
    finish_pass(screen)  # nothing was hit: watch it again
    assert screen.routine.watching and screen.routine.at == 0


def test_a_clean_pass_adds_a_bar_and_the_loop_keys_take_over(screen):
    import pygame

    screen.start()
    screen.next_routine()
    first = screen.practice.window
    screen.judge.stats.perfect = screen.judge.stats.total
    finish_pass(screen)
    assert screen.practice.window[1] > first[1]
    screen._practice_key(pygame.K_3)
    assert screen.routine is None and screen.practice.window is None


def test_the_modes_can_be_switched_off(screen, monkeypatch):
    monkeypatch.setenv("DRUMGAME_PRACTICE_MODES", "0")
    screen.next_routine()
    assert screen.routine is None
