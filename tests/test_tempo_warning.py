import queue
from dataclasses import replace

import pytest

from drumgame.chart.timing import tempo_warnings


def test_only_changes_you_would_feel_are_announced():
    times = [0.0, 10.0, 20.0, 30.0, 30.1, 40.0]
    bpms = [120.0, 121.0, 140.0, 600.0, 140.0, 100.0]
    assert tempo_warnings(times, bpms) == [(20.0, 120.0, 140.0), (40.0, 140.0, 100.0)]
    assert tempo_warnings([], []) == []


def test_a_slow_ramp_is_announced_as_it_adds_up():
    times = [float(i * 2) for i in range(6)]
    bpms = [100.0, 101.0, 102.0, 103.0, 104.0, 106.0]
    assert [new for _, _, new in tempo_warnings(times, bpms)] == [103.0, 106.0]


@pytest.fixture
def screen_for(monkeypatch):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    import pygame

    from drumgame.chart.demo import rock_beat
    from drumgame.chart.model import TempoEvent
    from drumgame.config import load_config
    from drumgame.game.display import open_display
    from drumgame.game.screens.play import PlayScreen
    from drumgame.input.keyboard_in import KeyboardInput

    pygame.init()

    def build():
        chart = rock_beat(bars=4, bpm=120)
        bar = chart.resolution * 4
        chart = replace(chart, tempos=[TempoEvent(0, 120), TempoEvent(2 * bar, 150)])  # at 4 s
        hits = queue.Queue()
        return PlayScreen(
            open_display(800, 450, False), chart, load_config(), hits,
            KeyboardInput(hits, {}), "t",
        )  # fmt: skip

    return build


def test_the_last_bar_counts_down(screen_for):
    screen = screen_for()
    assert screen.tempo_ahead(1.9) is None
    assert screen.tempo_ahead(2.1) == (4, 120, 150)
    assert screen.tempo_ahead(3.9) == (1, 120, 150)
    assert screen.tempo_ahead(4.0) is None
    screen.draw(2.5, 0.0)


def test_it_can_be_switched_off(screen_for, monkeypatch):
    monkeypatch.setenv("DRUMGAME_TEMPO_WARNING", "0")
    assert screen_for().tempo_ahead(2.1) is None
