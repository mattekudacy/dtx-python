import pytest

from drumgame.chart.model import TimedNote
from drumgame.game.judge import HitWindows, Judge, Judgement
from drumgame.game.report import BINS, build_report

WINDOWS = HitWindows(0.050, 0.100)
BARS = [0.0, 2.0, 4.0, 6.0]  # four bars, two seconds each


def notes(spec):
    """spec: (lane, time) pairs."""
    return [TimedNote(t, lane) for lane, t in spec]


def run(spec, hits, win=WINDOWS):
    """Judge `spec`, feed `hits` (lane, time), and let everything unhit be missed."""
    judge = Judge(notes(spec), win)
    for lane, t in hits:
        judge.hit(lane, t)
    judge.update(1e6)
    return judge


def test_the_judge_records_each_hits_timing_and_strays_by_lane():
    judge = Judge(notes([("snare", 1.0), ("kick", 2.0)]))
    judge.hit("snare", 1.030)
    judge.hit("hihat", 1.5)  # nothing there
    judge.hit("hihat", 1.6)
    judge.update(1e6)
    assert judge.deltas[0] == pytest.approx(0.030) and judge.deltas[1] is None
    assert judge.stray_lanes == {"hihat": 2}
    judge.restart()
    assert judge.deltas == [None, None] and judge.stray_lanes == {}


def test_histogram_places_early_and_late_hits_on_their_sides():
    spec = [("snare", 1.0), ("snare", 3.0), ("snare", 5.0)]
    r = build_report(run(spec, [("snare", 0.95), ("snare", 3.0), ("snare", 5.05)]), BARS)
    h = r.histogram
    assert len(h) == BINS and sum(h) == 3
    assert sum(h[: BINS // 2]) == 1 and sum(h[BINS // 2 :]) == 2  # one early, the rest on or late
    assert h[BINS // 2] == 1  # the exact hit sits just right of centre
    assert r.mean_ms == pytest.approx(0.0, abs=1e-6)
    assert r.spread_ms == pytest.approx(50.0)


def test_extreme_deltas_land_in_the_end_bins_not_off_the_edge():
    spec = [("snare", 1.0), ("snare", 3.0)]
    r = build_report(run(spec, [("snare", 0.9001), ("snare", 3.0999)]), BARS)
    assert r.histogram[0] == 1 and r.histogram[-1] == 1


def test_lane_report_counts_and_flags_a_consistent_habit():
    spec = [("snare", 0.5 + i * 0.4) for i in range(10)] + [
        ("kick", 0.5 + i * 0.4) for i in range(10)
    ]
    hits = [("snare", t + 0.020) for lane, t in spec if lane == "snare"]  # always 20 ms late
    hits += [("kick", t) for lane, t in spec[10:15]]  # half the kicks
    hits += [("hihat", 0.7)]  # a stray on a lane with no notes
    r = build_report(run(spec, hits), BARS)
    by = {lane.lane: lane for lane in r.lanes}
    assert [lane.lane for lane in r.lanes] == ["snare", "kick", "hihat"]
    snare, kick, hihat = by["snare"], by["kick"], by["hihat"]
    assert (snare.total, snare.hit, snare.miss) == (10, 10, 0)
    assert snare.mean_ms == pytest.approx(20.0) and snare.bias == "late"
    assert (kick.total, kick.hit, kick.miss) == (10, 5, 5)
    assert kick.accuracy == 0.5 and kick.bias is None  # on time, just missing
    assert (hihat.total, hihat.stray, hihat.accuracy) == (0, 1, 1.0)
    assert hihat.mean_ms is None and hihat.bias is None


def test_a_habit_needs_enough_hits_and_a_big_enough_lean():
    spec = [("snare", 0.5 + i * 0.4) for i in range(6)]  # too few hits to call it a habit
    few = build_report(run(spec, [("snare", t + 0.040) for _, t in spec]), BARS).lanes[0]
    assert few.mean_ms == pytest.approx(40.0) and few.bias is None
    spec = [("snare", 0.5 + i * 0.4) for i in range(12)]
    close = build_report(run(spec, [("snare", t + 0.004) for _, t in spec]), BARS).lanes[0]
    assert close.bias is None  # 4 ms is within the noise
    early = build_report(run(spec, [("snare", t - 0.030) for _, t in spec]), BARS).lanes[0]
    assert early.bias == "early"


def test_bars_count_notes_and_misses_and_rank_the_worst():
    spec = [("snare", 0.5), ("snare", 1.0)]  # bar 0
    spec += [("snare", 2.5), ("snare", 3.0), ("snare", 3.5), ("snare", 3.9)]  # bar 1
    spec += [("snare", 6.5)]  # bar 3; bar 2 has no notes
    hits = [("snare", 0.5), ("snare", 1.0), ("snare", 2.5), ("snare", 6.5)]  # bar 1 loses three
    r = build_report(run(spec, hits), BARS)
    assert [(b.index, b.total, b.miss) for b in r.bars] == [(0, 2, 0), (1, 4, 3), (3, 1, 0)]
    assert r.bars[1].start == 2.0
    assert [b.index for b in r.worst_bars()] == [1]  # only bars with a miss


def test_worst_bars_ranks_by_share_missed_then_count():
    spec = [("kick", 0.1 + i * 0.1) for i in range(10)]  # bar 0: 10 notes, miss 5
    spec += [("kick", 2.1), ("kick", 2.2)]  # bar 1: 2 notes, miss 2 (the whole bar)
    spec += [("kick", 4.1), ("kick", 4.2), ("kick", 4.3), ("kick", 4.4)]  # bar 2: miss 2 of 4
    hits = [("kick", t) for _, t in spec[5:10]] + [("kick", 4.1), ("kick", 4.2)]
    r = build_report(run(spec, hits), BARS)
    assert [b.index for b in r.worst_bars(3)] == [1, 0, 2]  # 100%, then 50% with more misses
    assert r.worst_bars(3)[0].index == 1  # all of it missed beats half of it
    assert len(r.worst_bars(1)) == 1


def test_a_practice_loop_reports_only_the_notes_it_judged():
    spec = [("snare", 0.5), ("snare", 2.5), ("snare", 4.5)]
    judge = Judge(notes(spec))
    judge.restart((2.0, 4.0))  # loop bar 1 only
    judge.hit("snare", 2.5)
    judge.update(1e6)
    r = build_report(judge, BARS)
    assert [(b.index, b.total) for b in r.bars] == [(1, 1)]
    assert r.lanes[0].total == 1


def test_empty_run_does_not_divide_by_zero():
    r = build_report(Judge([]), [])
    assert r.lanes == () and r.bars == () and r.mean_ms is None and r.spread_ms is None
    assert sum(r.histogram) == 0 and r.worst_bars() == []
    only_misses = build_report(run([("snare", 1.0)], []), BARS)
    assert only_misses.mean_ms is None and only_misses.lanes[0].miss == 1


def test_judgements_in_the_report_match_the_judge():
    spec = [("snare", 1.0), ("snare", 3.0), ("snare", 5.0)]
    judge = run(spec, [("snare", 1.0), ("snare", 3.08)])
    r = build_report(judge, BARS)
    lane = r.lanes[0]
    assert (lane.perfect, lane.good, lane.miss) == (1, 1, 1)
    assert judge.results == [Judgement.PERFECT, Judgement.GOOD, Judgement.MISS]


# -- the screen -------------------------------------------------------------


@pytest.fixture
def finished_screen(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    import queue

    import pygame

    from drumgame.chart.demo import rock_beat
    from drumgame.config import load_config
    from drumgame.game.display import open_display
    from drumgame.game.screens.play import PlayScreen
    from drumgame.input.keyboard_in import KeyboardInput

    pygame.display.init()
    pygame.font.init()
    hits = queue.Queue()

    def build(size=(1280, 720), hit_every=1):
        screen = PlayScreen(
            open_display(*size, False), rock_beat(bars=4, bpm=240), load_config(), hits,
            KeyboardInput(hits, {}), "t",
        )  # fmt: skip
        screen.start()
        for i, n in enumerate(screen.notes):
            if i % hit_every == 0:
                screen.judge.hit(n.lane, n.time + 0.012)
        screen.judge.update(1e6)
        screen.finished = True
        return screen, pygame

    yield build
    pygame.quit()


@pytest.mark.parametrize("size", [(1280, 720), (800, 450), (1920, 1080)])
def test_results_draw_at_any_size_and_replace_the_highway(finished_screen, size):
    screen, _pg = finished_screen(size)
    screen.draw(100.0, 0.0)
    assert screen._report is not None
    screen.start()
    assert screen._report is None  # retrying forgets the old report


def test_results_with_misses_and_with_no_notes_both_draw(finished_screen):
    screen, _ = finished_screen(hit_every=3)  # two thirds missed
    screen.draw(100.0, 0.0)
    assert screen._report.worst_bars()
    empty, _ = finished_screen()
    empty.judge.restart((1e9, 2e9))  # a loop with nothing in it: total 0
    empty.judge.update(1e6)
    empty._report = None
    empty.draw(100.0, 0.0)
    assert empty.judge.stats.total == 0
