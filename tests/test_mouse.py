"""The mouse: click targets, hover, the drumstick cursor and its dust, the F1
hints toggle, and the main-menu mascot."""

from pathlib import Path

import pytest

from drumgame.game import pointer
from drumgame.game.pages import PAGES

# -- pure pieces (no window) ---------------------------------------------------


def rect(x, y, w, h):
    import pygame

    return pygame.Rect(x, y, w, h)


def test_zones_return_the_topmost_tag_and_can_be_found_again():
    z = pointer.Zones()
    z.add(rect(0, 0, 100, 100), "under")
    z.add(rect(50, 50, 100, 100), "over")
    assert z.at((60, 60)) == "over"  # later zones sit on top
    assert z.at((10, 10)) == "under"
    assert z.at((500, 500)) is None
    assert z.find("over") == rect(50, 50, 100, 100)
    assert z.find("missing") is None
    z.clear()
    assert len(z) == 0 and z.at((10, 10)) is None


def test_frame_zones_are_read_one_frame_after_they_are_drawn():
    f = pointer.FrameZones()
    f.add(rect(0, 0, 10, 10), "a")
    assert f.at((5, 5)) is None  # not live until the frame ends
    f.swap()
    assert f.at((5, 5)) == "a"
    f.swap()  # a frame that drew nothing clears it
    assert f.at((5, 5)) is None


def test_dust_trail_grows_with_distance_and_stays_capped():
    d = pointer.Dust(seed=1)
    d.trail(0, 0, 10, 0, 1 / 60, True)
    few = len(d.grains)
    d2 = pointer.Dust(seed=1)
    d2.trail(0, 0, 400, 0, 1 / 60, True)
    assert len(d2.grains) > few > 0
    for _ in range(40):
        d2.trail(0, 0, 900, 0, 1 / 60, True)
    assert len(d2.grains) <= pointer.MAX_DUST


def test_dust_grains_age_fade_and_die():
    d = pointer.Dust(seed=2)
    d.emit(100, 100, 10)
    assert len(d.grains) == 10
    assert all(g.alpha == 1.0 for g in d.grains)
    d.update(0.2)
    assert all(0.0 < g.alpha < 1.0 for g in d.grains if g.age < g.life)
    d.update(pointer.LIFE_S + 0.1)
    assert d.grains == []


def test_a_resting_cursor_still_shimmers_a_little():
    d = pointer.Dust(seed=3)
    for _ in range(120):  # two seconds of not moving
        d.trail(50, 50, 50, 50, 1 / 60, False)
    assert 0 < len(d.grains) <= 20


def test_a_click_bursts_and_reduced_motion_shows_no_dust():
    p = pointer.Pointer()
    p.update((10, 10), False, 0.0, False)
    p.update((10, 10), True, 0.016, False)  # the button went down
    assert len(p.dust.grains) >= 16
    calm = pointer.Pointer()
    calm.update((10, 10), False, 0.0, True)
    calm.update((300, 200), True, 0.016, True)
    assert calm.dust.grains == []


def test_the_cursor_fades_when_still_during_play_but_never_in_menus():
    p = pointer.Pointer()
    p.update((10, 10), False, 0.0, False)
    p.update((20, 20), False, 1.0, False)  # moved at t = 1
    assert p.alpha(1.5, True) == 1.0
    assert p.alpha(1.0 + pointer.HIDE_AFTER_S + 0.3, True) == pytest.approx(0.5, abs=0.01)
    assert p.alpha(1.0 + pointer.HIDE_AFTER_S + 5, True) == 0.0
    assert p.alpha(1.0 + 99, False) == 1.0  # menus keep it


@pytest.fixture
def pg(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    import pygame

    from drumgame.game import art, chrome

    pygame.display.init()
    pygame.font.init()
    chrome.set_hints(True)
    pointer.HINTS.swap()
    pointer.HINTS.swap()
    yield pygame
    chrome.set_hints(True)
    art._mascot_source.clear()
    art.mascot_surface.cache_clear()
    pygame.quit()


def test_key_events_name_real_keys(pg):
    assert pointer.key_event("Esc").key == pg.K_ESCAPE
    assert pointer.key_event("Enter").key == pg.K_RETURN
    assert pointer.key_event("Backspace").key == pg.K_BACKSPACE
    assert pointer.key_event("W").unicode == "w"  # letters carry their character
    assert pointer.key_event("Shift") is None  # a modifier is not a press
    assert pointer.key_event("NoSuchKey") is None


# -- screens -------------------------------------------------------------------


def make_hub(page_id="main", size=(1280, 720)):
    from drumgame.config import load_config
    from drumgame.game.display import open_display
    from drumgame.game.screens.hub import HubScreen, Status

    status = Status("MIDI: test kit", True, -12.0, True)
    return HubScreen(open_display(*size, False), load_config(), PAGES[page_id], lambda: status)


def click(pg, pos, button=1):
    pg.event.post(pg.event.Event(pg.MOUSEBUTTONDOWN, pos=pos, button=button))


def move(pg, pos):
    pg.event.post(pg.event.Event(pg.MOUSEMOTION, pos=pos, rel=(0, 0), buttons=(0, 0, 0)))


def center_of(screen, tag):
    r = screen.zones.find(tag)
    assert r is not None, tag
    return r.center


def test_hovering_a_button_chooses_it_and_clicking_opens_it(pg):
    hub = make_hub()
    hub.draw(3.0)
    move(pg, center_of(hub, ("item", 3)))
    click(pg, center_of(hub, ("item", 3)))
    assert hub.run(max_seconds=5).label == "Setup"
    assert hub.selected == 3


def test_the_wheel_moves_and_right_click_goes_back(pg):
    hub = make_hub("training")
    hub.draw(3.0)
    pg.event.post(pg.event.Event(pg.MOUSEWHEEL, x=0, y=-1))
    pg.event.post(pg.event.Event(pg.MOUSEWHEEL, x=0, y=-1))
    click(pg, (5, 5), button=3)
    assert hub.run(max_seconds=5) is None
    assert hub.selected == 2


def test_the_title_plate_is_a_back_button(pg):
    hub = make_hub("training")
    hub.draw(3.0)
    click(pg, center_of(hub, "back"))
    assert hub.run(max_seconds=5) is None and not hub.quit_requested


def test_the_main_menu_has_no_back_button(pg):
    hub = make_hub("main")
    hub.draw(3.0)
    assert hub.zones.find("back") is None
    assert all(hub.zones.find(("item", i)) is not None for i in range(len(PAGES["main"].items)))


def test_confirm_dialog_buttons_answer_yes_and_no(pg):
    hub = make_hub()
    hub.draw(3.0)
    hub._draw_dialog("Quit?", "Really?")
    yes, no = center_of(hub, "yes"), center_of(hub, "no")
    click(pg, yes)
    assert hub.confirm("Quit?", max_seconds=5) is True
    click(pg, no)
    assert hub.confirm("Quit?", max_seconds=5) is False
    click(pg, (3, 3), button=3)
    assert hub.confirm("Quit?", max_seconds=5) is False


def test_a_dialog_hides_the_buttons_underneath_it(pg):
    hub = make_hub()
    hub.draw(3.0)
    hub._draw_dialog("Quit?", "")
    assert hub.zones.find(("item", 0)) is None


def test_clicking_a_drawn_hint_presses_that_key(pg):
    hub = make_hub("training")
    hub.draw(3.0)
    hub.present()  # the frame ends: its hints become clickable
    esc = pointer.HINTS._live.find(("key", "Esc"))
    assert esc is not None
    pg.event.clear()
    click(pg, esc.center)
    assert hub.run(max_seconds=5) is None  # as if Esc had been pressed


def test_compound_hints_split_into_one_target_per_key(pg):
    hub = make_hub("training")
    hub.draw(3.0)
    hub.present()
    up, down = pointer.HINTS._live.find(("key", "Up")), pointer.HINTS._live.find(("key", "Down"))
    assert up is not None and down is not None and up.right <= down.left + 1


def test_f1_hides_every_hint_and_is_remembered(pg, tmp_path):
    from drumgame import saved
    from drumgame.config import load_config
    from drumgame.game import chrome

    hub = make_hub("training")
    hub.draw(3.0)
    hub.present()
    assert pointer.HINTS._live.find(("key", "Esc")) is not None
    pg.event.post(pg.event.Event(pg.KEYDOWN, key=pg.K_F1, unicode="", mod=0))
    assert hub.run(max_seconds=0.3) is None
    assert not chrome.hints_visible()
    assert saved.load_saved()["video"]["hints"] is False
    assert load_config().hints is False  # next start remembers it
    hub.draw(3.0)
    hub.present()
    assert pointer.HINTS._live.find(("key", "Esc")) is None  # the commands are gone
    assert len(pointer.HINTS._live) == 0  # nothing at all is left
    pg.event.post(pg.event.Event(pg.KEYDOWN, key=pg.K_F1, unicode="", mod=0))
    hub.run(max_seconds=0.3)
    assert chrome.hints_visible()


def test_hints_are_drawn_differently_when_hidden(pg):
    from drumgame.game import chrome

    hub = make_hub("training")
    hub.draw(3.0)
    shown = pg.image.tobytes(hub.screen, "RGB")
    chrome.set_hints(False)
    hub.draw(3.0)
    assert pg.image.tobytes(hub.screen, "RGB") != shown


def test_the_hints_start_hidden(pg, tmp_path):
    from drumgame.config import load_config

    assert load_config().hints is False


def test_song_select_shows_no_keys_while_hidden(pg, monkeypatch):
    from drumgame.game import chrome
    from drumgame.game.display import open_display
    from drumgame.game.screens.menu import MenuScreen
    from drumgame.library import demo_song
    from drumgame.scores import Scores

    drawn = []
    real = chrome.keycap
    monkeypatch.setattr(chrome, "keycap", lambda *a, **k: (drawn.append(a[2]), real(*a, **k))[1])
    menu = MenuScreen(open_display(1280, 720, False), make_hub().config, [demo_song()], Scores())
    menu.draw(1.0)
    assert "Tab" in drawn and "Enter" in drawn
    drawn.clear()
    chrome.set_hints(False)
    menu.draw(2.0)
    assert drawn == []
    assert menu.zones.find(("sort", "Artist")) is not None  # the mouse still works


def test_f1_cannot_be_bound_to_a_pad():
    from drumgame.settings import RESERVED_KEYS

    assert "f1" in RESERVED_KEYS


def test_every_screen_registers_the_cursor_without_error(pg):
    hub = make_hub()
    hub.draw(3.0)
    hub.present()  # draws the cursor (the dummy window has no mouse focus: it skips quietly)
    hub.config.reduce_motion = True
    hub.present()


def test_the_cursor_sprite_and_dust_draw(pg):
    from drumgame.game.display import open_display

    screen = open_display(400, 300, False)
    screen.fill((0, 0, 0))
    p = pointer.Pointer()
    p.dust = pointer.Dust(seed=5)
    for i in range(30):
        p.update((50 + i * 8, 100), False, i / 60, False)
    p.draw(screen, (290, 100), 1.0, 0.5, True)
    bright = sum(screen.get_at((x, y))[0] for x in range(40, 330, 3) for y in range(60, 160, 3))
    assert bright > 0  # something was painted on the black screen


# -- mascot ----------------------------------------------------------------------


def test_the_bundled_mascot_loads_and_scales_to_fit(pg, tmp_path):
    from drumgame.game import art

    pg.display.set_mode((100, 100))
    m = art.mascot_surface(300, 500)
    assert m is not None and m.get_width() == 300 and m.get_height() < 500
    assert m.get_flags() & pg.SRCALPHA


def test_a_mascot_in_the_config_folder_wins(pg, tmp_path):
    from drumgame.game import art

    pg.display.set_mode((100, 100))
    mine = pg.Surface((40, 20), pg.SRCALPHA)
    mine.fill((1, 2, 3, 255))
    folder = Path(tmp_path) / "drumgame"
    folder.mkdir(parents=True, exist_ok=True)
    pg.image.save(mine, str(folder / "mascot.png"))
    art._mascot_source.clear()
    art.mascot_surface.cache_clear()
    m = art.mascot_surface(80, 80)
    assert m is not None and m.get_size() == (80, 40)
    assert tuple(m.get_at((40, 20)))[:3] == (1, 2, 3)


def test_without_any_picture_the_menu_falls_back_to_the_silhouette(pg, monkeypatch):
    from drumgame.game import art

    art.mascot_surface.cache_clear()
    monkeypatch.setattr(art, "mascot_source", lambda: None)
    assert art.mascot_surface(300, 300) is None
    hub = make_hub()
    hub.draw(3.0)  # must not raise


# -- warm-ups ----------------------------------------------------------------------


def make_warmups():
    from drumgame.config import load_config
    from drumgame.game.display import open_display
    from drumgame.game.screens.warmup import WarmupScreen

    return WarmupScreen(open_display(800, 450, False), load_config())


def test_warmup_rows_check_and_the_buttons_clear_and_start(pg):
    w = make_warmups()
    w.draw(3.0)
    for row in (3, 1):
        click(pg, center_of(w, ("row", row)))
    assert w.run(max_seconds=0.3) is None
    assert w.checked == ["Double strokes", "Single strokes (8ths)"] and w.row == 1
    click(pg, center_of(w, ("row", 3)))  # again: unchecked
    w.run(max_seconds=0.3)
    assert w.checked == ["Single strokes (8ths)"]
    click(pg, center_of(w, "start"))
    assert w.run(max_seconds=5) == (("Single strokes (8ths)",), 80)
    click(pg, center_of(w, "clear"))
    w.run(max_seconds=0.3)
    assert w.checked == []
    assert w.zones.find("clear") is None


def test_warmup_tempo_arrows_and_slider(pg):
    from drumgame.chart.warmups import MAX_BPM, MIN_BPM

    w = make_warmups()
    w.draw(3.0)
    click(pg, center_of(w, ("bpm", 1)))
    click(pg, center_of(w, ("bpm", 1)))
    click(pg, center_of(w, ("bpm", -1)))
    w.run(max_seconds=0.3)
    assert w.bpm == 81
    slider = w.zones.find("slider")
    click(pg, slider.center)
    w.run(max_seconds=0.3)
    assert abs(w.bpm - (MIN_BPM + MAX_BPM) / 2) <= 2
    down = pg.event.Event(pg.MOUSEBUTTONDOWN, button=1, pos=slider.center)
    assert w._mouse(down) == ""
    row = w.row
    w._mouse(pg.event.Event(pg.MOUSEMOTION, pos=(slider.right + 300, slider.bottom + 90)))
    assert w.bpm == MAX_BPM and w.row == row  # it holds on when the mouse strays
    w._mouse(pg.event.Event(pg.MOUSEBUTTONUP, button=1, pos=slider.center))
    w._mouse(pg.event.Event(pg.MOUSEMOTION, pos=slider.midleft))
    assert w.bpm == MAX_BPM  # let go


def test_warmups_go_back_with_the_plate_or_right_click(pg):
    w = make_warmups()
    w.draw(3.0)
    click(pg, center_of(w, "back"))
    assert w.run(max_seconds=5) is None
    click(pg, (1, 1), button=3)
    assert w.run(max_seconds=5) is None
