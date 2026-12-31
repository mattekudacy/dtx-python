import pytest

from drumgame.chart.timing import TempoMap
from drumgame.chart.warmups import EXERCISES, MAX_BPM, MIN_BPM, build, clamp_bpm, exercise
from drumgame.game.practice import CLEAN_PASSES, Practice, SpeedTrainer
from drumgame.lanes import LANES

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


def test_warmup_screen_remembers_a_tempo_per_exercise_and_returns_the_choice(env):
    screen, press, pg = env
    press(pg.K_RIGHT, pg.K_RIGHT, pg.K_RIGHT, mod=0)
    press(pg.K_RIGHT, mod=pg.KMOD_SHIFT)  # +10
    press(pg.K_DOWN, pg.K_LEFT)  # next exercise, -1
    press(pg.K_UP, pg.K_RETURN)  # back to the first
    assert screen.run(max_seconds=5) == ("Pad check", 93)
    assert screen.bpm["Single strokes (8ths)"] == 79 and screen.bpm["Pad check"] == 93
    assert pg.key.get_repeat() == (0, 0)


def test_warmup_screen_leaves_wraps_and_draws(env):
    screen, press, pg = env
    press(pg.K_UP, pg.K_ESCAPE)
    assert screen.run(max_seconds=5) is None
    assert screen.row == len(screen.listed) - 1  # Up from the top wraps to the last
    for _ in range(60):
        screen.change_bpm(10)
    assert screen.bpm[screen.exercise.name] == MAX_BPM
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
