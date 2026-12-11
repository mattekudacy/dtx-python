import queue
import time

import numpy as np
import pytest

from drumgame.game.audio import AudioEngine
from drumgame.game.clock import SongClock
from drumgame.game.diagnostics import Diagnostics, spread
from drumgame.input.events import HitEvent

RATE = 8000


def test_spread():
    assert spread([]) is None
    s = spread([1.0, 2.0, 6.0])
    assert (s.mean, s.worst, s.count) == (3.0, 6.0, 3)


def test_frame_times_are_gaps_between_frames_and_the_first_has_no_gap():
    d = Diagnostics()
    assert d.lines(None)[0].startswith("frame  measuring")
    for i in range(10):
        d.frame(i * 0.020)
    d.frame(9 * 0.020 + 0.070)  # one slow frame: 70 ms after the last
    line = d.lines(None)[0]
    assert "worst" in line and " 70.0 worst" in line and "ms avg" in line


def test_input_delay_never_goes_negative_and_is_averaged():
    d = Diagnostics()
    assert d.lines(None)[-1] == "input  no hits yet"
    d.input_delay(0.002)
    d.input_delay(0.004)
    d.input_delay(-0.001)  # a stamp from a slightly different clock
    assert "(3 hits)" in d.lines(None)[-1]
    assert " 4.0 worst" in d.lines(None)[-1]


def test_without_audio_it_says_so_and_has_no_clock_line():
    d = Diagnostics()
    d.clock_error(0.001)
    lines = d.lines(None)
    assert "audio  off" in lines[1]
    assert not any(line.startswith("clock") for line in lines)


def test_toggle_and_reset():
    d = Diagnostics()
    assert not d.visible
    d.toggle()
    assert d.visible
    d.frame(1.0)
    d.frame(1.5)
    d.reset()
    assert d.lines(None)[0].startswith("frame  measuring")


def test_clock_records_how_far_it_was_from_the_sound_card():
    t = [100.0]
    clock = SongClock(time_fn=lambda: t[0])
    clock.start(0.0)
    assert clock.last_error_s == 0.0
    clock.observe(0.0, 99.9)  # locking on is not drift: it is not reported
    assert clock.last_error_s == 0.0
    clock.observe(1.0, 100.920)  # a late report: the earlier reading still wins
    assert clock.last_error_s == pytest.approx(0.0)
    clock.observe(2.0, 101.880)  # 20 ms earlier than the clock says: it is behind
    assert clock.last_error_s == pytest.approx(-0.020)


def engine_with_clock(t):
    eng = AudioEngine(RATE, 800, time_fn=lambda: t[0])
    eng.load(np.zeros((RATE, 2), dtype=np.int16), 0.0)
    eng.play()
    return eng


def test_engine_logs_callbacks_and_counts_late_ones():
    t = [0.0]
    eng = engine_with_clock(t)
    for _ in range(5):  # on time: every 100 ms for 800 frames at 8 kHz
        eng.render(800)
        t[0] += 0.100
    assert eng.late_callbacks == 0
    t[0] += 0.200  # the next one arrives two buffers late
    eng.render(800)
    assert eng.late_callbacks == 1
    log = eng.callback_log()
    assert len(log) == 6 and all(frames == 800 for _, _, frames in log)


def test_engine_overlay_lines_show_jitter_and_lateness():
    t = [0.0]
    eng = engine_with_clock(t)
    d = Diagnostics()
    for gap in (0.100, 0.100, 0.130, 0.100, 0.250, 0.100):
        eng.render(800)
        t[0] += gap
    eng.render(800)
    lines = d.lines(eng)
    joined = "\n".join(lines)
    assert "buffer 800 = 100.0 ms" in joined
    assert "late 1" in joined  # only the 250 ms gap passed 1.5 buffers
    assert " 150.0 worst" in joined  # that gap was 150 ms over what was expected
    assert "render uses" in joined


def test_lines_on_a_fresh_engine_do_not_fail():
    eng = AudioEngine(RATE, 800)
    assert Diagnostics().lines(eng)[1] == "audio  buffer 800 = 100.0 ms"


# -- on the play screen ---------------------------------------------------------


@pytest.fixture
def play(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    import pygame

    from drumgame.chart.demo import rock_beat
    from drumgame.config import load_config
    from drumgame.game.display import open_display
    from drumgame.game.screens.play import PlayScreen
    from drumgame.input.keyboard_in import KeyboardInput

    pygame.display.init()
    pygame.font.init()
    hits = queue.Queue()
    screen = PlayScreen(
        open_display(800, 450, False), rock_beat(bars=4, bpm=240), load_config(), hits,
        KeyboardInput(hits, {}), "t", False,
    )  # fmt: skip
    yield screen, hits, pygame
    pygame.quit()


def test_f3_shows_the_overlay_and_it_draws_over_the_highway(play):
    screen, _hits, pg = play
    screen.start()
    screen.draw(0.5, time.perf_counter())
    plain = pg.image.tobytes(screen.screen, "RGB")
    pg.event.post(pg.event.Event(pg.KEYDOWN, key=pg.K_F3, unicode="", mod=0))
    screen.run(max_seconds=0.2)
    assert screen.diagnostics.visible
    screen.draw(0.5, time.perf_counter())
    assert pg.image.tobytes(screen.screen, "RGB") != plain
    pg.event.post(pg.event.Event(pg.KEYDOWN, key=pg.K_F3, unicode="", mod=0))
    screen.run(max_seconds=0.2)
    assert not screen.diagnostics.visible  # and F3 again hides it


def test_the_screen_feeds_it_frames_and_hit_delays(play):
    screen, hits, _pg = play
    screen.start()
    hits.put(HitEvent(time.perf_counter() - 0.003, "snare", 100, "keyboard"))
    screen._drain_hits(time.perf_counter())  # run() would drop a hit made before the start
    screen.run(max_seconds=0.3)
    lines = screen.diagnostics.lines(None)
    assert "ms avg" in lines[0]  # frames were timed
    assert "(1 hits)" in lines[-1]
    assert 0.003 <= max(screen.diagnostics._input_s) < 0.2  # the delay was measured, not zero
