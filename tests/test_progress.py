import datetime
import json
import time

import pytest

from drumgame import progress
from drumgame.history import History

HITS = [(0.0, "snare"), (30.0, "snare")]


def test_time_is_first_hit_to_last_in_real_time():
    assert progress.seconds_of(HITS, 0.5) == 60
    assert progress.seconds_of([], 1.0) == 0


def test_only_whole_runs_have_an_accuracy():
    assert progress.accuracy_of("PP") == 1.0
    assert 0 < progress.accuracy_of("PM") < 1
    assert progress.accuracy_of("PP-") is None
    assert progress.accuracy_of("") is None


def test_songs_and_drills_are_added_up(tmp_path):
    chart = tmp_path / "a.dtx"
    past = History(chart, "now", tmp_path / "history")
    old = History(chart, "before", tmp_path / "history")
    old.add("PP", HITS, 1.0)
    past.add("PM", HITS, 1.0)
    past.add("PP", HITS, 0.5)  # slowed: time, but not on the line
    past.add("PP", HITS, 1.0)
    log = tmp_path / "practice.jsonl"
    progress.log_played(45, log)
    progress.log_played(0, log)
    with log.open("a") as f:
        f.write('\nnot json\n{"at": 1}\n[1]')
    with past.file.open("a") as f:
        f.write('\n{"at": "x"}')
    found = progress.load(tmp_path / "history", log)
    (song,) = found.songs
    assert song.chart == chart.resolve() and song.runs == 4 and song.seconds == 150
    assert song.accuracies == (progress.accuracy_of("PM"), 1.0)
    today = datetime.date.today()
    assert found.days == {today: 195}
    assert found.since(today + datetime.timedelta(days=1)) == 0


def test_spoken_time():
    assert progress.spoken(0) == "0 min"
    assert progress.spoken(20) == "under 1 min"
    assert progress.spoken(125 * 60) == "2 h 05 min"


@pytest.fixture
def pg(monkeypatch):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    import pygame

    pygame.init()
    return pygame


def make(pg, songs, size=(1280, 720)):
    from drumgame.config import load_config
    from drumgame.game.display import open_display
    from drumgame.game.screens.progress import ProgressScreen

    today = datetime.date.today()
    found = progress.Progress(tuple(songs), {today: 600.0})
    return ProgressScreen(open_display(*size, False), load_config(), found, lambda path: str(path))


def test_the_screen_draws_lists_and_scrolls(pg):
    now = int(time.time())
    songs = [
        progress.Song(None, 1, 60.0, (), now),
        progress.Song(None, 2, 60.0, (0.5,), now),
        *(progress.Song(None, 3, 600.0, (0.5, 0.9, 0.8), now) for _ in range(20)),
    ]
    screen = make(pg, songs)
    screen.draw(0.0)
    for _ in range(30):
        screen.move(1)
    screen.draw(0.0)
    assert screen.selected == len(songs) - 1 and screen._top > 0
    screen.move(-40)
    screen.draw(0.0)
    assert screen.selected == 0 and screen._top == 0
    for size in ((800, 450), (1920, 1080)):
        make(pg, songs, size).draw(0.0)
    make(pg, []).draw(0.0)


def test_keys_move_and_leave(pg):
    song = progress.Song(None, 1, 60.0, (), 0)
    screen = make(pg, [song, song])
    for key in (pg.K_DOWN, pg.K_UP, pg.K_DOWN, pg.K_ESCAPE):
        pg.event.post(pg.event.Event(pg.KEYDOWN, key=key, mod=0, unicode=""))
    screen.run(max_seconds=2)
    assert screen.selected == 1 and not screen.quit_requested
    pg.event.post(pg.event.Event(pg.QUIT))
    screen.run(max_seconds=2)
    assert screen.quit_requested


def test_a_chart_that_has_gone_is_still_named(tmp_path):
    from drumgame.main import chart_title

    assert chart_title(None) == "Built-in demo"
    assert chart_title(tmp_path / "song" / "a.dtx") == "song/a.dtx"


def test_a_run_with_no_history_logs_its_time(pg, tmp_path, monkeypatch):
    import queue

    from drumgame.chart.demo import rock_beat
    from drumgame.config import load_config
    from drumgame.game.display import open_display
    from drumgame.game.screens.play import PlayScreen
    from drumgame.input.keyboard_in import KeyboardInput

    logged = []
    hits = queue.Queue()
    screen = PlayScreen(
        open_display(800, 450, False), rock_beat(bars=1), load_config(), hits,
        KeyboardInput(hits, {}), "t", log_time=logged.append,
    )  # fmt: skip
    screen.recorded.extend([(1.0, "snare"), (3.0, "snare")])
    screen._keep_run()
    screen._keep_run()
    assert logged == [2.0]


def test_the_log_is_valid_json_and_a_bad_disk_is_ignored(tmp_path):
    (tmp_path / "file").touch()
    progress.log_played(5, tmp_path / "file" / "log")
    progress.log_played(5, tmp_path / "log")
    assert json.loads((tmp_path / "log").read_text())["seconds"] == 5
