import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from drumgame.library import ChartEntry, SongEntry, demo_song
from drumgame.scores import Best, Scores


def song(title, charts=("Easy", "Hard"), preview=None, banner=None, artist="A"):
    return SongEntry(title, artist, tuple(ChartEntry(c, Path(f"/x/{title}-{c}.dtx")) for c in charts),
                     Path("/x"), banner, preview, 120.0)  # fmt: skip


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    import pygame

    from drumgame.config import load_config
    from drumgame.game.display import open_display
    from drumgame.game.screens.menu import MenuScreen

    pygame.display.init()
    pygame.font.init()

    def build(songs, audio=None):
        return MenuScreen(open_display(800, 450, False), load_config(), songs,
                          Scores(tmp_path / "scores.json"), audio, "songs")  # fmt: skip

    def press(*keys, text=""):
        for k in keys:
            pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=k, unicode=text, mod=0))

    yield build, press, pygame
    pygame.quit()


SONGS = [song("Alpha"), song("Bravo", charts=("Only",)), song("Charlie")]


def test_navigation_clamps_and_enter_returns_the_choice(env):
    build, press, pg = env
    menu = build(SONGS)
    press(pg.K_UP, pg.K_DOWN, pg.K_DOWN, pg.K_DOWN, pg.K_DOWN, pg.K_RETURN)  # past the end: clamped
    chosen = menu.run(max_seconds=5)
    assert chosen is not None and chosen[0].title == "Charlie" and chosen[1].label == "Easy"


def test_escape_quits_with_no_choice(env):
    build, press, pg = env
    menu = build(SONGS)
    press(pg.K_ESCAPE)
    assert menu.run(max_seconds=5) is None


def test_difficulty_wraps_and_is_remembered_per_song(env):
    build, press, pg = env
    menu = build(SONGS)
    press(pg.K_RIGHT, pg.K_DOWN, pg.K_RIGHT, pg.K_UP, pg.K_RETURN)  # Alpha -> Hard, Bravo has one
    assert menu.run(max_seconds=5)[1].label == "Hard"
    press(pg.K_LEFT, pg.K_LEFT, pg.K_RETURN)  # Hard -> Easy -> (wrap) Hard
    assert menu.run(max_seconds=5)[1].label == "Hard"
    menu.selected = 1
    assert menu.chart == 0  # a one-chart song stays on its only chart


def test_page_home_end_and_typing_jump(env):
    build, press, pg = env
    many = [song(f"{c} song") for c in "abcdefghijklmnopqrstuvwxyz"]
    menu = build(many)
    press(pg.K_END, pg.K_RETURN)
    assert menu.run(max_seconds=5)[0].title == "z song"
    press(pg.K_HOME, pg.K_PAGEDOWN, pg.K_RETURN)
    assert menu.run(max_seconds=5)[0].title == "i song"  # eight down from "a"
    press(pg.K_UP, pg.K_PAGEUP, pg.K_PAGEUP, pg.K_RETURN)
    assert menu.run(max_seconds=5)[0].title == "a song"
    menu.selected = 0
    t = time.perf_counter()
    menu.type_char("m", t)
    assert menu.song.title == "m song"
    menu.type_char("x", t + 0.2)  # "mx" matches nothing: stays put
    assert menu.song.title == "m song"
    menu.type_char("q", t + 5.0)  # the earlier letters are forgotten
    assert menu.song.title == "q song"
    menu.type_char(" ", t + 5.1)  # spaces and control characters are ignored
    menu.type_char("\x1b", t + 5.1)
    assert menu.song.title == "q song"


def test_key_repeat_is_off_again_after_the_menu_closes(env):
    build, press, pg = env
    menu = build(SONGS)
    press(pg.K_ESCAPE)
    menu.run(max_seconds=5)
    assert pg.key.get_repeat() == (0, 0)  # a held drum key must be one hit, not a stream


def test_scores_and_messages_are_drawn(env):
    build, _press, _pg = env
    menu = build([demo_song(), *SONGS])
    menu.scores.record(SONGS[0].charts[0].path, Best(1000, 0.9, "A", 10))
    menu.selected = 1
    menu.show_message("Could not load x: broken")
    menu.draw()  # best score row, the message, the single-song hint
    menu.selected = 0
    menu.draw()  # the built-in beat: no banner, no score
    solo = build([demo_song()])
    solo.draw()  # "put charts in songs/" hint
    with pytest.raises(ValueError):
        build([])


def test_long_lists_scroll_and_a_missing_banner_is_fine(env, tmp_path):
    build, _press, _pg = env
    (tmp_path / "bad.png").write_bytes(b"not an image")
    many = [song(f"Song {i:02}", banner=tmp_path / "bad.png") for i in range(40)]
    menu = build(many)
    for i in (0, 20, 39):
        menu.selected = i
        menu.draw()


def test_preview_plays_after_a_rest_stops_on_move_and_survives_a_bad_clip(env, tmp_path):
    build, _press, _pg = env
    miniaudio = pytest.importorskip("miniaudio")
    import wave

    from drumgame.game.audio import AudioEngine

    wav = tmp_path / "clip.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(22050)
        w.writeframes((np.sin(np.arange(22050) / 10) * 8000).astype("<i2").tobytes())
    (tmp_path / "bad.ogg").write_bytes(b"garbage")
    songs = [song("A", preview=wav), song("B", preview=tmp_path / "bad.ogg"), song("C")]
    eng = AudioEngine(44100, 1024)
    assert eng.open(backends=[miniaudio.Backend.NULL]), eng.error
    try:
        menu = build(songs, eng)
        t = 100.0
        menu._update_preview(t)  # the first look at song A: starts waiting
        assert not eng.playing
        menu._update_preview(t + 0.1)
        assert not eng.playing  # not rested long enough
        deadline = time.time() + 5
        while not eng.playing and time.time() < deadline:
            menu._update_preview(t + 1.0)
            time.sleep(0.02)
        assert eng.playing and not eng.at_end
        menu.selected = 1  # move: it goes quiet at once
        menu._update_preview(t + 2.0)
        assert not eng.playing
        for step in range(40):  # a clip that will not decode: silence, no crash
            menu._update_preview(t + 3.0 + step * 0.1)
            time.sleep(0.01)
        assert not eng.playing
        menu.selected = 2  # no preview at all
        menu._update_preview(t + 9.0)
        menu._update_preview(t + 10.0)
        assert not eng.playing
    finally:
        eng.close()


# -- main.menu and Session.play_chart ----------------------------------------


@pytest.fixture
def quiet_main(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    import drumgame.main as main

    monkeypatch.setattr(main, "open_audio", lambda config: None)
    return main


def test_menu_loop_plays_what_is_chosen_and_survives_a_broken_chart(
    quiet_main, monkeypatch, tmp_path, capsys
):
    main = quiet_main
    songs = tmp_path / "songs"
    songs.mkdir()
    (songs / "good.dtx").write_bytes(b"#TITLE: Good\n#BPM: 120\n#00013: 01\n")
    (songs / "bad.gp5").write_bytes(b"not a guitar pro file")
    from drumgame.game.screens.menu import MenuScreen

    picks = iter(["Rock Beat", "bad", "Good", None])

    def fake_run(self, max_seconds=None):
        want = next(picks)
        if want is None:
            return None
        self.selected = next(i for i, s in enumerate(self.songs) if s.title == want)
        return self.choice()

    played = []

    def fake_play(self, chart, chart_path, scores=None):
        played.append((chart.title, chart_path))
        return SimpleNamespace(), SimpleNamespace()

    monkeypatch.setattr(MenuScreen, "run", fake_run)
    monkeypatch.setattr(main.Session, "play_chart", fake_play)
    args = main.build_parser().parse_args(["--songs", str(songs), "--no-midi"])
    assert main.menu(main.load_config(None, {}), args) == 0
    assert [p[0] for p in played] == ["Rock Beat (built-in)", "Good"]  # the bad one was skipped
    assert "could not load" in capsys.readouterr().err


def make_session(main, tmp_path, monkeypatch):
    args = main.build_parser().parse_args(["--no-midi"])
    return main.Session(main.load_config(None, {}), args)


@pytest.mark.parametrize(
    "finished, failed, practised, total, recorded",
    [
        (True, False, False, 10, True),
        (True, True, False, 10, False),  # failed
        (False, False, False, 10, False),  # quit part way
        (True, False, True, 10, False),  # slowed down or looped
        (True, False, False, 0, False),  # nothing to play
    ],
)
def test_a_score_is_recorded_only_for_an_ordinary_finished_run(
    quiet_main, monkeypatch, tmp_path, finished, failed, practised, total, recorded
):
    main = quiet_main
    import drumgame.game.screens.play as play
    from drumgame.chart.demo import rock_beat

    stats = SimpleNamespace(
        score=900, accuracy=0.9, max_combo=7, total=total, perfect=1, good=1, miss=0, stray=0
    )

    class FakePlay:
        def __init__(self, *a, **k):
            self.finished, self.failed, self.used_practice = finished, failed, practised

        def run(self):
            return stats

    monkeypatch.setattr(play, "PlayScreen", FakePlay)
    session = make_session(main, tmp_path, monkeypatch)
    scores = Scores(tmp_path / "s.json")
    try:
        session.play_chart(rock_beat(bars=1), None, scores)
    finally:
        session.close()
    assert (scores.best(None) is not None) is recorded


def test_no_chart_argument_opens_the_menu_and_a_chart_goes_straight_to_play(
    quiet_main, monkeypatch, tmp_path
):
    main = quiet_main
    calls = []
    monkeypatch.setattr(main, "menu", lambda config, args: calls.append("menu") or 0)
    monkeypatch.setattr(
        main, "play", lambda config, args, chart, path=None: calls.append("play") or 0
    )
    assert main.main([]) == 0
    assert (
        main.main(["--save-chart", str(tmp_path / "beat.json")]) == 0
    )  # the built-in beat, saved: no menu
    assert main.main(["whatever-does-not-exist.dtx"]) == 2
    assert calls == ["menu"]
