import random

import pytest

from drumgame.game.calibration import (
    analyze,
    pair_hits,
)
from drumgame.game.clock import SongClock

CLICKS = [i * (60 / 90) for i in range(40)]


def hits_at(delta_s, jitter_s=0.0, seed=1, clicks=CLICKS):
    rng = random.Random(seed)
    return [c + delta_s + rng.uniform(-jitter_s, jitter_s) for c in clicks]


def test_late_player_gets_a_negative_offset():
    r = analyze(CLICKS, hits_at(0.040, 0.008))
    assert r.reliable
    assert r.median_ms == pytest.approx(40, abs=4)
    assert r.offset_ms == -round(r.median_ms)
    assert r.offset_ms < 0


def test_early_player_gets_a_positive_offset():
    r = analyze(CLICKS, hits_at(-0.025, 0.005))
    assert r.reliable and r.offset_ms > 0


def test_offset_puts_the_player_on_the_beat_through_the_real_clock():
    """The sign convention must agree with SongClock, not just with itself."""
    r = analyze(CLICKS, hits_at(0.060, 0.004))
    clock = SongClock(offset_s=r.offset_ms / 1000, time_fn=lambda: 100.0)
    clock.start()
    song_time = clock.to_song_time(100.0 + CLICKS[10] + 0.060)  # a typical hit
    assert song_time == pytest.approx(CLICKS[10], abs=0.005)


def test_outliers_and_stray_hits_do_not_move_the_median():
    hits = [*hits_at(0.030, 0.004), 0.123, 7.777, 15.5]  # taps between clicks
    r = analyze(CLICKS, hits)
    assert r.reliable
    assert r.median_ms == pytest.approx(30, abs=4)


def test_double_hits_on_one_click_count_once():
    hits = hits_at(0.020) + [c + 0.060 for c in CLICKS]
    paired = pair_hits(CLICKS, hits)
    assert len(paired) == len(CLICKS)
    assert all(d == pytest.approx(0.020) for d in paired.values())


def test_hits_far_from_any_click_are_ignored():
    assert pair_hits(CLICKS, [c + 0.33 for c in CLICKS[:5]]) == {}


def test_warmup_hits_are_not_counted():
    # Early clicks are hit 200 ms late; the counted ones are right on time.
    cut = CLICKS[8]
    hits = [c + (0.200 if c < cut else 0.0) for c in CLICKS]
    r = analyze(CLICKS, hits, first_counted=cut - 0.1)
    assert r.reliable
    assert r.median_ms == pytest.approx(0, abs=1)


def test_too_few_hits_is_not_reliable():
    r = analyze(CLICKS, hits_at(0.03, clicks=CLICKS[:6]))
    assert not r.reliable
    assert "at least" in r.problem


def test_uneven_timing_is_not_reliable():
    r = analyze(CLICKS, hits_at(0.0, jitter_s=0.150))
    assert not r.reliable
    assert "uneven" in r.problem


def test_no_hits_at_all():
    r = analyze(CLICKS, [])
    assert not r.reliable and r.used == 0


def test_calibrate_screen_headless_smoke(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    import queue

    import pygame

    from drumgame.config import load_config
    from drumgame.game.display import open_display
    from drumgame.game.screens.calibrate import CalibrateScreen
    from drumgame.input.keyboard_in import KeyboardInput

    pygame.mixer.pre_init(44100, -16, 2, 256)
    pygame.init()
    try:
        cfg = load_config()
        hits: queue.Queue = queue.Queue()
        screen = CalibrateScreen(
            open_display(640, 360, False), cfg, hits, KeyboardInput(hits, {}), "test", True
        )
        result, accepted = screen.run(max_seconds=0.4)
        assert result is None and not accepted  # far too short to finish
        # Feed it hits on every click and let it conclude without real waiting.
        screen.start()
        screen.hit_times = [c + 0.030 for c in screen.click_times]
        screen.clock.start(screen.end_time + 1.0)  # jump to the end
        screen.draw(screen.clock.now())
        from drumgame.game.calibration import analyze

        r = analyze(screen.click_times, screen.hit_times, screen.first_counted)
        assert r.reliable and r.offset_ms == -30
        screen.result = r
        screen.draw(screen.clock.now())
    finally:
        pygame.quit()


def test_accepted_calibration_is_saved_to_saved_json(monkeypatch, tmp_path):
    """--calibrate stores the offset where load_config reads it back."""
    from types import SimpleNamespace

    from drumgame.config import load_config
    from drumgame.game.screens import calibrate as screen_module

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    import drumgame.main as main

    monkeypatch.setattr(main, "open_audio", lambda config: None)
    result = SimpleNamespace(offset_ms=-37, median_ms=37.0, spread_ms=4.0, used=30, reliable=True)
    monkeypatch.setattr(
        screen_module.CalibrateScreen, "run", lambda self, max_seconds=None: (result, True)
    )
    args = main.build_parser().parse_args(["--calibrate", "--no-midi"])
    assert main.calibrate(load_config(), args) == 0
    assert load_config().audio_offset_s == pytest.approx(-0.037)
    # and a refusal leaves it alone
    monkeypatch.setattr(
        screen_module.CalibrateScreen, "run", lambda self, max_seconds=None: (result, False)
    )
    result.offset_ms = 99
    assert main.calibrate(load_config(), args) == 0
    assert load_config().audio_offset_s == pytest.approx(-0.037)
