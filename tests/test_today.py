"""Today's practice."""

from types import SimpleNamespace

import pygame
import pytest

from drumgame import main
from drumgame.chart.model import TimedNote
from drumgame.chart.today import GROUP_FOR, lanes_of, plan
from drumgame.chart.warmups import exercise
from drumgame.config import load_config
from drumgame.game.display import open_display
from drumgame.game.screens.round import RoundScreen
from drumgame.game.screens.warmup import WarmupScreen
from drumgame.history import History, lane_misses
from drumgame.lanes import LANES


@pytest.fixture(autouse=True)
def headless(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    pygame.init()
    yield
    pygame.quit()


def test_every_drum_has_drills_that_use_it():
    assert set(GROUP_FOR) == set(LANES) - {"crash_l"}
    for lane in GROUP_FOR:
        got = plan({lane: (20, 10)}, 0)
        assert got.weak == (lane,)
        assert any(lane in lanes_of(exercise(name)) for name in got.names[1:])


def test_three_different_drills_every_day_at_their_slowest_tempo():
    for day in range(40):
        got = plan({"kick": (50, 20), "tom_floor": (20, 15), "snare": (100, 1)}, day)
        assert len(set(got.names)) == len(got.names) == 3
        assert exercise(got.names[0]).group == "Rudiments"
        assert got.weak == ("tom_floor", "kick")  # the worst first, the snare is fine
        assert got.bpm == min(exercise(n).bpm for n in got.names)
    assert len({plan({}, day).names for day in range(7)}) > 1
    assert plan({}, 3).weak == () and len(plan({}, 3).names) == 3


def test_rare_drums_are_not_called_weak():
    assert plan({"ride": (3, 3)}, 0).weak == ()


def test_misses_are_counted_by_drum():
    notes = [TimedNote(0.0, "kick"), TimedNote(1.0, "snare"), TimedNote(2.0, "kick")]
    into: dict = {}
    lane_misses(["PM-", "MPM"], notes, into)
    assert into == {"kick": (3, 2), "snare": (2, 1)}


def test_the_latest_songs_say_which_drums_are_weak():
    config = load_config()
    chart = main.load_chart(None)
    past = History(None, main.replay_fingerprint(chart, config))
    past.add("M" * 40, [], 1.0)
    misses = main.recent_lane_misses(config)
    assert misses and all(asked == missed for asked, missed in misses.values())


@pytest.mark.parametrize("finishes", [True, False])
def test_the_set_comes_checked_and_leads_to_the_song(monkeypatch, finishes):
    config = load_config()
    chart = main.load_chart(None)
    History(None, main.replay_fingerprint(chart, config)).add("M" * 40, [], 1.0)
    seen, played = [], []
    asked = iter([True, False])

    def run(self):
        seen.append((self.title, self.note, tuple(self.checked)))
        self.draw(0.0)
        return self.choice() if next(asked) else None

    monkeypatch.setattr(WarmupScreen, "run", run)
    monkeypatch.setattr(RoundScreen, "run", lambda self: None)

    def play_chart(chart, path, *args, **kwargs):
        played.append(kwargs.get("weak"))
        return SimpleNamespace(closed=False, finished=finishes), SimpleNamespace(accuracy=0.9)

    session = SimpleNamespace(
        surface=open_display(640, 360, False), config=config, sounds=SimpleNamespace(),
        play_chart=play_chart, caption=lambda title: None, quit_requested=False, last_run=None,
    )  # fmt: skip
    assert main.run_today(session, None) == ""
    title, note, checked = seen[0]
    assert title == "TODAY'S PRACTICE" and note.startswith("For your ") and len(checked) == 3
    assert "_" not in note
    if finishes:
        assert len(played) == 2 and played[1]  # the drills, then the song's weak bars
    else:
        assert played == [None]
