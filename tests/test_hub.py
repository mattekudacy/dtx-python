import queue
from types import SimpleNamespace

import pytest

from drumgame.game.pages import PAGES, Item, Navigator, Page

# -- navigation (no pygame) ---------------------------------------------------


def test_every_page_item_opens_a_real_page_or_names_an_action():
    for page in PAGES.values():
        assert page.items
        for item in page.items:
            if item.enabled:
                assert (item.page is None) != (item.action is None), item.label
            if item.page:
                assert item.page in PAGES
    assert PAGES["main"].items[-1].action == "quit"


def test_every_item_is_built_and_does_something():
    for page in PAGES.values():
        for item in page.items:
            assert item.enabled, item.label
            assert (item.action is None) != (item.page is None), item.label


def test_navigator_opens_pages_and_backs_out_to_the_root():
    nav = Navigator()
    assert nav.page.id == "main" and nav.depth == 1
    assert not nav.back()  # nothing above the main menu
    nav.open("training")
    nav.open("setup")  # pages are a stack, so any order works
    assert nav.page.id == "setup" and nav.depth == 3
    assert nav.back() and nav.page.id == "training"
    assert nav.back() and nav.page.id == "main"
    assert not nav.back() and nav.depth == 1
    with pytest.raises(KeyError):
        nav.open("nowhere")
    with pytest.raises(KeyError):
        Navigator(start="nowhere")


def test_first_enabled_skips_disabled_items():
    page = Page("p", "P", (Item("a", "", enabled=False), Item("b", "", action="x")))
    assert page.first_enabled() == 1
    assert Page("q", "Q", (Item("a", "", enabled=False),)).first_enabled() == 0


# -- the screen -----------------------------------------------------------------


@pytest.fixture
def pg(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    import pygame

    pygame.display.init()
    pygame.font.init()
    yield pygame
    pygame.quit()


def make_hub(pg, page_id="main", size=(1280, 720), connected=True):
    from drumgame.config import load_config
    from drumgame.game.display import open_display
    from drumgame.game.screens.hub import HubScreen, Status

    status = Status("MIDI: test kit" if connected else "Keyboard only", connected, -12.0, connected)
    return HubScreen(open_display(*size, False), load_config(), PAGES[page_id], lambda: status)


def press(pg, *keys):
    for k in keys:
        pg.event.post(pg.event.Event(pg.KEYDOWN, key=k, unicode="", mod=0))


def test_arrows_wrap_and_enter_returns_the_chosen_item(pg):
    hub = make_hub(pg)
    press(pg, pg.K_UP, pg.K_RETURN)  # up from the first item wraps to the last
    assert hub.run(max_seconds=5).label == "Quit"
    press(pg, pg.K_DOWN, pg.K_DOWN, pg.K_SPACE)
    assert (
        hub.run(max_seconds=5).label == "Training"
    )  # from Quit, down wraps to Play, then Training


def test_escape_and_backspace_go_back(pg):
    hub = make_hub(pg, "training")
    press(pg, pg.K_ESCAPE)
    assert hub.run(max_seconds=5) is None and not hub.quit_requested
    press(pg, pg.K_BACKSPACE)
    assert hub.run(max_seconds=5) is None


def test_closing_the_window_sets_quit_requested(pg):
    hub = make_hub(pg)
    pg.event.post(pg.event.Event(pg.QUIT))
    assert hub.run(max_seconds=5) is None and hub.quit_requested


def test_a_disabled_item_cannot_be_opened_and_says_why(pg):
    page = Page("p", "P", (Item("ok", "", action="x"), Item("soon", "", enabled=False)))
    from drumgame.config import load_config
    from drumgame.game.display import open_display
    from drumgame.game.screens.hub import HubScreen, Status

    status = Status("Keyboard only", False, 0.0, False)
    hub = HubScreen(open_display(800, 450, False), load_config(), page, lambda: status)
    press(pg, pg.K_DOWN, pg.K_RETURN)  # onto "soon", which is not built
    assert hub.run(max_seconds=0.2) is None  # still waiting: nothing was chosen
    assert "not built yet" in hub._message


def test_the_first_item_selected_is_an_enabled_one(pg):
    page = Page("p", "P", (Item("soon", "", enabled=False), Item("ok", "", action="x")))
    from drumgame.config import load_config
    from drumgame.game.display import open_display
    from drumgame.game.screens.hub import HubScreen

    hub = HubScreen(open_display(800, 450, False), load_config(), page, lambda: None)
    assert hub.item.label == "ok"


@pytest.mark.parametrize("size", [(1280, 720), (1024, 640), (1920, 1080), (800, 450)])
@pytest.mark.parametrize("page_id", list(PAGES))
def test_every_page_draws_at_any_size_with_and_without_a_kit(pg, size, page_id):
    for connected in (True, False):
        hub = make_hub(pg, page_id, size, connected)
        for i in range(len(hub.page.items)):
            hub.selected = i
            hub.draw(1.5)
        hub.show_message("A message that is long enough to need shortening " * 6)
        hub.draw(2.0)


def test_confirm_answers_yes_no_and_window_close(pg):
    hub = make_hub(pg, "setup")
    press(pg, pg.K_RETURN)
    assert hub.confirm("Sure?", "Detail text.", max_seconds=5) is True
    press(pg, pg.K_ESCAPE)
    assert hub.confirm("Sure?", max_seconds=5) is False
    press(pg, pg.K_y)
    assert hub.confirm("Sure?", max_seconds=5) is True
    press(pg, pg.K_n)
    assert hub.confirm("Sure?", max_seconds=5) is False
    pg.event.post(pg.event.Event(pg.QUIT))
    assert hub.confirm("Sure?", max_seconds=5) is False and hub.quit_requested
    assert hub.confirm("Sure?", max_seconds=0.1) is False  # no answer: no


def test_wrap_breaks_on_words_and_keeps_a_long_word_whole(pg):
    from drumgame.game.screens.hub import wrap

    font = pg.font.Font(None, 24)
    lines = wrap("one two three four five six seven eight nine ten", font, 120)
    assert len(lines) > 1 and all(font.size(line)[0] <= 120 for line in lines)
    assert " ".join(lines) == "one two three four five six seven eight nine ten"
    assert wrap("supercalifragilisticexpialidocious", font, 20) == [
        "supercalifragilisticexpialidocious"
    ]
    assert wrap("", font, 100) == []


def test_resizing_rebuilds_the_backdrop(pg):
    from drumgame.game.display import open_display

    hub = make_hub(pg)
    old = hub.backdrop
    hub.set_screen(open_display(1000, 600, False))
    assert hub.backdrop is not old and hub.backdrop.size == (1000, 600)


# -- theme --------------------------------------------------------------------


def test_gradient_runs_through_its_stops(pg):
    from drumgame.game import theme

    surf = theme.gradient((4, 101), [(0.0, (0, 0, 0)), (0.5, (100, 0, 0)), (1.0, (100, 100, 100))])
    assert surf.get_at((0, 0))[:3] == (0, 0, 0)
    assert surf.get_at((0, 50))[:3] == (100, 0, 0)
    assert surf.get_at((0, 100))[:3] == (100, 100, 100)
    assert surf.get_at((3, 25))[:3] == (50, 0, 0)


def test_backdrop_has_a_bright_horizon_and_the_floor_scrolls(pg):
    from drumgame.game import theme

    bd = theme.Backdrop((640, 360))
    a, b = pg.Surface((640, 360)), pg.Surface((640, 360))
    bd.draw(a, 0.0)
    bd.draw(b, 1.0)
    assert bd.horizon == round(360 * theme.HORIZON)
    top, horizon = a.get_at((10, 2))[:3], a.get_at((10, bd.horizon))[:3]
    assert sum(horizon) > sum(top) * 3  # a glow at the horizon, a dark sky above
    assert pg.image.tobytes(a, "RGB") != pg.image.tobytes(b, "RGB")  # the grid moved
    assert a.get_at((10, 2)) == b.get_at((10, 2))  # the sky did not


def test_skewed_shapes_lean_right_and_glow_only_adds_light(pg):
    from drumgame.game import theme

    rect = pg.Rect(20, 20, 100, 40)
    pts = theme.skew_points(rect, 10)
    assert pts[0][0] > pts[3][0] and pts[1][0] > pts[2][0]  # the top edge is further right
    surf = pg.Surface((200, 120))
    surf.fill((20, 20, 20))
    before = pg.image.tobytes(surf, "RGB")
    theme.glow(surf, rect, theme.CYAN, 12, skew=10)
    assert surf.get_at((70, 40))[:3] != (20, 20, 20)  # lit
    assert all(c >= 20 for c in surf.get_at((15, 40))[:3])  # never darker
    after = pg.image.tobytes(surf, "RGB")
    assert before != after
    surf.fill((20, 20, 20))
    theme.glow(surf, rect, theme.CYAN, 12, strength=0.0, skew=10)
    assert pg.image.tobytes(surf, "RGB") == before  # zero strength adds nothing
    theme.neon_card(surf, rect, theme.PINK, 10, 0.0)  # an unlit card draws too
    assert 0.0 <= theme.pulse(0.3) <= 1.0


def test_display_text_uses_the_italic_face_and_falls_back_cleanly(pg):
    from drumgame.game import ui

    text = ui.Text(1.0)
    plain = text.render("DRUMS", ui.TITLE)
    fancy = text.render("DRUMS", ui.TITLE, display=True)
    assert plain.get_size() != fancy.get_size()  # a different face
    assert text.font(ui.TITLE, True) is text.font(ui.TITLE, True)  # cached
    assert text.fit("W" * 80, ui.TITLE, 200, display=True).endswith("...")
    assert text.font_for("紅蓮華", ui.TITLE, True) is not None  # CJK still has a font


# -- the pieces main.py adds ------------------------------------------------------


@pytest.fixture
def session_env(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    import drumgame.main as main

    monkeypatch.setattr(main, "open_audio", lambda config: None)
    return main


def test_release_and_reopen_midi_hand_the_port_back(session_env, monkeypatch):
    main = session_env
    opened, closed = [], []

    def fake_open(config, args, hits, listener=None):
        port = SimpleNamespace(
            port_name="Fake kit", error=None, close=lambda: closed.append(len(opened))
        )
        opened.append(port)
        return port

    monkeypatch.setattr(main, "open_midi", fake_open)
    args = main.build_parser().parse_args([])
    session = main.Session(main.load_config(None, {}), args)
    try:
        assert session.connected and session.status == "MIDI: Fake kit"
        session.release_midi()
        assert session.midi is None and not session.connected and closed == [1]
        session.release_midi()  # releasing twice is harmless
        assert closed == [1]
        session.reopen_midi()
        assert session.connected and len(opened) == 2
    finally:
        session.close()


def test_reload_config_picks_up_saved_settings_and_survives_a_bad_file(
    session_env, capsys, tmp_path
):
    main = session_env
    from drumgame import saved

    args = main.build_parser().parse_args(["--no-midi"])
    session = main.Session(main.load_config(None, {}), args)
    try:
        assert session.config.audio_offset_s == 0.0
        saved.save({"audio": {"offset_ms": -25.0}})
        session.reload_config()
        assert session.config.audio_offset_s == pytest.approx(-0.025)
        keep = session.config
        broken = tmp_path / "broken.toml"
        broken.write_text("this is = [not valid toml")
        args.config = str(broken)
        session.reload_config()
        assert session.config is keep  # the old settings stay in force
        assert "bad config" in capsys.readouterr().err
    finally:
        session.close()


def test_a_practice_start_opens_paused_with_the_practice_keys_listed(pg):
    from drumgame.chart.demo import rock_beat
    from drumgame.config import load_config
    from drumgame.game.display import open_display
    from drumgame.game.screens.play import PlayScreen
    from drumgame.input.keyboard_in import KeyboardInput

    hits = queue.Queue()
    for paused in (True, False):
        screen = PlayScreen(
            open_display(800, 450, False), rock_beat(bars=2, bpm=240), load_config(), hits,
            KeyboardInput(hits, {}), "t", False, None, None, None, 1.0, paused,
        )  # fmt: skip
        screen.run(max_seconds=0.15)
        assert screen.clock.paused is paused
