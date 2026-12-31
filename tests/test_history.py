"""Every run is kept, and weak spots come from all of them."""

import json
import queue

import pygame
import pytest

from drumgame import history
from drumgame.chart.demo import rock_beat
from drumgame.config import load_config
from drumgame.game.display import open_display
from drumgame.game.screens.play import PlayScreen
from drumgame.input.keyboard_in import KeyboardInput


@pytest.fixture(autouse=True)
def headless(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    pygame.init()
    yield
    pygame.quit()


def make(**kwargs):
    hits: queue.Queue = queue.Queue()
    past = history.History(None, "print")
    screen = PlayScreen(
        open_display(1280, 720, False), rock_beat(), load_config(), hits,
        KeyboardInput(hits, {}), "test", True, past=past, **kwargs,
    )  # fmt: skip
    screen.start()
    return screen, past


def play(screen, skip_bar=None, until=None):
    """Hit every note up to `until` seconds, except those of bar `skip_bar`."""
    for note in screen.notes:
        if until is not None and note.time > until:
            break
        bar = sum(t <= note.time for t in screen.bar_times) - 1
        if bar != skip_bar:
            screen._judge_hit(note.lane, note.time, 0.0)
            screen.recorded.append((note.time, note.lane))
    screen.judge.update(screen.end_time if until is None else until + 30)


def test_runs_are_added_one_after_another():
    screen, past = make()
    play(screen, skip_bar=2)
    screen.start()  # a retry keeps the run before forgetting it
    play(screen, skip_bar=5)
    screen._keep_run(complete=True)
    screen._keep_run(complete=True)  # once only
    assert len(past.recent()) == 2
    assert sorted(past.weak_spots(screen.notes, screen.bar_times)) == [(2, 2), (5, 5)]
    lines = past.file.read_text().split()
    assert lines and history.charts_played() == [None]


def test_a_run_given_up_does_not_count_the_rest_as_missed():
    screen, past = make()
    play(screen, until=screen.bar_times[2])
    screen._keep_run()
    (letters,) = past.recent()
    assert letters.endswith(history.UNPLAYED * 20) and history.MISSED not in letters
    assert not past.weak_spots(screen.notes, screen.bar_times)


def test_nothing_is_kept_when_nobody_plays():
    screen, past = make()
    screen.judge.update(screen.end_time)
    screen._keep_run(complete=True)
    assert not past.file.exists()


def test_a_note_waited_for_counts_as_missed():
    screen, past = make()
    screen._judge_hit(screen.notes[0].lane, screen.notes[0].time, 0.0)
    screen.judge.waited_hit(len(screen.notes) - 1)
    screen._keep_run(complete=True)
    (letters,) = past.recent()
    assert letters[0] == history.PERFECT and letters[-1] == history.MISSED


def test_quitting_keeps_the_run():
    screen, past = make()
    screen._judge_hit(screen.notes[0].lane, screen.notes[0].time, 0.0)
    screen.start = lambda: None
    screen.run(max_seconds=0.0)
    assert len(past.recent()) == 1


def test_old_changed_and_damaged_runs_are_left_out():
    past = history.History(None, "now")
    for i in range(history.RECENT + 3):
        past.add(f"P{i}", [], 1.0)
    history.History(None, "before").add("M", [], 1.0)
    with past.file.open("a") as f:
        f.write('\n{"fingerprint": "now", "no')
    past.add("last", [], 1.0)
    runs = past.recent()
    assert len(runs) == history.RECENT and runs[0] == "P4" and runs[-1] == "last"
    assert json.loads(past.file.read_text().rsplit("\n", 1)[1])["notes"] == "last"


def test_a_miss_now_and_then_is_not_a_weak_spot():
    screen, past = make()
    for _ in range(10):
        past.add(history.PERFECT * len(screen.notes), [], 1.0)
    past.add(history.MISSED + history.PERFECT * (len(screen.notes) - 1), [], 1.0)
    assert not past.weak_spots(screen.notes, screen.bar_times)


def test_weak_spots_survive_a_restart(tmp_path):
    from drumgame import main

    config = load_config()
    assert main.weak_spots_from_history(config) is None
    screen, _ = make()
    past = history.History(None, main.replay_fingerprint(rock_beat(), config))
    past.add(history.MISSED * len(screen.notes), [], 1.0)
    last = main.weak_spots_from_history(config)
    assert last.path is None and last.weak
    history.History(tmp_path / "gone.dtx", "x").add("M", [], 1.0)  # deleted since
    assert main.weak_spots_from_history(config).path is None
