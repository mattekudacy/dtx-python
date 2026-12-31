"""The results screen offers to correct a steady early or late habit."""

import queue

import pygame
import pytest

from drumgame import saved
from drumgame.chart.demo import rock_beat
from drumgame.config import load_config
from drumgame.game.calibration import suggest_shift
from drumgame.game.display import open_display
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


def finished(late_s=0.025, midi=False):
    """A run that hit every note `late_s` after it."""
    hits: queue.Queue = queue.Queue()
    screen = PlayScreen(
        open_display(1280, 720, False), rock_beat(), load_config(), hits,
        KeyboardInput(hits, {}), "test", midi,
    )  # fmt: skip
    screen.start()
    for note in screen.notes:
        screen._judge_hit(note.lane, note.time + late_s, 0.0)
    screen.finished, screen._finish_wall = True, None
    return screen


def test_a_steady_habit_is_corrected_against_it():
    assert suggest_shift([0.025] * 30) == -25
    assert suggest_shift([-0.018] * 30) == 18


@pytest.mark.parametrize(
    "deltas",
    [[0.025] * 19, [0.009] * 30, [-0.08, 0.12] * 15],
    ids=["few hits", "on the beat", "uneven"],
)
def test_nothing_is_suggested_without_a_habit(deltas):
    assert suggest_shift(deltas) is None


def test_o_saves_the_offset_and_o_again_puts_it_back():
    screen = finished()
    before = round(screen.config.audio_offset_s * 1000)
    assert "O fix 25 ms late timing" in screen._results_hints()
    screen.toggle_offset_fix()
    assert saved.load_saved(saved.saved_path())["audio"]["offset_ms"] == before - 25
    assert screen.clock.offset_s == pytest.approx((before - 25) / 1000)
    assert screen.offset_saved and "O undo timing fix" in screen._results_hints()
    screen.draw(screen.finish_time, 100.0)
    screen.toggle_offset_fix()
    assert saved.load_saved(saved.saved_path())["audio"]["offset_ms"] == before
    assert load_config().audio_offset_s == pytest.approx(before / 1000)


def test_a_practice_run_is_not_used():
    screen = finished()
    screen.used_practice = True
    assert screen.offset_shift is None
    screen.toggle_offset_fix()
    assert not screen.offset_saved


@pytest.mark.parametrize(("midi", "offered"), [(True, False), (False, True)])
def test_keys_played_beside_a_kit_spoil_the_reading(midi, offered):
    screen = finished(midi=midi)
    screen.finished = False
    screen.hits.put(HitEvent(lane="snare", velocity=100, time=0.0, source="keyboard"))
    screen._drain_hits(0.0)
    screen.finished = True
    assert (screen.offset_shift is not None) is offered
