"""Replays: the best run is kept, raced and watched."""

import queue

import pygame
import pytest

from drumgame import replay
from drumgame.chart.demo import rock_beat
from drumgame.config import load_config
from drumgame.game.display import open_display
from drumgame.game.screens.play import PlayScreen
from drumgame.input.events import HitEvent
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
    screen = PlayScreen(
        open_display(1280, 720, False), rock_beat(), load_config(), hits,
        KeyboardInput(hits, {}), "test", True, **kwargs,
    )  # fmt: skip
    screen.start()
    return screen, hits


def stored(screen, count=None):
    """A run that hit the first `count` notes dead on."""
    notes = screen.notes[:count]
    matching = replay.fingerprint(screen.notes, screen.config.windows)
    return replay.Replay(100 * len(notes), matching, tuple((n.time, n.lane) for n in notes))


def test_a_run_is_kept_only_when_it_is_the_best():
    screen, _ = make()
    good, better = stored(screen, 3), stored(screen, 5)
    assert replay.keep(None, good)
    assert replay.keep(None, better)
    assert not replay.keep(None, good)
    assert replay.load(None, better.fingerprint) == better


def test_a_replay_of_something_else_is_not_loaded(tmp_path):
    screen, _ = make()
    run = stored(screen, 3)
    replay.keep(None, run)
    assert replay.load(None, "another chart") is None
    assert replay.load(tmp_path / "other.dtx", run.fingerprint) is None


@pytest.mark.parametrize("text", ["", "[]", '{"version": 1}', '{"version": 99}'])
def test_a_damaged_file_is_ignored(tmp_path, text):
    screen, _ = make()
    run = stored(screen, 1)
    replay.keep(None, run)
    (saved,) = replay.default_dir().glob("*.json")
    saved.write_text(text)
    assert replay.load(None, run.fingerprint) is None


def test_the_hits_of_a_run_are_recorded_and_score_the_same_again():
    screen, hits = make()
    note = screen.notes[0]
    at = screen.clock._anchor + note.time + 0.07  # late enough to be only good
    hits.put(HitEvent(lane=note.lane, velocity=100, time=at, source="midi"))
    screen._drain_hits(0.0)
    ((t, lane),) = screen.recorded
    assert (lane, t) == (note.lane, pytest.approx(note.time + 0.07, abs=0.001))
    matching = replay.fingerprint(screen.notes, screen.config.windows)
    ghost = replay.Ghost(
        replay.Replay(50, matching, ((t, lane),)), screen.notes, screen.config.windows
    )
    assert ghost.score_at(t - 0.001) == 0
    assert ghost.score_at(t + 1) == screen.judge.stats.score == 50
    screen.start()
    assert screen.recorded == []


def test_the_ghost_is_raced_only_in_a_run_that_counts():
    probe, _ = make()
    screen, _ = make(replay=stored(probe, 4))
    last = screen.notes[3].time
    assert screen.ahead_of_best(-0.01) == 0
    assert screen.ahead_of_best(last) == -400
    screen.draw(last, 0.0)
    screen.used_practice = True
    assert screen.ahead_of_best(last) is None


def test_watching_plays_the_stored_hits_and_ignores_yours():
    probe, _ = make()
    screen, hits = make(replay=stored(probe, 4), watch=True)
    assert screen.used_practice and screen.ghost is None  # sets no record
    hits.put(HitEvent(lane="kick", velocity=100, time=0.0, source="midi"))
    screen._drain_hits(0.0)
    assert screen.judge.stats.stray == 0 and screen.recorded == []
    screen._play_replay(screen.notes[3].time, 0.0)
    assert screen.judge.stats.perfect == 4
    screen.draw(screen.notes[3].time, 0.0)
    assert not screen._practice_key(pygame.K_LEFTBRACKET)
    screen.start()
    screen._play_replay(screen.notes[3].time, 0.0)
    assert screen.judge.stats.perfect == 4  # a restart plays it again


def test_a_finished_run_is_stored_and_a_watched_one_is_not(monkeypatch):
    import drumgame.main as main
    from drumgame.scores import Scores

    monkeypatch.setattr(main, "open_audio", lambda config: None)

    def finish(self, max_seconds=None):
        self.start()
        self.recorded.append((self.notes[0].time, self.notes[0].lane))
        self._judge_hit(self.notes[0].lane, self.notes[0].time, 0.0)
        self.finished = True
        return self.judge.stats

    monkeypatch.setattr(PlayScreen, "run", finish)
    config = load_config()
    session = main.Session(config, main.build_parser().parse_args(["--no-midi"]))
    matching = main.replay_fingerprint(rock_beat(), config)
    try:
        session.play_chart(rock_beat(), None, Scores(), watch=False)
        first = replay.load(None, matching)
        assert first is not None and first.score == 100 and len(first.hits) == 1
        screen, _ = session.play_chart(rock_beat(), None, Scores(), watch=True)
        assert screen.watching and replay.load(None, matching) == first
    finally:
        session.close()
