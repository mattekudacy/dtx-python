from itertools import pairwise

import pytest

from drumgame.chart.timing import TempoMap
from drumgame.chart.warmups import (
    BAR,
    EXERCISES,
    GROUPS,
    MAX_BPM,
    MIN_BPM,
    RES,
    build,
    clamp_bpm,
    exercise,
)
from drumgame.game.practice import CLEAN_PASSES, Practice, SpeedTrainer
from drumgame.lanes import LANES, PEDAL_LANES

# -- the speed trainer ----------------------------------------------------------


def clean(t, speed=0.6):
    return t.record(total=10, perfect=9, good=1, stray=0, speed=speed)


def test_clean_passes_in_a_row_raise_the_speed_one_step():
    t = SpeedTrainer()
    assert CLEAN_PASSES == 2
    assert clean(t) is None and t.streak == 1
    assert clean(t) == 0.65 and t.streak == 0  # the count starts over at the new speed


@pytest.mark.parametrize(
    "total, perfect, good, stray",
    [
        (10, 8, 1, 0),  # one note missed
        (10, 7, 3, 0),  # all hit but too few perfect (70% < 80%)
        (10, 10, 0, 1),  # a stray hit
    ],
)
def test_an_unclean_pass_breaks_the_streak(total, perfect, good, stray):
    t = SpeedTrainer()
    clean(t)
    assert t.record(total, perfect, good, stray, 0.6) is None
    assert t.streak == 0
    assert clean(t) is None  # it takes two again


def test_a_pass_with_no_notes_changes_nothing():
    t = SpeedTrainer()
    clean(t)
    assert t.record(0, 0, 0, 0, 0.6) is None and t.streak == 1


def test_exactly_the_perfect_threshold_is_clean():
    t = SpeedTrainer(needed=1)
    assert t.record(10, 8, 2, 0, 0.6) == 0.65


def test_the_trainer_stops_at_full_speed():
    t = SpeedTrainer(needed=1)
    assert t.record(10, 10, 0, 0, 0.95) == 1.0
    assert t.record(10, 10, 0, 0, 1.0) is None and t.done
    assert t.record(10, 10, 0, 0, 0.6) is None  # finished is finished
    assert "full speed" in t.describe(1.0)


def test_the_status_line_shows_the_streak():
    p = Practice([0.0, 2.0], 4.0, 0.6)
    p.trainer = SpeedTrainer()
    assert "0/2" in p.describe()
    clean(p.trainer)
    assert "1/2" in p.describe()


# -- warm-up charts -------------------------------------------------------------


def times(chart):
    tm = TempoMap(chart.resolution, chart.tempos)
    return [tm.tick_to_seconds(n.tick) for n in chart.notes]


def test_every_exercise_builds_a_valid_chart_with_notes_on_known_lanes():
    for ex in EXERCISES:
        chart = build(ex.name)
        assert chart.notes and all(n.lane in LANES for n in chart.notes)
        assert chart.title.startswith(ex.name) and str(ex.bpm) in chart.title
        assert [n.tick for n in chart.notes] == sorted(n.tick for n in chart.notes)


def test_tempo_sets_the_spacing_and_is_clamped():
    ts = times(build("Single strokes (8ths)", 120))
    assert ts[1] - ts[0] == pytest.approx(0.25)  # eighths at 120 BPM
    assert clamp_bpm(5) == MIN_BPM and clamp_bpm(900) == MAX_BPM and clamp_bpm(80.4) == 80
    assert build("Triplets", 5).tempos[0].bpm == MIN_BPM


def test_pad_check_visits_every_pad_one_bar_each():
    chart = build("Pad check")
    assert [s.name for s in chart.sections] == [lane.replace("_", " ") for lane in LANES]
    for bar, lane in enumerate(LANES):
        assert {n.lane for n in chart.notes if bar * 1920 <= n.tick < (bar + 1) * 1920} == {lane}
    assert len(chart.notes) == 4 * len(LANES)


def test_accents_follow_the_sticking_pattern():
    para = build("Paradiddles", bars=1)
    assert [n.ghost for n in para.notes[:8]] == [False, True, True, True] * 2
    assert len(para.notes) == 16
    double = build("Double strokes", bars=1)
    assert [n.ghost for n in double.notes[:4]] == [False, True, False, True]
    trip = build("Triplets", bars=1)
    assert len(trip.notes) == 12 and [n.ghost for n in trip.notes[:3]] == [False, True, True]
    assert len(build("Single strokes (16ths)", bars=2).notes) == 32


def test_bad_names_and_bar_counts():
    with pytest.raises(KeyError):
        build("Flams")
    with pytest.raises(KeyError):
        exercise("nope")
    assert len(build("Single strokes (8ths)", bars=0).notes) == 8  # at least one bar


# -- the screens ------------------------------------------------------------------


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    import pygame

    from drumgame.config import load_config
    from drumgame.game.display import open_display
    from drumgame.game.screens.warmup import WarmupScreen

    pygame.display.init()
    pygame.font.init()

    def press(*keys, mod=0):
        for k in keys:
            pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=k, unicode="", mod=mod))

    yield WarmupScreen(open_display(800, 450, False), load_config()), press, pygame
    pygame.quit()


def test_warmup_screen_has_one_tempo_and_plays_the_highlighted_exercise_by_default(env):
    screen, press, pg = env
    press(pg.K_RIGHT, pg.K_RIGHT, pg.K_RIGHT, mod=0)
    press(pg.K_RIGHT, mod=pg.KMOD_SHIFT)  # +10
    press(pg.K_DOWN, pg.K_LEFT)  # next exercise, -1
    press(pg.K_RETURN)
    assert screen.run(max_seconds=5) == (("Single strokes (8ths)",), 92)
    assert pg.key.get_repeat() == (0, 0)


def test_warmup_screen_leaves_wraps_and_draws(env):
    screen, press, pg = env
    press(pg.K_UP, pg.K_ESCAPE)
    assert screen.run(max_seconds=5) is None
    assert screen.row == len(screen.listed) - 1  # Up from the top wraps to the last
    for _ in range(60):
        screen.set_bpm(screen.bpm + 10)
    assert screen.bpm == MAX_BPM
    screen.draw(1.0)
    pg.event.post(pg.event.Event(pg.QUIT))
    screen.run(max_seconds=5)
    assert screen.quit_requested


def test_timing_test_is_sixteen_even_bars_of_quarters():
    chart = build("Timing test")
    assert len(chart.notes) == 64 and {n.lane for n in chart.notes} == {"snare"}
    assert not any(n.ghost for n in chart.notes)
    ts = times(chart)
    assert ts[1] - ts[0] == pytest.approx(60 / 90)


# -- drills, by group ---------------------------------------------------------------


def sticking(name, bars=None):
    return "".join(n.hand for n in build(name, bars=bars).notes)


def test_the_groups_run_in_order_and_names_are_unique():
    assert GROUPS == ("Basics", "Rudiments", "Grooves", "Fills", "Kick patterns")
    assert [e.group for e in EXERCISES] == [
        g for g in GROUPS for e in EXERCISES if e.group == g
    ]  # no group is split in two
    assert len({e.name for e in EXERCISES}) == len(EXERCISES) >= 50


@pytest.mark.parametrize(
    "name, bars, strokes",
    [
        ("Single stroke four", 1, "RLRL RLRL"),
        ("Single stroke seven", 2, "RLRLRLR LRLRLRL"),
        ("Double strokes", 1, "RRLL RRLL RRLL RRLL"),
        ("Triple strokes", 1, "RRRLLL RRRLLL"),
        ("Five stroke roll", 1, "RRLLR LLRRL"),
        ("Six stroke roll", 1, "RLLRRL RLLRRL"),
        ("Seven stroke roll", 2, "RRLLRRL LLRRLLR"),
        ("Nine stroke roll", 2, "RRLLRRLLR LLRRLLRRL"),
        ("Paradiddles", 1, "RLRRLRLL RLRRLRLL"),
        ("Double paradiddles", 1, "RLRLRR LRLRLL"),
        ("Triple paradiddles", 1, "RLRLRLRR LRLRLRLL"),
        ("Paradiddle-diddles", 1, "RLRRLL RLRRLL"),
        ("Triplets", 1, "RLR LRL RLR LRL"),
        # and the ones that spread a sticking over the kit
        ("Paradiddle groove", 1, "RLRRLRLL RLRRLRLL"),
    ],
)
def test_the_sticking_of_each_rudiment(name, bars, strokes):
    assert sticking(name, bars) == strokes.replace(" ", "")


def test_rolls_end_on_an_accent_on_the_beat():
    for name in ("Five stroke roll", "Seven stroke roll", "Nine stroke roll"):
        accents = [n.tick for n in build(name).notes if not n.ghost]
        assert accents and all(t % RES == 0 for t in accents)


@pytest.mark.parametrize("ex", EXERCISES, ids=lambda e: e.name)
def test_every_drill_can_be_played_with_two_hands(ex):
    chart = build(ex.name)
    struck = [(n.tick, n.hand) for n in chart.notes if n.hand]
    assert len(set(struck)) == len(struck)  # no hand in two places at once
    assert len({(n.tick, n.lane) for n in chart.notes}) == len(chart.notes)
    # feet are never given a hand; what the hands play always is, except where any will do
    assert not any(n.hand for n in chart.notes if n.lane in PEDAL_LANES)
    if ex.name not in ("Pad check", "Timing test"):
        assert all(n.hand for n in chart.notes if n.lane not in PEDAL_LANES)
    # and none has to strike again sooner than a sixteenth at this tempo
    for hand in "LR":
        ticks = [n.tick for n in chart.notes if n.hand == hand]
        assert all(b - a >= RES // 4 for a, b in pairwise(ticks))


def test_fills_come_every_fourth_bar_and_land_on_the_crash():
    for ex in (e for e in EXERCISES if e.group == "Fills" and e.name != "Crash ending"):
        chart = build(ex.name)
        assert [s.tick // BAR for s in chart.sections] == [0, 3, 4, 7, 8, 11, 12, 15]
        crashes = [n.tick // BAR for n in chart.notes if n.lane == "crash_r"]
        assert crashes == [4, 8, 12, 16]
        for bar in crashes:
            assert {n.lane for n in chart.notes if n.tick == bar * BAR} == {"crash_r", "kick"}
    assert build(ex.name, bars=2).end_tick < 2 * BAR  # no fill yet, so nothing to land on


def test_a_fill_with_its_own_crash_does_not_land_on_another():
    chart = build("Crash ending")
    crashes = [n.tick for n in chart.notes if n.lane == "crash_r"]
    assert crashes == [bar * BAR + 7 * RES // 2 for bar in (3, 7, 11, 15)]  # on 4-and
    assert chart.end_tick == crashes[-1]
    assert {n.lane for n in chart.notes if n.tick == 4 * BAR} == {"hihat", "kick"}


def test_the_syncopated_kick_moves_in_each_of_its_four_bars():
    notes = build("Syncopated kick").notes
    kicks = [
        [
            (n.tick - bar * BAR) * 4 // RES
            for n in notes
            if n.lane == "kick" and n.tick // BAR == bar
        ]
        for bar in range(8)
    ]
    assert kicks[:4] == [[0, 3, 6], [0, 7, 9, 10], [1, 3, 8, 11], [0, 3, 8, 10]] == kicks[4:]


def test_a_row_that_does_not_divide_its_bars_is_refused():
    from drumgame.chart.warmups import _strokes

    with pytest.raises(ValueError, match="7 strokes"):
        _strokes((("snare", "RLRLRLR"),), 1, 0)
