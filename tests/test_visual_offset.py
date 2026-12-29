"""The visual offset moves what is drawn and leaves the judging alone."""

import queue

import pygame
import pytest

from drumgame import saved
from drumgame.chart.demo import rock_beat
from drumgame.config import load_config
from drumgame.game.calibration import Calibration
from drumgame.game.display import open_display
from drumgame.game.screens.calibrate import CalibrateScreen
from drumgame.game.screens.play import PlayScreen
from drumgame.input.keyboard_in import KeyboardInput
from drumgame.settings import Settings


@pytest.fixture(autouse=True)
def headless(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    pygame.init()
    yield
    pygame.quit()


def make(kind):
    hits: queue.Queue = queue.Queue()
    args = (open_display(1280, 720, False), load_config(), hits, KeyboardInput(hits, {}))
    if kind is PlayScreen:
        return PlayScreen(args[0], rock_beat(), args[1], hits, args[3], "test", True)
    return CalibrateScreen(*args, "test", True)


def test_it_is_saved_loaded_and_edited():
    assert load_config().visual_offset_s == 0.0
    values = Settings.from_config(load_config())
    before = values.copy()
    values.step_visual_offset(1, big=True)
    assert values.changes(before) == {"video": {"visual_offset_ms": 10}}
    saved.save(values.changes(before))
    assert load_config().visual_offset_s == pytest.approx(0.010)
    assert load_config().audio_offset_s == 0.0
    for _ in range(100):
        values.step_visual_offset(-1, big=True)
    assert values.visual_offset_ms == -500


@pytest.mark.parametrize("bad", ["40", True, 9000])
def test_a_nonsense_saved_value_is_ignored(bad):
    saved.save({"video": {"visual_offset_ms": bad}})
    assert load_config().visual_offset_s == 0.0


@pytest.mark.parametrize("rate", [1.0, 0.5])
def test_only_the_drawing_moves(monkeypatch, rate):
    saved.save({"video": {"visual_offset_ms": 80}})
    screen = make(PlayScreen)
    screen.clock.rate = rate
    drawn = []
    monkeypatch.setattr(screen.highway, "draw", lambda s, now, *a: drawn.append(now))
    screen.draw(2.0, 0.0)
    assert drawn == [pytest.approx(2.0 + 0.080 * rate)]  # in song time
    assert screen.clock.offset_s == 0.0  # what hits are judged with


def passed(screen, late_s):
    """Finish the current pass with every click hit `late_s` late."""
    from drumgame.game.calibration import analyze

    hits = [c + late_s for c in screen.click_times]
    screen.result = analyze(screen.click_times, hits, screen.first_counted)


def test_the_screen_pass_follows_the_sound_pass():
    screen = make(CalibrateScreen)
    screen.start()
    screen.measure_screen()  # nothing to keep yet
    assert not screen.measuring_screen
    passed(screen, 0.030)
    screen.draw(0.0)
    screen.measure_screen()
    assert screen.measuring_screen and screen.accepted and screen.result is None
    screen.draw(-1.0)
    screen.draw(3.0)
    passed(screen, 0.075)
    screen.draw(30.0)
    screen._keep()
    assert screen.visual_offset_ms == 75
    assert screen.sound_result is not None and screen.sound_result.offset_ms == -30


def key(k):
    pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=k, mod=0, unicode=""))


def test_leaving_the_screen_pass_keeps_only_the_sound_result():
    screen = make(CalibrateScreen)
    sound = Calibration(-30, 30.0, 4.0, 30, True)

    def finished_sound_pass():
        screen.result = sound
        key(pygame.K_v)
        key(pygame.K_ESCAPE)

    start = screen.start

    def start_then_play():
        start()
        screen.start = start
        finished_sound_pass()

    screen.start = start_then_play
    result, accepted = screen.run(max_seconds=2)
    assert (result, accepted, screen.visual_offset_ms) == (sound, True, None)


def test_saving_both_numbers():
    from drumgame.main import save_calibration

    save_calibration(-30, 75)
    assert load_config().visual_offset_s == pytest.approx(0.075)
    save_calibration(-20, None)  # sound only: the screen number stays
    config = load_config()
    assert (config.audio_offset_s, config.visual_offset_s) == pytest.approx((-0.020, 0.075))
