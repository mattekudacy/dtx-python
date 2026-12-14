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


# -- weak spots ---------------------------------------------------------------

TEN_BARS = [i * 2.0 for i in range(11)]


def misses_in_bars(bars_missed, per_bar=4, bars=10):
    """A kick on every half-second of each bar; the player hits all but the bars given
    (a dict of bar -> how many of its notes to miss)."""
    spec, hits = [], []
    for b in range(bars):
        for k in range(per_bar):
            t = b * 2.0 + 0.25 + k * 0.5
            spec.append(("kick", t))
            if k >= bars_missed.get(b, 0):
                hits.append(("kick", t))
    return build_report(run(spec, hits), TEN_BARS)


def test_weak_spot_grows_over_neighbours_that_also_missed():
    r = misses_in_bars({3: 4, 4: 2, 5: 1})
    assert r.weak_spots() == [(3, 5)]  # one trouble spot, not three


def test_weak_spots_are_ranked_and_do_not_overlap():
    r = misses_in_bars({1: 2, 2: 2, 7: 4})
    assert r.weak_spots() == [(7, 7), (1, 2)]  # the whole-bar miss first
    assert r.weak_spots(count=1) == [(7, 7)]


def test_weak_spots_stop_at_the_size_limit():
    r = misses_in_bars({0: 4, 1: 3, 2: 3, 3: 3, 4: 3, 5: 3})
    first = r.weak_spots(max_bars=3)[0]
    assert first == (0, 2)  # grows from bar 0 only as far as 3 bars
    assert r.weak_spots(max_bars=3)[1] == (3, 5)  # and the rest becomes the next spot


def test_a_bar_between_two_bad_ones_does_not_get_swallowed_if_it_was_clean():
    r = misses_in_bars({2: 4, 4: 4})
    assert r.weak_spots() == [(2, 2), (4, 4)]  # bar 3 is clean, so the spots stay apart


def test_a_perfect_run_has_no_weak_spots():
    assert misses_in_bars({}).weak_spots() == []
    assert build_report(Judge([]), []).weak_spots() == []


def test_set_loop_bars_clamps_and_uses_the_song_end_for_the_last_bar():
    from drumgame.game.practice import Practice

    p = Practice(TEN_BARS[:-1], end_time=20.0)  # nine bar starts, so bar 8 is the last
    assert p.set_loop_bars(2, 3) == (4.0, 8.0)
    assert p.window == (4.0, 8.0)
    assert p.set_loop_bars(8, 99) == (16.0, 20.0)  # past the end: the last bar
    assert p.set_loop_bars(-5, -5) == (0.0, 2.0)
    p.passes = 4
    p.set_loop_bars(1, 1)
    assert p.passes == 0


def test_w_loops_the_worst_stretch_then_the_next_and_restarts_there(finished_screen):
    screen, pg = finished_screen()
    bars = screen.bar_times
    assert len(bars) >= 4  # the chart is four one-second bars
    after = bars[4] if len(bars) > 4 else 1e9
    bad = (bars[1], bars[2]), (bars[3], after)  # bars 2 and 4 (1-based) are missed entirely
    screen.judge.restart()
    for n in screen.notes:
        if not any(lo <= n.time < hi for lo, hi in bad):
            screen.judge.hit(n.lane, n.time)
    screen.judge.update(1e6)
    screen._report = None
    screen.draw(100.0, 0.0)
    assert sorted(screen._weak) == [(1, 1), (3, 3)]  # two separate trouble spots
    by_bar = {b.index: b.miss for b in screen._report.bars}
    first, second = screen._weak
    assert by_bar[first[0]] >= by_bar[second[0]]  # the one with more misses leads
    assert f"W practise bar {first[0] + 1}" in screen._results_hints()
    assert screen.practice.window is None  # nothing is looped until W

    def loop_of(spot):
        return bars[spot[0]], bars[spot[1] + 1]

    press_w = pg.event.Event(pg.KEYDOWN, key=pg.K_w, unicode="w", mod=0)
    pg.event.post(press_w)
    screen.run(max_seconds=0.15)
    assert screen.practice.window == loop_of(first)
    assert not screen.finished and screen.practising
    assert screen.clock.now() >= bars[first[0]] - 0.05  # it started at the loop, not the song
    pg.event.post(press_w)  # again, mid-practice: the next one
    screen.run(max_seconds=0.15)
    assert screen.practice.window == loop_of(second)
    pg.event.post(press_w)  # and round to the first again
    screen.run(max_seconds=0.15)
    assert screen.practice.window == loop_of(first)


def test_w_with_no_weak_spots_does_nothing(finished_screen):
    screen, pg = finished_screen(hit_every=1)  # every note hit
    screen.draw(100.0, 0.0)
    assert screen._weak == [] and "W practise" not in screen._results_hints()
    pg.event.post(pg.event.Event(pg.KEYDOWN, key=pg.K_w, unicode="w", mod=0))
    screen.run(max_seconds=0.1)
    assert screen.practice.window is None


def test_results_draw_over_the_backdrop_or_a_plain_fill_when_its_size_is_stale(monkeypatch):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    import pygame

    from drumgame.chart.model import TimedNote
    from drumgame.game import theme, ui
    from drumgame.game.judge import HitWindows, Judge, grade
    from drumgame.game.report import build_report
    from drumgame.game.results_view import draw_results

    pygame.display.init()
    pygame.font.init()
    try:
        judge = Judge([TimedNote(1.0, "snare"), TimedNote(2.0, "kick")])
        judge.hit("snare", 1.01)
        judge.update(9.0)
        report = build_report(judge, [0.0, 4.0])
        letter = grade(judge.stats.accuracy)
        size = (900, 560)
        screen = pygame.Surface(size)
        text = ui.Text(ui.fit_scale(*size, 1.0))
        args = (text, report, judge.stats, letter, ui.OK, HitWindows(), "hints", "Title")

        draw_results(screen, *args, backdrop=theme.Backdrop(size))
        with_backdrop = screen.get_at((size[0] - 8, 4))[:3]
        assert with_backdrop != ui.BG  # the sky, not the old flat fill

        draw_results(screen, *args, backdrop=theme.Backdrop((100, 100)))  # stale size: plain fill
        draw_results(screen, *args)
        assert screen.get_at((size[0] - 8, 4))[:3] == ui.BG
    finally:
        pygame.quit()


def test_the_play_screen_draws_the_neon_chrome_over_the_backdrop(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    import queue

    import pygame

    from drumgame.chart.demo import rock_beat
    from drumgame.config import load_config
    from drumgame.game import ui
    from drumgame.game.display import open_display
    from drumgame.game.screens.play import PlayScreen
    from drumgame.input.keyboard_in import KeyboardInput

    pygame.display.init()
    pygame.font.init()
    try:
        hits = queue.Queue()
        screen = PlayScreen(
            open_display(1280, 720, False), rock_beat(), load_config(), hits, KeyboardInput(hits, {}), "t"
        )  # fmt: skip
        screen.start()
        screen.draw(screen.clock.now(), 0.0)
        hw = screen.highway
        # the road's rails carry a cyan neon strip on the left and a pink one on the right
        y = (hw.proj.far_y + hw.hit_y) // 2
        left, right = hw.edge_x(y)
        span = hw.rail_w + 4
        lefts = [screen.screen.get_at((round(left) - d, y))[:3] for d in range(span)]
        rights = [screen.screen.get_at((round(right) + d, y))[:3] for d in range(span)]
        assert any(b > r + 100 and g > r + 80 for r, g, b in lefts), lefts
        assert any(r > g + 100 and b > g + 40 for r, g, b in rights), rights
        # outside the rails is the stage, not the road
        assert round(left) - span > hw.rect.left
        # the hit line runs across the middle of the road
        assert screen.screen.get_at((hw.rect.centerx, hw.hit_y))[:3] == ui.HIT_LINE
        # a window resize rebuilds the backdrop at the new size
        screen.set_screen(open_display(1024, 640, False))
        assert screen.backdrop.size == (1024, 640)
        screen.draw(screen.clock.now(), 0.0)
    finally:
        pygame.quit()
