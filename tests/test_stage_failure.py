import queue

import pytest

from drumgame.settings import Settings


@pytest.fixture
def pg(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    import pygame

    pygame.init()
    return pygame


def make(pg, on=True, can_fail=True, audio=False, **kwargs):
    from drumgame.chart.demo import rock_beat
    from drumgame.config import load_config
    from drumgame.game.audio import AudioEngine
    from drumgame.game.display import open_display
    from drumgame.game.screens.play import PlayScreen
    from drumgame.input.keyboard_in import KeyboardInput

    config = load_config(overrides={"game": {"stage_failure": on}})
    hits = queue.Queue()
    engine = AudioEngine(config.sample_rate) if audio else None
    return PlayScreen(
        open_display(800, 450, False), rock_beat(bars=2), config, hits,
        KeyboardInput(hits, {}), "t", False, engine, can_fail=can_fail, **kwargs,
    )  # fmt: skip


def empty(screen):
    screen.start()
    screen.judge.gauge.value = 0.0
    screen._check_failure(10.0)
    return screen


def test_it_is_off_until_asked_for(pg):
    from drumgame.config import load_config

    assert not load_config().stage_failure
    assert not empty(make(pg, on=False)).failed


def test_an_empty_gauge_stops_the_song(pg):
    screen = empty(make(pg, audio=True))
    assert screen.failed and not screen.finished and not screen.paused
    assert screen.clock.paused and not screen.audio.playing
    screen.toggle_pause()
    assert screen.clock.paused
    screen.nudge_music(5)
    assert not screen._practice_key(pg.K_w)
    for wall in (10.0, 10.6, 12.0):
        screen.draw(screen.clock.now(), wall)
    screen.start()
    assert not screen.failed and screen.audio.playing


@pytest.mark.parametrize("why", ["drill", "switched off", "practice"])
def test_some_runs_never_fail(pg, why, monkeypatch):
    if why == "switched off":
        monkeypatch.setenv("DRUMGAME_STAGE_FAILURE", "0")
    screen = make(pg, can_fail=why != "drill", speed=0.8 if why == "practice" else 1.0)
    assert not empty(screen).failed


def test_missing_everything_fails_and_the_keys_retry_or_leave(pg, monkeypatch):
    screen = make(pg)
    screen.start()
    screen.clock.start(screen.end_time - 1.6)  # most of the notes are already past
    monkeypatch.setattr(screen, "start", lambda: None)
    screen.run(max_seconds=0.2)
    assert screen.failed
    pg.event.post(pg.event.Event(pg.KEYDOWN, key=pg.K_ESCAPE, mod=0, unicode=""))
    screen.run(max_seconds=2)
    assert screen.failed and not screen.finished


def test_the_setting_is_saved_and_can_be_switched_out(pg, monkeypatch):
    from drumgame import saved
    from drumgame.config import load_config
    from drumgame.game.display import open_display
    from drumgame.game.screens.settings import SettingsScreen

    screen = SettingsScreen(open_display(800, 450, False), load_config())
    screen.row = screen.rows.index("fail")
    screen.adjust(1)
    screen.draw(0.0)
    assert screen.changes == {"game": {"stage_failure": True}}
    saved.save(screen.changes)
    assert load_config().stage_failure
    assert Settings.from_config(load_config()).copy().stage_failure
    monkeypatch.setenv("DRUMGAME_STAGE_FAILURE", "0")
    assert "fail" not in SettingsScreen(screen.screen, load_config()).rows


@pytest.mark.parametrize("size", [(800, 450), (1920, 1080), (900, 700)])
@pytest.mark.parametrize("still", [False, True])
def test_the_whole_scene_draws(pg, size, still):
    from drumgame.game import ui
    from drumgame.game.failed import FailedScene

    surface = pg.display.set_mode(size)
    scene = FailedScene(size, ui.Text(ui.fit_scale(*size, 1.0)), still)
    for t in (0.0, 0.1, 0.4, 0.95, 1.2, 1.9, 2.1, 5.0):
        scene.draw(surface, t, "A Song", 0.42, 12, "Enter retry    Esc quit")


def test_it_draws_without_a_mascot(pg, monkeypatch):
    from drumgame.game import art, ui
    from drumgame.game.failed import FailedScene

    monkeypatch.setattr(art, "mascot_surface", lambda *a: None)
    surface = pg.display.set_mode((800, 450))
    scene = FailedScene((800, 450), ui.Text(1.0))
    scene.draw(surface, 3.0, "A Song", 1.5, 0, "Enter retry")
    assert scene.centre == 400
