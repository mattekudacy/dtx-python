import time
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar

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


def test_page_home_and_end_jump(env):
    build, press, pg = env
    many = [song(f"{c} song") for c in "abcdefghijklmnopqrstuvwxyz"]
    menu = build(many)
    press(pg.K_END, pg.K_RETURN)
    assert menu.run(max_seconds=5)[0].title == "z song"
    press(pg.K_HOME, pg.K_PAGEDOWN, pg.K_RETURN)
    assert menu.run(max_seconds=5)[0].title == "g song"  # a page is six songs
    press(pg.K_UP, pg.K_PAGEUP, pg.K_PAGEUP, pg.K_RETURN)
    assert menu.run(max_seconds=5)[0].title == "a song"


def test_typing_searches_titles_and_artists_and_enter_plays_a_match(env):
    build, press, pg = env
    songs = [
        song("Alpha", artist="Zed"),
        song("Bravo", artist="Yan"),
        song("Charlie", artist="Yan"),
    ]
    menu = build(songs)
    press(pg.K_y, text="y")
    press(pg.K_a, text="a")
    press(pg.K_n, text="n")
    press(pg.K_DOWN, pg.K_RETURN)
    chosen = menu.run(max_seconds=5)
    assert menu.query == "yan"
    assert [s.title for s in menu.songs] == ["Bravo", "Charlie"]  # by artist, Alpha is Zed's
    assert chosen[0].title == "Charlie"


def test_backspace_and_escape_undo_a_search_before_leaving(env):
    build, press, pg = env
    menu = build(SONGS)
    for ch in "bra":
        menu.type_char(ch)
    assert [s.title for s in menu.songs] == ["Bravo"]
    press(pg.K_BACKSPACE)
    press(pg.K_ESCAPE)  # clears "br" and stays
    press(pg.K_ESCAPE)  # now leaves
    assert menu.run(max_seconds=5) is None
    assert menu.query == "" and len(menu.songs) == 3


def test_search_edge_cases(env):
    build, press, pg = env
    menu = build(SONGS)
    menu.type_char(" ")  # no leading space
    menu.type_char("\x1b")  # no control characters
    assert menu.query == ""
    menu.type_char("q")
    menu.type_char(" ")
    menu.type_char("z")
    assert menu.query == "q z"  # inner spaces are fine
    assert menu.songs == [] and menu.song is None and menu.chart == 0
    assert menu.choice() is None
    press(pg.K_RETURN, pg.K_LEFT, pg.K_RIGHT, pg.K_DOWN, pg.K_END, pg.K_ESCAPE, pg.K_ESCAPE)
    assert (
        menu.run(max_seconds=5) is None
    )  # Enter, arrows and End with nothing to pick are harmless
    for _ in range(60):
        menu.type_char("x")
    assert len(menu.query) <= 40


def test_search_keeps_the_chosen_song_and_each_songs_difficulty(env):
    build, _press, _pg = env
    menu = build(SONGS)
    menu.selected = 2  # Charlie
    menu.choose_chart(1)
    assert menu.chart == 1
    menu.type_char("c")  # still shown: Charlie stays chosen, on the same difficulty
    assert menu.song.title == "Charlie" and menu.chart == 1
    menu.clear_query()
    assert menu.song.title == "Charlie" and menu.chart == 1


def test_tab_cycles_the_sort_and_the_built_in_beat_stays_first(env):
    build, press, pg = env
    songs = [demo_song(), song("Zulu", artist="Aaa"), song("Alpha", artist="Zzz")]
    menu = build(songs)
    assert [s.title for s in menu.songs] == ["Rock Beat", "Alpha", "Zulu"]
    press(pg.K_TAB, pg.K_ESCAPE)
    menu.run(max_seconds=5)
    assert menu.sort_mode == "Artist"
    assert [s.title for s in menu.songs] == ["Rock Beat", "Zulu", "Alpha"]
    menu.scores.record(songs[2].charts[0].path, Best(500, 0.7, "C", 5))
    menu.cycle_sort()  # BPM: every song has 120, so the title decides
    menu.cycle_sort()  # Best: the played one first
    assert menu.sort_mode == "Best"
    assert [s.title for s in menu.songs] == ["Rock Beat", "Alpha", "Zulu"]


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
    menu.draw(1.0)  # best score row, the message, the single-song hint
    menu.selected = 0
    menu.draw(1.0)  # the built-in beat: no banner, no score
    solo = build([demo_song()])
    solo.draw(1.0)
    solo.query = "nothing"
    solo.refresh()
    solo.draw(1.0)  # no matches
    with pytest.raises(ValueError):
        build([])


def test_long_lists_scroll_and_a_missing_banner_is_fine(env, tmp_path):
    build, _press, _pg = env
    (tmp_path / "bad.png").write_bytes(b"not an image")
    many = [song(f"Song {i:02}", banner=tmp_path / "bad.png") for i in range(40)]
    menu = build(many)
    for i in (0, 20, 39):
        menu.selected = i
        menu.draw(1.0)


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
    from drumgame import saved

    saved.save_section("video", {"hints": True})  # past the first-run tip
    return main


def test_the_first_run_says_how_to_show_the_controls(quiet_main, monkeypatch, tmp_path):
    from drumgame import saved
    from drumgame.game.screens.hub import HubScreen

    shown = []
    monkeypatch.setattr(HubScreen, "show_message", lambda self, m, seconds=6.0: shown.append(m))
    script_hubs(monkeypatch, [None, None])
    quiet_main.main(["--no-midi", "--songs", str(tmp_path)])
    assert shown == []  # F1 was used before
    saved.reset()
    quiet_main.main(["--no-midi", "--songs", str(tmp_path)])
    assert len(shown) == 1 and "F1" in shown[0]


def script_hubs(monkeypatch, labels):
    """Make each hub page return, in turn, the item with the next label (None = Esc)."""
    from drumgame.game.screens.hub import HubScreen

    todo = iter(labels)

    def fake_run(self, max_seconds=None):
        label = next(todo)
        if label is None:
            return None
        return next(i for i in self.page.items if i.label == label)

    monkeypatch.setattr(HubScreen, "run", fake_run)
    return todo


def test_menu_loop_plays_what_is_chosen_and_survives_a_broken_chart(
    quiet_main, monkeypatch, tmp_path, capsys
):
    main = quiet_main
    songs = tmp_path / "songs"
    songs.mkdir()
    (songs / "good.dtx").write_bytes(b"#TITLE: Good\n#BPM: 120\n#00013: 01\n")
    (songs / "bad.gp5").write_bytes(b"not a guitar pro file")
    from drumgame.game.screens.menu import MenuScreen

    picks = iter(["Rock Beat", "bad", "Good", None, "Good", None])

    def fake_run(self, max_seconds=None):
        want = next(picks)
        if want is None:
            return None
        self.selected = next(i for i, s in enumerate(self.songs) if s.title == want)
        return self.choice()

    played = []

    def fake_play(
        self, chart, chart_path, scores=None, practice=False, trainer=False, wait=False, watch=False
    ):
        played.append((chart.title, practice))
        return SimpleNamespace(), SimpleNamespace()

    monkeypatch.setattr(MenuScreen, "run", fake_run)
    monkeypatch.setattr(main.Session, "play_chart", fake_play)
    # main menu: Play (three picks, one broken), then Training > Practise a song, back, Esc.
    script_hubs(monkeypatch, ["Play", "Training", "Practise a song", None, None])
    args = main.build_parser().parse_args(["--songs", str(songs), "--no-midi"])
    assert main.menu(main.load_config(None, {}), args) == 0
    assert played == [("Rock Beat (built-in)", False), ("Good", False), ("Good", True)]
    assert "could not load" in capsys.readouterr().err  # the broken one was skipped


def test_quit_item_and_closing_the_window_both_leave(quiet_main, monkeypatch, tmp_path):
    main = quiet_main
    args = main.build_parser().parse_args(["--songs", str(tmp_path), "--no-midi"])
    script_hubs(monkeypatch, ["Quit"])
    assert main.menu(main.load_config(None, {}), args) == 0
    from drumgame.game.screens.hub import HubScreen

    def closed(self, max_seconds=None):
        self.quit_requested = True
        return None

    monkeypatch.setattr(HubScreen, "run", closed)
    assert main.menu(main.load_config(None, {}), args) == 0


def test_setup_actions_show_their_result_and_reset_asks_first(quiet_main, monkeypatch, tmp_path):
    main = quiet_main
    from drumgame import saved
    from drumgame.game.screens.hub import HubScreen

    shown = []
    monkeypatch.setattr(HubScreen, "show_message", lambda self, m, seconds=6.0: shown.append(m))
    monkeypatch.setattr(main, "run_calibration", lambda session: "Saved: timing offset -12 ms.")
    answers = iter([False, True])
    monkeypatch.setattr(HubScreen, "confirm", lambda self, q, d="", max_seconds=None: next(answers))
    saved.save({"audio": {"offset_ms": -12.0}})
    args = main.build_parser().parse_args(["--songs", str(tmp_path), "--no-midi"])
    script_hubs(
        monkeypatch,
        ["Setup", "Calibrate latency", "Learn my pads", "Reset saved settings",
         "Reset saved settings", None, None],
    )  # fmt: skip
    assert main.menu(main.load_config(None, {}), args) == 0
    assert shown[0] == "Saved: timing offset -12 ms."
    assert "--no-midi" in shown[1]  # learning needs a kit
    assert saved.load_saved() == {}  # the first reset was declined, the second went through
    assert shown[-1] == "Saved settings removed."
    assert len(shown) == 3  # a declined reset says nothing


def test_run_learn_without_midi_input_says_so_and_keeps_midi_open(quiet_main, monkeypatch):
    main = quiet_main
    session = make_session(main, None, monkeypatch)
    try:
        session.args.no_midi = False
        monkeypatch.setattr(
            main,
            "open_midi",
            lambda *a, **k: SimpleNamespace(port_name=None, error="no port", close=lambda: None),
        )
        assert "could not open a MIDI input (no port)" in main.run_learn(session)
        reopened = []
        monkeypatch.setattr(session, "reopen_midi", lambda: reopened.append(True))
        main.run_learn(session)
        assert reopened  # it hands the port back even when learning failed
    finally:
        session.close()


def test_status_strip_knows_whether_the_player_has_calibrated(quiet_main, tmp_path):
    main = quiet_main
    from drumgame import saved

    session = make_session(main, tmp_path, None)
    try:
        assert not main.status_of(session).calibrated
        saved.save({"audio": {"offset_ms": 0.0}})
        assert main.status_of(session).calibrated  # an offset of exactly 0 still counts
        status = main.status_of(session)
        assert status.midi == "Keyboard only (MIDI off)" and not status.midi_ok
    finally:
        session.close()


def make_session(main, tmp_path, monkeypatch):
    args = main.build_parser().parse_args(["--no-midi"])
    return main.Session(main.load_config(None, {}), args)


@pytest.mark.parametrize(
    "finished, practised, total, recorded",
    [
        (True, False, 10, True),
        (False, False, 10, False),  # quit part way
        (True, True, 10, False),  # slowed down or looped
        (True, False, 0, False),  # nothing to play
    ],
)
def test_a_score_is_recorded_only_for_an_ordinary_finished_run(
    quiet_main, monkeypatch, tmp_path, finished, practised, total, recorded
):
    main = quiet_main
    import drumgame.game.screens.play as play
    from drumgame.chart.demo import rock_beat

    stats = SimpleNamespace(
        score=900, accuracy=0.9, max_combo=7, total=total, perfect=1, good=1, miss=0, stray=0
    )

    class FakePlay:
        def __init__(self, *a, **k):
            self.finished, self.used_practice = finished, practised
            self.weak_spots, self.recorded = [], []
            self.offset_saved = False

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


def test_settings_are_saved_and_reach_the_running_session(quiet_main, monkeypatch, tmp_path):
    main = quiet_main
    import pygame

    from drumgame import saved
    from drumgame.game.screens.hub import HubScreen
    from drumgame.game.screens.settings import SettingsScreen

    shown = []
    monkeypatch.setattr(HubScreen, "show_message", lambda self, m, seconds=6.0: shown.append(m))
    seen = {}

    def fake_run(self, max_seconds=None):
        self.values.step_offset(1, big=True)
        self.values.assign("snare", "g")
        return self.changes

    monkeypatch.setattr(SettingsScreen, "run", fake_run)
    real_close = main.Session.close

    def close(self):
        seen["keymap"] = dict(self.keyboard.keymap)
        seen["offset"] = self.config.audio_offset_s
        real_close(self)

    monkeypatch.setattr(main.Session, "close", close)
    args = main.build_parser().parse_args(["--songs", str(tmp_path), "--no-midi"])
    script_hubs(monkeypatch, ["Setup", "Settings", None, None])
    assert main.menu(main.load_config(None, {}), args) == 0
    assert shown == ["Settings saved."]
    assert saved.load_saved()["audio"] == {"offset_ms": 10}
    assert seen["offset"] == 0.01
    assert seen["keymap"][pygame.K_g] == "snare" and pygame.K_d not in seen["keymap"]


def test_closing_the_window_inside_settings_leaves_the_game(quiet_main, monkeypatch, tmp_path):
    main = quiet_main
    from drumgame.game.screens.settings import SettingsScreen

    def closed(self, max_seconds=None):
        self.quit_requested = True
        return {}

    monkeypatch.setattr(SettingsScreen, "run", closed)
    args = main.build_parser().parse_args(["--songs", str(tmp_path), "--no-midi"])
    script_hubs(monkeypatch, ["Setup", "Settings"])  # a third hub would run out of script
    assert main.menu(main.load_config(None, {}), args) == 0


def test_trainer_and_warmups_start_what_they_say(quiet_main, monkeypatch, tmp_path):
    main = quiet_main
    from drumgame.game.screens.menu import MenuScreen
    from drumgame.game.screens.warmup import WarmupScreen

    picks = iter(["Rock Beat", None])

    def fake_pick(self, max_seconds=None):
        want = next(picks)
        if want is None:
            return None
        self.selected = next(i for i, s in enumerate(self.songs) if s.title == want)
        return self.choice()

    asks = iter([(("Paradiddles",), 90), (("Triplets",), 70), None])
    monkeypatch.setattr(MenuScreen, "run", fake_pick)
    monkeypatch.setattr(WarmupScreen, "run", lambda self, max_seconds=None: next(asks))
    played = []

    def fake_play(
        self, chart, chart_path, scores=None, practice=False, trainer=False, wait=False, watch=False
    ):
        played.append((chart.title, chart_path, practice, trainer))
        return SimpleNamespace(closed=False, finished=False), SimpleNamespace()

    monkeypatch.setattr(main.Session, "play_chart", fake_play)
    script_hubs(monkeypatch, ["Training", "Speed trainer", "Warm-ups", None, None])
    args = main.build_parser().parse_args(["--songs", str(tmp_path), "--no-midi"])
    assert main.menu(main.load_config(None, {}), args) == 0
    assert played == [
        ("Rock Beat (built-in)", None, True, True),  # the trainer: practice on, trainer armed
        ("Paradiddles at 90 BPM", None, False, False),  # warm-ups need no file and set no record
        ("Triplets at 70 BPM", None, False, False),
    ]


def test_closing_the_window_in_the_warmup_picker_leaves_the_game(quiet_main, monkeypatch, tmp_path):
    main = quiet_main
    from drumgame.game.screens.warmup import WarmupScreen

    def closed(self, max_seconds=None):
        self.quit_requested = True

    monkeypatch.setattr(WarmupScreen, "run", closed)
    script_hubs(monkeypatch, ["Training", "Warm-ups"])
    args = main.build_parser().parse_args(["--songs", str(tmp_path), "--no-midi"])
    assert main.menu(main.load_config(None, {}), args) == 0


def test_the_trainer_starts_slow_unless_a_speed_was_asked_for():
    from drumgame.main import TRAINER_START_SPEED

    assert 0.5 <= TRAINER_START_SPEED < 1.0


def test_weak_spots_item_uses_the_last_run_and_explains_when_there_is_none(
    quiet_main, monkeypatch, tmp_path
):
    main = quiet_main
    from drumgame.chart.demo import rock_beat
    from drumgame.game.screens.hub import HubScreen

    shown = []
    monkeypatch.setattr(HubScreen, "show_message", lambda self, m, seconds=6.0: shown.append(m))
    played = []

    def fake_play(self, chart, chart_path, scores=None, practice=False, trainer=False, weak=None):
        played.append((chart.title, chart_path, practice, weak))
        return SimpleNamespace(), SimpleNamespace()

    monkeypatch.setattr(main.Session, "play_chart", fake_play)
    args = main.build_parser().parse_args(["--songs", str(tmp_path), "--no-midi"])
    script_hubs(monkeypatch, ["Training", "Weak spots", None, None])
    assert main.menu(main.load_config(None, {}), args) == 0
    assert played == [] and "play a song all the way through" in shown[0]

    # With a run behind it, the item plays that chart with those bars.
    real_init = main.Session.__init__

    def init(self, *a, **k):
        real_init(self, *a, **k)
        self.last_run = main.LastRun(rock_beat(bars=2), "x.dtx", [(1, 2)])

    monkeypatch.setattr(main.Session, "__init__", init)
    script_hubs(monkeypatch, ["Training", "Weak spots", None, None])
    assert main.menu(main.load_config(None, {}), args) == 0
    assert played == [("Rock Beat (built-in)", "x.dtx", True, [(1, 2)])]


def test_timing_test_item_plays_the_quarter_note_chart(quiet_main, monkeypatch, tmp_path):
    main = quiet_main
    played = []

    def fake_play(self, chart, chart_path, scores=None, practice=False, trainer=False, weak=None):
        played.append((chart.title, chart_path, len(chart.notes), practice))
        return SimpleNamespace(), SimpleNamespace()

    monkeypatch.setattr(main.Session, "play_chart", fake_play)
    script_hubs(monkeypatch, ["Training", "Timing test", None, None])
    args = main.build_parser().parse_args(["--songs", str(tmp_path), "--no-midi"])
    assert main.menu(main.load_config(None, {}), args) == 0
    assert played == [("Timing test at 90 BPM", None, 64, False)]  # 16 bars of four


def test_play_chart_remembers_weak_spots_and_hands_them_to_the_screen(
    quiet_main, monkeypatch, tmp_path
):
    main = quiet_main
    import drumgame.game.screens.play as play
    from drumgame.chart.demo import rock_beat

    stats = SimpleNamespace(
        score=0, accuracy=0.5, max_combo=0, total=4, perfect=0, good=0, miss=4, stray=0
    )
    given = []

    class FakePlay:
        weak_spots: ClassVar[list] = []
        offset_saved = False

        def __init__(self, *a, **k):
            self.finished, self.used_practice = True, False
            self.weak_spots = [(0, 1)]

        def set_weak_spots(self, spots):
            given.append(spots)

        def run(self):
            return stats

    monkeypatch.setattr(play, "PlayScreen", FakePlay)
    session = make_session(main, tmp_path, monkeypatch)
    try:
        assert session.last_run is None
        chart = rock_beat(bars=2)
        session.play_chart(chart, "a.dtx", None, practice=True, weak=[(3, 4)])
        assert given == [[(3, 4)]]
        assert session.last_run.chart is chart and session.last_run.weak == [(0, 1)]
        assert session.last_run.path == "a.dtx"
    finally:
        session.close()


# -- the mouse -----------------------------------------------------------------


def _click(pg, pos, button=1):
    pg.event.post(pg.event.Event(pg.MOUSEBUTTONDOWN, pos=pos, button=button))


def _at(menu, tag):
    rect = menu.zones.find(tag)
    assert rect is not None, tag
    return rect.center


def test_clicking_a_card_selects_it_and_clicking_it_again_plays_it(env):
    build, _press, pg = env
    menu = build(SONGS)
    menu.draw(3.0)
    _click(pg, _at(menu, ("song", 2)))
    assert menu.run(max_seconds=0.3) is None  # the first click only chooses
    assert menu.selected == 2
    menu.draw(3.0)
    _click(pg, _at(menu, ("song", 2)))
    chosen = menu.run(max_seconds=5)
    assert chosen is not None and chosen[0].title == "Charlie"


def test_hovering_a_card_moves_the_selection(env):
    build, _press, pg = env
    menu = build(SONGS)
    menu.draw(3.0)
    pg.event.post(
        pg.event.Event(pg.MOUSEMOTION, pos=_at(menu, ("song", 1)), rel=(0, 0), buttons=(0, 0, 0))
    )
    menu.run(max_seconds=0.3)
    assert menu.selected == 1


def test_clicking_a_difficulty_tab_picks_that_chart(env):
    build, _press, pg = env
    menu = build(SONGS)
    menu.draw(3.0)
    _click(pg, _at(menu, ("chart", 1)))
    menu.run(max_seconds=0.3)
    assert menu.chart == 1
    menu.draw(3.0)
    _click(pg, _at(menu, "start"))
    chosen = menu.run(max_seconds=5)
    assert chosen is not None and chosen[1].label == "Hard"


def test_clicking_sort_cycles_it_and_right_click_leaves(env):
    build, _press, pg = env
    menu = build(SONGS)
    menu.draw(3.0)
    before = menu.sort_mode
    _click(pg, _at(menu, "sort"))
    menu.run(max_seconds=0.3)
    assert menu.sort_mode != before
    _click(pg, (3, 3), button=3)
    assert menu.run(max_seconds=5) is None


def test_the_header_is_a_back_button_and_the_wheel_scrolls(env):
    build, _press, pg = env
    menu = build(SONGS)
    menu.draw(3.0)
    pg.event.post(pg.event.Event(pg.MOUSEWHEEL, x=0, y=-1))  # one notch down = three songs
    menu.run(max_seconds=0.3)
    assert menu.selected == len(SONGS) - 1  # clamped at the end
    menu.draw(3.0)
    _click(pg, _at(menu, "back"))
    assert menu.run(max_seconds=5) is None and not menu.quit_requested
