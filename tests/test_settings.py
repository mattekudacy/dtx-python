import json

import pytest

from drumgame import saved
from drumgame.config import load_config
from drumgame.game.screens.settings import ROWS
from drumgame.settings import Settings


@pytest.fixture
def cfg_home(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    return tmp_path


def test_settings_start_from_the_config_and_step_within_limits(cfg_home):
    s = Settings.from_config(load_config())
    assert (s.offset_ms, s.scroll_seconds, s.layout, s.reduce_motion) == (0, 1.5, "full", False)
    for _ in range(600):
        s.step_offset(1)
    assert s.offset_ms == 500
    s.step_offset(-1, big=True)
    assert s.offset_ms == 490
    for _ in range(100):
        s.step_scroll(-1)
    assert s.scroll_seconds == 0.5
    s.step_scroll(1, big=True)
    assert s.scroll_seconds == 1.0
    s.step_scroll(1)
    assert s.scroll_seconds == 1.1  # no float drift
    s.step_layout(1)
    assert s.layout == "compact"  # layouts go compact, full: stepping on from full wraps
    s.toggle_motion()
    assert s.reduce_motion


def test_layout_steps_through_every_layout_and_wraps(cfg_home):
    s = Settings.from_config(load_config())
    seen = {s.layout}
    for _ in range(3):
        s.step_layout(1)
        seen.add(s.layout)
    assert seen == {"full", "compact"}


def test_assign_replaces_the_lanes_key_and_moves_a_taken_key(cfg_home):
    s = Settings.from_config(load_config())
    assert s.keys_for("snare") == ["d"]
    assert s.assign("snare", "g") == ""
    assert s.keys_for("snare") == ["g"] and "d" not in s.keyboard
    note = s.assign("kick", "g")  # g was the snare's
    assert "snare" in note and s.keys_for("snare") == [] and s.keys_for("kick") == ["g"]
    s.clear("kick")
    assert s.keys_for("kick") == []


@pytest.mark.parametrize("key", ["escape", "Return", "backspace", "f11", "F3", "1", "[", "w"])
def test_assign_refuses_keys_the_game_uses(cfg_home, key):
    s = Settings.from_config(load_config())
    before = dict(s.keyboard)
    with pytest.raises(ValueError):
        s.assign("snare", key)
    assert s.keyboard == before


def test_assign_rejects_bad_input(cfg_home):
    s = Settings.from_config(load_config())
    with pytest.raises(ValueError):
        s.assign("cowbell", "g")
    with pytest.raises(ValueError):
        s.assign("snare", "")


def test_changes_hold_only_what_differs(cfg_home):
    original = Settings.from_config(load_config())
    s = original.copy()
    assert s.changes(original) == {}
    s.step_offset(1, big=True)
    s.toggle_motion()
    s.assign("snare", "g")
    assert s.changes(original) == {
        "audio": {"offset_ms": 10},
        "video": {"reduce_motion": True},
        "input": {"keyboard": s.keyboard},
    }
    assert original.keyboard["d"] == "snare"  # copy() did not share the dict


def test_saved_settings_reach_the_config(cfg_home):
    saved.save_section("video", {"scroll_seconds": 2.2, "layout": "compact", "reduce_motion": True})
    saved.save_section("input", {"keyboard": {"g": "snare", "h": "kick"}})
    saved.save({"audio": {"offset_ms": 12}})
    c = load_config()
    assert (c.scroll_seconds, c.layout.name, c.reduce_motion, c.audio_offset_s) == (
        2.2,
        "compact",
        True,
        0.012,
    )
    assert c.keyboard == {"g": "snare", "h": "kick"}  # replaces the default keys whole


def test_a_bad_saved_file_cannot_stop_the_game_starting(cfg_home):
    saved.save(
        {
            "video": {"scroll_seconds": -3, "layout": "huge", "reduce_motion": "yes"},
            "input": {"keyboard": {"g": "cowbell"}},
        }
    )
    c = load_config()
    assert c.scroll_seconds == 1.5 and c.layout.name == "full" and not c.reduce_motion
    assert c.keyboard["d"] == "snare"
    saved.save({"video": "nonsense", "input": [1, 2]})
    assert load_config().scroll_seconds == 1.5


def test_save_section_keeps_other_keys_of_the_section(cfg_home):
    saved.save_section("video", {"layout": "compact"})
    saved.save_section("video", {"scroll_seconds": 2.0})
    assert saved.load_saved()["video"] == {"layout": "compact", "scroll_seconds": 2.0}
    assert json.loads(saved.saved_path().read_text())["video"]["layout"] == "compact"


def test_a_saved_layout_drops_the_config_files_lane_order(cfg_home):
    (cfg_home / "drumgame").mkdir()
    (cfg_home / "drumgame" / "config.toml").write_text(
        '[video]\nlane_order = ["ride", "kick", "snare", "hihat", "crash_l", "crash_r", "tom_hi", "tom_mid", "tom_floor", "hh_pedal"]\n'
    )
    saved.save_section("video", {"layout": "compact"})
    assert load_config().layout.name == "compact"  # would have raised on the full-layout order


# -- the screen ---------------------------------------------------------------


@pytest.fixture
def screen_env(cfg_home):
    import pygame

    from drumgame.game.display import open_display
    from drumgame.game.screens.settings import SettingsScreen

    pygame.display.init()
    pygame.font.init()

    def build():
        return SettingsScreen(open_display(800, 450, False), load_config())

    def press(*keys, mod=0, text=""):
        for k in keys:
            pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=k, unicode=text, mod=mod))

    yield build, press, pygame
    pygame.quit()


def test_screen_adjusts_values_and_returns_the_changes(screen_env):
    build, press, pg = screen_env
    s = build()
    press(pg.K_RIGHT, pg.K_RIGHT, pg.K_RIGHT)  # offset +3
    press(pg.K_RIGHT, mod=pg.KMOD_SHIFT)  # +10 more
    press(pg.K_DOWN, pg.K_LEFT)  # visual offset -1
    press(pg.K_DOWN, pg.K_LEFT)  # scroll 1.4
    press(pg.K_DOWN, pg.K_RETURN)  # layout: Enter steps it
    press(pg.K_DOWN, pg.K_SPACE)  # reduce motion on
    press(pg.K_ESCAPE)
    changes = s.run(max_seconds=5)
    assert changes == {
        "audio": {"offset_ms": 13},
        "video": {
            "visual_offset_ms": -1,
            "scroll_seconds": 1.4,
            "layout": "compact",
            "reduce_motion": True,
        },
    }
    assert pg.key.get_repeat() == (0, 0)


def test_screen_with_no_changes_returns_nothing_and_wraps_rows(screen_env):
    build, press, pg = screen_env
    s = build()
    press(pg.K_UP, pg.K_DOWN, pg.K_ESCAPE)
    assert s.run(max_seconds=5) == {}
    assert s.row == 0


def test_window_close_is_reported(screen_env):
    build, _press, pg = screen_env
    s = build()
    pg.event.post(pg.event.Event(pg.QUIT))
    s.run(max_seconds=5)
    assert s.quit_requested


def test_screen_rebinds_a_key_and_refuses_reserved_ones(screen_env):
    build, press, pg = screen_env
    s = build()
    press(*([pg.K_DOWN] * (len(ROWS) - 1)), pg.K_RETURN)  # open the key map (the last row)
    press(*([pg.K_DOWN] * 3), pg.K_RETURN)  # lane 3 is the snare; wait for its key
    press(pg.K_ESCAPE)  # cancels the capture, not the page
    press(pg.K_RETURN)  # wait again
    press(pg.K_BACKSPACE)  # reserved: refused, still waiting
    s.run(max_seconds=0.2)
    assert s.capturing and s.keys_open and "itself" in s._message
    assert s.values.keys_for("snare") == ["d"]
    press(pg.K_g)
    s.run(max_seconds=0.2)
    assert not s.capturing and s.values.keys_for("snare") == ["g"]
    press(pg.K_ESCAPE, pg.K_ESCAPE)  # leave the key map, then the screen
    changes = s.run(max_seconds=5)
    assert changes["input"]["keyboard"]["g"] == "snare"
    assert "d" not in changes["input"]["keyboard"]


def test_screen_unbinds_with_backspace_and_draws_every_state(screen_env):
    build, press, pg = screen_env
    s = build()
    for row in range(len(ROWS)):
        s.row = row
        s.draw(1.0)
    s.keys_open = True
    s.draw(1.0)
    s.capturing = True
    s.draw(1.0)
    s.capturing = False
    press(pg.K_DELETE)
    s.run(max_seconds=0.2)
    assert s.values.keys_for("crash_l") == []
    s.show_message("hello")
    s.draw(1.0)


def test_diagnostics_start_setting_saves_loads_and_shows_the_overlay(cfg_home):
    s = Settings.from_config(load_config())
    original = s.copy()
    assert not s.diagnostics
    s.toggle_diagnostics()
    assert s.changes(original) == {"video": {"diagnostics": True}}
    saved.save_section("video", {"diagnostics": True})
    assert load_config().diagnostics
    saved.save_section("video", {"diagnostics": "yes"})
    assert not load_config().diagnostics  # not a boolean: ignored


def test_the_play_screen_opens_with_the_overlay_when_asked(cfg_home):
    import queue

    import pygame

    from drumgame.chart.demo import rock_beat
    from drumgame.game.display import open_display
    from drumgame.game.screens.play import PlayScreen
    from drumgame.input.keyboard_in import KeyboardInput

    pygame.display.init()
    pygame.font.init()
    try:
        for flag in (False, True):
            saved.save_section("video", {"diagnostics": flag})
            hits = queue.Queue()
            screen = PlayScreen(
                open_display(800, 450, False), rock_beat(), load_config(), hits,
                KeyboardInput(hits, {}), "t",
            )  # fmt: skip
            assert screen.diagnostics.visible is flag
    finally:
        pygame.quit()


def _zone_click(pg, screen, tag, button=1):
    rect = screen.zones.find(tag)
    assert rect is not None, tag
    pg.event.post(pg.event.Event(pg.MOUSEBUTTONDOWN, pos=rect.center, button=button))


def test_mouse_selects_rows_and_the_arrows_change_values(screen_env):
    build, _press, pg = screen_env
    s = build()
    s.draw(3.0)
    music = ROWS.index("music")
    _zone_click(pg, s, ("row", music))
    s.run(max_seconds=0.3)
    assert s.row == music
    s.draw(3.0)
    before = s.values.music_volume
    _zone_click(pg, s, ("dec", music))
    s.run(max_seconds=0.3)
    assert s.values.music_volume < before
    s.draw(3.0)
    _zone_click(pg, s, ("inc", music))
    s.run(max_seconds=0.3)
    assert s.values.music_volume == before


def test_clicking_the_chosen_toggle_flips_it_and_leaving_saves(screen_env):
    build, _press, pg = screen_env
    s = build()
    motion = ROWS.index("motion")
    s.row = motion
    s.draw(3.0)
    _zone_click(pg, s, ("row", motion))
    _zone_click(pg, s, "back")
    changes = s.run(max_seconds=5)
    assert changes["video"]["reduce_motion"] is True


def test_the_keys_row_opens_by_click_and_right_click_steps_back_out(screen_env):
    build, _press, pg = screen_env
    s = build()
    keys = ROWS.index("keys")
    s.row = keys
    s.draw(3.0)
    _zone_click(pg, s, ("row", keys))
    s.run(max_seconds=0.3)
    assert s.keys_open
    s.draw(3.0)
    _zone_click(pg, s, ("lane", 1))
    s.run(max_seconds=0.3)
    assert s.lane == 1
    pg.event.post(pg.event.Event(pg.MOUSEBUTTONDOWN, pos=(2, 2), button=3))
    s.run(max_seconds=0.3)
    assert not s.keys_open  # the first right click leaves the keys page, not the screen
