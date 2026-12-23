"""Menu sounds and motion (M8)."""

import math

import numpy as np
import pytest

from drumgame import saved
from drumgame.config import load_config
from drumgame.game import theme
from drumgame.game.audio import AudioEngine
from drumgame.game.sounds import UI_PEAK, UI_SOUNDS, synth
from drumgame.game.ui_sounds import SILENT, UiSounds
from drumgame.settings import Settings

RATE = 44100


class Recorder:
    """Stands in for UiSounds and remembers what was played."""

    def __init__(self):
        self.played = []

    def play(self, name):
        self.played.append(name)

    def move(self):
        self.play("move")

    def select(self):
        self.play("select")

    def lock(self):
        self.play("lock")

    def prepare_difficulties(self):
        pass

    def difficulty(self, label, index):
        self.play(label)

    def back(self):
        self.play("back")

    def deny(self):
        self.play("deny")


# -- the sounds ---------------------------------------------------------------------


@pytest.mark.parametrize("name", UI_SOUNDS)
def test_each_menu_sound_is_short_quiet_and_starts_and_ends_softly(name):
    s = synth(name, RATE)
    assert s.shape[1] == 2 and 0.02 * RATE < len(s) < 0.3 * RATE
    assert np.abs(s).max() == pytest.approx(UI_PEAK * 32767, abs=2)  # quieter than the drums
    assert abs(int(s[0, 0])) < 0.1 * 32767  # begins near silence: no click
    assert np.abs(s[-len(s) // 10 :]).max() < 0.2 * np.abs(s).max()


def test_the_lock_sound_slams_then_rings_on_in_stereo():
    s = synth("lock", RATE).astype(np.float64)
    assert 1.5 * RATE < len(s) < 2.5 * RATE

    def loud(a: float, b: float) -> float:
        return float(np.sqrt((s[int(a * RATE) : int(b * RATE)] ** 2).mean()))

    slam, early, late = loud(0.06, 0.2), loud(0.6, 0.8), loud(1.4, 1.6)
    assert slam > early > late > 0  # the dry sound is over by 0.5 s: the rest is echo
    assert early > slam / 60  # and it can be heard
    assert np.abs(s[-20:]).max() < 0.01 * 32767  # it dies away without a click
    assert not np.array_equal(s[:, 0], s[:, 1])  # the hall is wider than the speaker


def test_menu_sounds_differ_and_unknown_names_are_refused():
    assert len({synth(n, RATE).tobytes() for n in UI_SOUNDS}) == len(UI_SOUNDS)
    with pytest.raises(KeyError):
        synth("fanfare", RATE)


def test_ui_sounds_play_through_the_engine_at_the_menu_volume():
    eng = AudioEngine(RATE, 512)
    volume = [50]
    sounds = UiSounds(eng, lambda: volume[0])
    sounds.select()
    assert eng._voices[-1][2] == pytest.approx(0.5)
    volume[0] = 20  # changed in the settings: next sound uses it
    sounds.move()
    assert eng._voices[-1][2] == pytest.approx(0.2)
    n = len(eng._voices)
    volume[0] = 0
    sounds.back()
    sounds.deny()
    assert len(eng._voices) == n  # silent means not even started
    out = eng.render(512)
    assert out.dtype == np.int16 and np.abs(out).max() > 0


def test_ui_sounds_do_nothing_without_a_device():
    UiSounds(None).move()
    UiSounds(None).deny()
    SILENT.select()
    SILENT.back()


# -- the settings --------------------------------------------------------------------


@pytest.fixture
def home(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    return tmp_path


def test_menu_volume_defaults_saves_and_is_checked(home):
    assert load_config().menu_volume == 50
    s = Settings.from_config(load_config())
    original = s.copy()
    s.step_volume("menu_volume", -1, big=True)
    assert s.changes(original) == {"audio": {"menu_volume": 30}}
    saved.save_section("audio", {"menu_volume": 0})
    assert load_config().menu_volume == 0
    saved.save_section("audio", {"menu_volume": -5})
    assert load_config().menu_volume == 50  # nonsense is ignored


# -- motion -------------------------------------------------------------------------


def test_approach_is_smooth_frame_rate_independent_and_never_overshoots():
    one = theme.approach(0.0, 1.0, 1 / 30)
    two = theme.approach(theme.approach(0.0, 1.0, 1 / 60), 1.0, 1 / 60)
    assert 0 < one < 1 and one == pytest.approx(two)  # two 60 fps frames = one 30 fps frame
    assert theme.approach(5.0, 5.0, 0.1) == 5.0
    assert theme.approach(0.0, 1.0, 0.0) == 0.0  # no time, no move
    x = 0.0
    for _ in range(300):
        x = theme.approach(x, 1.0, 1 / 60)
        assert x <= 1.0
    assert x == pytest.approx(1.0, abs=1e-6)
    assert theme.approach(0.0, 1.0, 99.0) < 1.0 and not math.isnan(theme.approach(0.0, 1.0, -1.0))


def test_entrance_staggers_and_settles():
    assert theme.entrance(10.0, 10.0, 0) == 0.0
    assert theme.entrance(10.0, 10.0, 3) == 0.0  # later items have not started
    assert theme.entrance(10.2, 10.0, 0) > theme.entrance(10.2, 10.0, 3) > 0.0  # staggered
    assert theme.entrance(11.0, 10.0, 5) == 1.0
    assert theme.entrance(9.0, 10.0, 0) == 0.0  # before it opened
    seq = [theme.entrance(10.0 + i / 100, 10.0, 0) for i in range(40)]
    assert seq == sorted(seq) and seq[-1] == 1.0


# -- the screens ---------------------------------------------------------------------


@pytest.fixture
def pg(home):
    import pygame

    pygame.display.init()
    pygame.font.init()
    yield pygame
    pygame.quit()


def key(pg, *keys):
    for k in keys:
        pg.event.post(pg.event.Event(pg.KEYDOWN, key=k, unicode="", mod=0))


def make_hub(pg, config=None):
    from drumgame.game.display import open_display
    from drumgame.game.pages import PAGES
    from drumgame.game.screens.hub import HubScreen, Status

    status = Status("MIDI: x", True, 0.0, True)
    hub = HubScreen(
        open_display(800, 450, False), config or load_config(), PAGES["main"], lambda: status
    )
    hub.sounds = Recorder()
    return hub


def test_hub_plays_move_select_back_and_deny(pg):
    hub = make_hub(pg)
    key(pg, pg.K_DOWN, pg.K_UP, pg.K_RETURN)
    assert hub.run(max_seconds=5).label == "Play"
    assert hub.sounds.played == ["move", "move", "select"]
    hub.sounds.played.clear()
    key(pg, pg.K_ESCAPE)
    hub.run(max_seconds=5)
    assert hub.sounds.played == ["back"]
    hub.sounds.played.clear()
    from drumgame.game.pages import Item, Page

    hub.page = Page("p", "P", (Item("soon", "", enabled=False),))
    hub.selected = 0
    key(pg, pg.K_RETURN)
    hub.run(max_seconds=0.2)
    assert hub.sounds.played == ["deny"]


def test_hub_confirm_dialog_sounds(pg):
    hub = make_hub(pg)
    key(pg, pg.K_RETURN)
    assert hub.confirm("Sure?", max_seconds=5)
    key(pg, pg.K_ESCAPE)
    assert not hub.confirm("Sure?", max_seconds=5)
    assert hub.sounds.played == ["select", "back"]


def test_hub_cards_slide_in_and_the_chosen_one_eases_out(pg):
    hub = make_hub(pg)
    hub.draw(100.0)  # first frame: just opened, everything still off to the left
    assert hub._born == 100.0 and hub._pull[hub.selected] == 0.0  # no time has passed yet
    hub.draw(100.0 + 1 / 60)
    first = hub._pull[hub.selected]
    assert 0 < first < 1
    hub.move(1)
    for i in range(1, 8):
        hub.draw(100.0 + i / 60)
    mid_new, mid_old = hub._pull[1], hub._pull[0]
    assert 0 < mid_new < 1 and 0 < mid_old <= first  # gliding, not jumping
    for i in range(8, 120):
        hub.draw(100.0 + i / 60)
    assert hub._pull[1] == pytest.approx(1.0, abs=0.01) and hub._pull[0] == pytest.approx(
        0.0, abs=0.01
    )
    hub.run(max_seconds=0.05)
    assert hub._born is not None  # run() reset it, and drawing set it again


def test_reduce_motion_makes_the_hub_and_list_instant(pg):
    config = load_config()
    config.reduce_motion = True
    hub = make_hub(pg, config)
    hub.selected = 2
    hub.draw(50.0)
    assert hub._pull[2] == 1.0 and hub._pull.get(0, 0.0) == 0.0  # no easing


def make_list(pg, config=None, songs=30):
    from pathlib import Path

    from drumgame.game.display import open_display
    from drumgame.game.screens.menu import MenuScreen
    from drumgame.library import ChartEntry, SongEntry
    from drumgame.scores import Scores

    lib = [
        SongEntry(f"Song {i:02}", "A", (ChartEntry("Easy", Path(f"/x/{i}")), ChartEntry("Hard", Path(f"/y/{i}"))),
                  Path("/x"), None, None, 120.0)
        for i in range(songs)
    ]  # fmt: skip
    menu = MenuScreen(
        open_display(800, 450, False),
        config or load_config(),
        lib,
        Scores(home_scores(pg)),
        None,
        "songs",
    )
    menu.sounds = Recorder()
    return menu


def home_scores(pg):
    import os
    from pathlib import Path

    return Path(os.environ["XDG_CONFIG_HOME"]) / "scores.json"


def test_song_list_sounds_only_when_something_changes(pg):
    menu = make_list(pg)
    key(pg, pg.K_UP)  # already at the top: nothing moved, nothing heard
    key(pg, pg.K_DOWN, pg.K_RIGHT, pg.K_TAB, pg.K_RETURN)
    assert menu.run(max_seconds=5) is not None
    assert menu.sounds.played == ["move", "Hard", "move", "lock"]
    menu.sounds.played.clear()
    menu.type_char("s")
    key(pg, pg.K_ESCAPE, pg.K_ESCAPE)  # clears the search, then leaves
    assert menu.run(max_seconds=5) is None
    assert menu.sounds.played == ["back", "back"]
    one = make_list(pg, songs=1)
    one.library[0] = type(one.library[0])(
        "One", "A", one.library[0].charts[:1], one.library[0].folder, None, None, 1.0
    )
    one.refresh()
    one.choose_chart(1)
    assert one.sounds.played == []  # a single difficulty has nothing to change to


def test_song_list_fan_glides_and_slides_in_unless_motion_is_reduced(pg):
    menu = make_list(pg)
    menu.draw(10.0)
    assert menu._born == 10.0 and menu._focus == 0.0
    menu.move(5)
    menu.draw(10.0 + 1 / 60)
    assert 0 < menu._focus < 5  # on its way
    for i in range(2, 120):
        menu.draw(10.0 + i / 60)
    assert menu._focus == pytest.approx(5.0, abs=0.01)
    config = load_config()
    config.reduce_motion = True
    still = make_list(pg, config)
    still.move(7)
    still.draw(3.0)
    assert still._focus == 7.0


def test_settings_and_warmup_screens_make_sounds(pg):
    from drumgame.game.display import open_display
    from drumgame.game.screens.settings import SettingsScreen
    from drumgame.game.screens.warmup import WarmupScreen

    s = SettingsScreen(open_display(800, 450, False), load_config())
    s.sounds = Recorder()
    key(pg, pg.K_DOWN, pg.K_RIGHT, pg.K_ESCAPE)
    s.run(max_seconds=5)
    assert s.sounds.played == ["move", "move", "back"]
    s.sounds.played.clear()
    s.keys_open = True
    key(pg, pg.K_DOWN, pg.K_RETURN, pg.K_BACKSPACE, pg.K_g)  # backspace is refused as a key
    s.run(max_seconds=0.3)
    assert s.sounds.played == ["move", "select", "deny", "select"]
    key(pg, pg.K_BACKSPACE)  # unbinding
    s.run(max_seconds=0.2)
    assert s.sounds.played[-1] == "back"

    w = WarmupScreen(open_display(800, 450, False), load_config())
    w.sounds = Recorder()
    key(pg, pg.K_DOWN, pg.K_RIGHT, pg.K_RETURN)
    assert w.run(max_seconds=5) is not None
    assert w.sounds.played == ["move", "move", "select"]
    key(pg, pg.K_ESCAPE)
    w.run(max_seconds=5)
    assert w.sounds.played[-1] == "back"


def test_the_session_hands_its_sounds_to_every_screen(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    from drumgame import main as game

    monkeypatch.setattr(game, "open_audio", lambda config: None)
    monkeypatch.setattr(
        game,
        "open_midi",
        lambda *a, **k: type(
            "M", (), {"port_name": None, "error": "x", "close": lambda self: None}
        )(),
    )
    args = game.build_parser().parse_args(["--songs", str(tmp_path), "--no-midi"])
    config = game.load_config(None, {})
    session = game.Session(config, args)
    try:
        assert isinstance(session.sounds, UiSounds)
        session.config.menu_volume = 0
        assert session.sounds._volume() == 0  # follows the live config
        session.config.menu_volume = 70
        assert session.sounds._volume() == 70
    finally:
        session.close()

    seen = []
    from drumgame.game.screens.hub import HubScreen
    from drumgame.game.screens.menu import MenuScreen
    from drumgame.game.screens.settings import SettingsScreen
    from drumgame.game.screens.warmup import WarmupScreen

    # Walk: Play (the song list), back, Setup > Settings, back, Training > Warm-ups, back, back, Esc.
    labels = iter(["Play", "Setup", "Settings", None, "Training", "Warm-ups", None, None])

    def run_hub(self, max_seconds=None):
        seen.append(self.sounds)
        label = next(labels)
        return None if label is None else next(i for i in self.page.items if i.label == label)

    monkeypatch.setattr(HubScreen, "run", run_hub)
    monkeypatch.setattr(MenuScreen, "run", lambda self, max_seconds=None: seen.append(self.sounds))
    monkeypatch.setattr(
        SettingsScreen, "run", lambda self, max_seconds=None: seen.append(self.sounds) or {}
    )
    monkeypatch.setattr(
        WarmupScreen, "run", lambda self, max_seconds=None: seen.append(self.sounds)
    )
    assert game.menu(game.load_config(None, {}), args) == 0
    assert len(seen) >= 8  # hubs and all three other screens
    assert all(isinstance(s, UiSounds) and s is not SILENT for s in seen)
    assert len({id(s) for s in seen}) == 1  # one set of sounds, shared by every screen
