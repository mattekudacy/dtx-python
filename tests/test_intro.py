"""The details screen between the song list and the game."""

from pathlib import Path

import pytest

from drumgame.game.screens import intro
from drumgame.library import ChartEntry, SongEntry
from drumgame.scores import Best


def test_progress_runs_from_zero_to_one_and_clamps():
    assert intro.progress(-1) == 0.0
    assert intro.progress(intro.SHOW_S / 2) == pytest.approx(0.5)
    assert intro.progress(99) == 1.0


def test_the_fade_only_happens_at_the_very_end():
    assert intro.fade_alpha(0.0) == 0
    assert intro.fade_alpha(intro.SHOW_S - intro.FADE_S) == 0
    mid = intro.fade_alpha(intro.SHOW_S - intro.FADE_S / 2)
    assert 100 < mid < 160
    assert intro.fade_alpha(intro.SHOW_S) == 255 and intro.fade_alpha(99) == 255


@pytest.fixture
def pg(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(intro, "SHOW_S", 0.6)  # keep the tests quick
    import pygame

    pygame.display.init()
    pygame.font.init()
    yield pygame
    pygame.quit()


SONG = SongEntry(
    "A Very Long Song Title That Will Not Fit On One Line Of The Screen At All",
    "Some Artist",
    (ChartEntry("Easy", Path("/x/e.dtx"), 22), ChartEntry("Master", Path("/x/m.dtx"), 91)),
    Path("/x"),
    None,
    None,
    142.0,
)


def make(size=(1280, 720), best=None, mode="", cover=True):
    from drumgame.config import load_config
    from drumgame.game.display import open_display

    surface = open_display(*size, False)

    def tile(sz):
        import pygame

        s = pygame.Surface(sz)
        s.fill((200, 40, 40))
        return s

    return intro.SongIntroScreen(surface, load_config(), SONG, SONG.charts[1], 1, best,
                                 tile if cover else None, mode)  # fmt: skip


def key(pg, k):
    pg.event.post(pg.event.Event(pg.KEYDOWN, key=k, unicode="", mod=0))


def test_it_moves_on_by_itself_when_the_time_is_up(pg):
    s = make()
    start = pg.time.get_ticks()
    assert s.run(max_seconds=5) is True
    assert pg.time.get_ticks() - start >= 500  # it waited, not skipped


def test_enter_and_a_click_go_now_and_escape_or_right_click_go_back(pg):
    s = make()
    key(pg, pg.K_RETURN)
    assert s.run(max_seconds=5) is True
    key(pg, pg.K_ESCAPE)
    assert s.run(max_seconds=5) is False
    key(pg, pg.K_BACKSPACE)
    assert s.run(max_seconds=5) is False
    pg.event.post(pg.event.Event(pg.MOUSEBUTTONDOWN, pos=(5, 5), button=3))
    assert s.run(max_seconds=5) is False
    pg.event.post(pg.event.Event(pg.MOUSEBUTTONDOWN, pos=(5, 5), button=1))
    assert s.run(max_seconds=5) is True


def test_going_now_is_quicker_than_waiting(pg, monkeypatch):
    monkeypatch.setattr(intro, "SHOW_S", 3.0)
    s = make()
    key(pg, pg.K_RETURN)
    start = pg.time.get_ticks()
    assert s.run(max_seconds=10) is True
    assert pg.time.get_ticks() - start < 1500  # it did not sit out the three seconds


def test_closing_the_window_is_reported(pg):
    s = make()
    pg.event.post(pg.event.Event(pg.QUIT))
    assert s.run(max_seconds=5) is False and s.quit_requested


def test_the_screen_shows_the_song_its_difficulty_and_the_best_score(pg, monkeypatch):
    from drumgame.game import ui

    s = make(best=Best(48210, 0.947, "A", 312), mode="PRACTICE")
    drawn: list[str] = []
    real = ui.Text.draw
    fancy_real = ui.fancy
    tabular_real = ui.Text.tabular

    def rec(self, target, string, *a, **k):
        drawn.append(string)
        return real(self, target, string, *a, **k)

    def rec_fancy(text, target, string, *a, **k):
        drawn.append(string)
        return fancy_real(text, target, string, *a, **k)

    def rec_tab(self, target, string, *a, **k):
        drawn.append(string)
        return tabular_real(self, target, string, *a, **k)

    monkeypatch.setattr(ui.Text, "draw", rec)
    monkeypatch.setattr(ui, "fancy", rec_fancy)
    monkeypatch.setattr(ui.Text, "tabular", rec_tab)
    s.draw(5.0, 1.0)
    joined = " | ".join(drawn)
    assert "Some Artist" in joined and "142 BPM" in joined
    assert "MASTER" in joined.upper() and "Lv 9.1" in joined
    assert "48,210" in joined and "94.7%" in joined and "312" in joined
    assert "PRACTICE" in joined
    assert any(x.startswith("A Very Long") for x in drawn)  # the title, shortened to fit


def test_a_song_with_no_score_says_so(pg, monkeypatch):
    from drumgame.game import ui

    s = make(best=None)
    drawn: list[str] = []
    real = ui.Text.draw
    monkeypatch.setattr(
        ui.Text,
        "draw",
        lambda self, t, string, *a, **k: (drawn.append(string), real(self, t, string, *a, **k))[1],
    )
    s.draw(5.0, 1.0)
    assert any("No score yet" in x for x in drawn)


@pytest.mark.parametrize("size", [(1280, 720), (1024, 640), (1920, 1080), (800, 450)])
@pytest.mark.parametrize("calm", [False, True])
def test_it_draws_at_every_size_with_and_without_motion_and_a_cover(pg, size, calm):
    for best in (None, Best(1, 0.5, "C", 2)):
        for cover in (True, False):
            s = make(size, best, "SPEED TRAINER", cover)
            s.config.reduce_motion = calm
            for elapsed in (0.0, 0.3, 1.0, 5.0):
                s.draw(10.0 + elapsed, elapsed)


def test_the_screen_goes_black_at_the_end(pg):
    s = make()
    s.draw(10.0, intro.SHOW_S)
    assert tuple(s.screen.get_at((640, 360)))[:3] == (0, 0, 0)
    s.draw(10.0, 0.0)
    assert tuple(s.screen.get_at((640, 360)))[:3] != (0, 0, 0)


def test_the_menu_flow_shows_the_intro_before_playing_and_back_skips_the_play(
    monkeypatch, tmp_path
):
    """Choosing a song opens the intro; Esc there returns to the list without playing."""
    from types import SimpleNamespace

    from drumgame import main
    from drumgame.game.screens import intro as intro_mod

    shown = []

    class FakeIntro:
        def __init__(self, surface, config, song, chart, index, best, cover, mode):
            shown.append((song.title, chart.label, index, best, mode))
            self.quit_requested = False
            self.sounds = None

        def run(self):
            return len(shown) > 1  # the first time Esc, the second time go

    monkeypatch.setattr(intro_mod, "SongIntroScreen", FakeIntro)
    scores = SimpleNamespace(best=lambda path: Best(10, 0.9, "B", 5))
    songs = SimpleNamespace(chart_index={SONG: 1}, cover=lambda s, sz: None)
    session = SimpleNamespace(surface=None, config=None, sounds=None, quit_requested=False)
    choice = (SONG, SONG.charts[1])
    assert main.show_intro(session, songs, scores, choice, "PRACTICE") is False
    assert main.show_intro(session, songs, scores, choice, "") is True
    assert shown[0] == (SONG.title, "Master", 1, Best(10, 0.9, "B", 5), "PRACTICE")
