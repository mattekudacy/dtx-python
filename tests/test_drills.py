"""Drills, grouped."""

import queue

import pygame
import pytest

from drumgame.chart.warmups import BAR, DRILLS, EXERCISES, GROUPS, build
from drumgame.config import load_config
from drumgame.game.display import open_display
from drumgame.game.screens.play import PlayScreen
from drumgame.game.screens.warmup import WarmupScreen
from drumgame.input.keyboard_in import KeyboardInput
from drumgame.lanes import LANES


@pytest.fixture(autouse=True)
def headless(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    pygame.init()
    yield
    pygame.quit()


@pytest.mark.parametrize("drill", DRILLS, ids=lambda d: d.name)
def test_each_drill_is_well_formed(drill):
    for bar in drill.pattern:
        for lane, steps in bar.items():
            assert lane in LANES and BAR % len(steps) == 0 and set(steps) <= set("xo.")
    chart = build(drill.name)
    assert chart.notes and max(n.tick for n in chart.notes) < drill.bars * BAR
    assert len({(n.tick, n.lane) for n in chart.notes}) == len(chart.notes)
    assert drill.bars % len(drill.pattern) == 0  # ends on the fill, not before it


def test_names_are_unique_and_every_group_has_some():
    assert len({e.name for e in EXERCISES}) == len(EXERCISES)
    assert {e.group for e in EXERCISES} == set(GROUPS)


def test_tab_and_clicks_change_the_group():
    screen = WarmupScreen(open_display(640, 360, False), load_config())
    for group in range(len(GROUPS)):
        screen.show_group(group)
        screen.draw(0.0)
        assert screen.exercise.group == GROUPS[group]
    screen.show_group(len(GROUPS))  # round to the first
    screen.move(-1)
    assert screen.choice()[0] == "Timing test"


def hands(name, lane=None):
    return "".join(n.hand for n in build(name, bars=1).notes if lane in (None, n.lane))


def test_snare_drills_follow_their_sticking():
    assert hands("Double strokes").startswith("RRLLRRLL")
    assert hands("Paradiddles").startswith("RLRRLRLL")
    assert hands("Single stroke four") == "RLRLLRLR"
    assert hands("Five stroke roll") == "RRLLRLLRRL"


def test_grooves_and_fills_keep_time_with_the_right():
    assert set(hands("Basic rock", "hihat")) == {"R"}
    assert set(hands("Basic rock", "snare")) == {"L"}
    assert hands("Basic rock", "kick") == ""  # feet get none
    toms = [n.hand for n in build("Around the toms").notes if 3 * BAR <= n.tick < 4 * BAR]
    assert "".join(toms) == "RL" * 8


def test_hands_survive_to_the_screen_and_draw():
    hits: queue.Queue = queue.Queue()
    screen = PlayScreen(
        open_display(1280, 720, False), build("Basic rock"), load_config(), hits,
        KeyboardInput(hits, {}), "test", True,
    )  # fmt: skip
    screen.start()
    assert {n.hand for n in screen.highway.notes} == {"R", "L", ""}
    screen.draw(screen.highway.notes[0].time - 0.5, 1.0)
