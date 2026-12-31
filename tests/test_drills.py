"""Drills, grouped."""

import queue
from dataclasses import replace

import pygame
import pytest

from drumgame.chart.demo import rock_beat
from drumgame.chart.model import TimedNote
from drumgame.chart.warmups import (
    BAR,
    EXERCISES,
    GROUPS,
    build,
    build_set,
    excerpt,
    hands_hint,
    set_seconds,
    strokes,
)
from drumgame.config import load_config
from drumgame.game.display import open_display
from drumgame.game.lesson import Hit, Lesson, swing
from drumgame.game.screens.play import PlayScreen
from drumgame.game.screens.round import RoundScreen
from drumgame.game.screens.warmup import WarmupScreen
from drumgame.game.sticking import strokes_of
from drumgame.game.ui import Text
from drumgame.input.keyboard_in import KeyboardInput
from drumgame.lanes import LAYOUTS


@pytest.fixture(autouse=True)
def headless(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    pygame.init()
    yield
    pygame.quit()


def test_tab_and_clicks_change_the_group():
    screen = WarmupScreen(open_display(640, 360, False), load_config())
    for group in range(len(GROUPS)):
        screen.show_group(group)
        screen.draw(0.0)
        assert screen.exercise.group == GROUPS[group]
    screen.show_group(len(GROUPS))  # round to the first
    screen.move(-1)
    assert screen.choice()[0] == ("Timing test",)


def test_hands_survive_to_the_screen_and_draw():
    hits: queue.Queue = queue.Queue()
    screen = PlayScreen(
        open_display(1280, 720, False), build("Eighth-note rock"), load_config(), hits,
        KeyboardInput(hits, {}), "test", True,
    )  # fmt: skip
    screen.start()
    assert {n.hand for n in screen.highway.notes} == {"R", "L", ""}
    screen.draw(screen.highway.notes[0].time - 0.5, 1.0)


# -- several drills in one chart ---------------------------------------------------

SET = ["Paradiddles", "Pad check", "Eighth-note rock"]


def play(chart, size=(1280, 720), **changes):
    hits: queue.Queue = queue.Queue()
    config = replace(load_config(), **changes)
    return PlayScreen(open_display(*size, False), chart, config, hits,
                      KeyboardInput(hits, {}), "test", True)  # fmt: skip


def test_a_set_joins_the_drills_with_a_rest_before_each():
    chart, rest = build_set(SET, 80), BAR
    assert [c.name for c in chart.cues] == SET
    assert [(c.number, c.count) for c in chart.cues] == [(1, 3), (2, 3), (3, 3)]
    assert [c.at for c in chart.cues] == [0, 8 * BAR + rest, 18 * BAR + 2 * rest]
    for cue in chart.cues:
        assert cue.at - cue.tick == rest
        assert not [n for n in chart.notes if cue.tick <= n.tick < cue.at]
        alone = [replace(n, tick=n.tick + cue.at) for n in build(cue.name).notes]
        assert [n for n in chart.notes if cue.at <= n.tick < cue.at + 11 * BAR][
            : len(alone)
        ] == alone
    assert [s.name for s in chart.sections if ":" not in s.name] == SET
    assert "Pad check: snare" in [s.name for s in chart.sections]
    assert [s.tick for s in chart.sections] == sorted(s.tick for s in chart.sections)
    assert (
        chart.title == "3 drills at 80 BPM"
        and build_set(SET[:1], 80).title == "Paradiddles at 80 BPM"
    )
    assert set_seconds(SET, 80) == (26 + 3) * 3


def test_a_fill_lands_on_the_first_beat_of_the_rest():
    chart = build_set(["Paradiddle fill", "Triplets"], 80)
    cue = chart.cues[1]
    landing = [n for n in chart.notes if cue.tick <= n.tick < cue.at]
    assert {(n.tick, n.lane) for n in landing} == {(cue.tick, "crash_r"), (cue.tick, "kick")}


def test_every_drill_has_a_cue_to_show_and_an_excerpt():
    for ex in EXERCISES:
        assert bool(strokes(ex)) != bool(hands_hint(ex))  # the letters, or words
        notes, length = excerpt(ex)
        assert notes and all(0 <= n.tick < length for n in notes)
        assert length <= 2 * BAR or ex.name == "Pad check"
    by_name = {e.name: e for e in EXERCISES}
    assert strokes(by_name["Paradiddles"]) == "RlrrLrll"
    assert strokes(by_name["Triplets"]) == "RlrLrl"
    assert strokes(by_name["Double strokes"]) == "RrLl"
    assert strokes(by_name["Nine stroke roll"]) == "rrllrrllRllrrllrrL"
    assert hands_hint(by_name["Bossa nova"]) == "Right hand on the ride, left on the snare"
    assert hands_hint(by_name["Jazz ride"]) == "Right hand on the ride"
    assert hands_hint(by_name["Sixteenth hi-hats"]).startswith("Both hands on the hi-hat")
    for name in ("Two-beat snare fill", "Triplets down the kit", "Right, left, kick"):
        assert hands_hint(by_name[name]).endswith("then alternate in the fill")
    assert hands_hint(by_name["Paradiddle fill"]).endswith("then follow the letters in the fill")
    assert hands_hint(by_name["Triplet feet"]) == "Alternate your hands"
    assert hands_hint(by_name["Timing test"]) == "Either hand"
    fill, _ = excerpt(by_name["Sixteenths down the kit"])
    assert {"tom_hi", "hihat"} <= {n.lane for n in fill}  # a bar of groove, then the fill


def test_the_click_counts_in_from_the_first_cue_and_goes_on_through_the_rests():
    screen = play(build_set(SET, 120))
    assert screen.lead_in == pytest.approx(2.0)  # one bar at 120
    assert [a for t, a in screen._clicks if t < 0] == [True, False, False, False]
    start, at, _ = screen.cues[1]
    rest = [t for t, _ in screen._clicks if start - 1e-6 <= t < at - 1e-6]
    assert len(rest) == 4


def test_the_cue_shows_in_the_rests_and_only_there():
    screen = play(build_set(SET, 80))
    assert screen.cue_at(-screen.lead_in)[1].name == "Paradiddles"
    assert screen.cue_at(0.0) is None and screen.cue_at(20.0) is None
    assert screen.cue_at(24.0)[1].name == "Pad check" and screen.cue_at(26.9) is not None
    assert screen.cue_at(27.0) is None and screen.cue_at(9999.0) is None
    drawn = []
    screen._draw_cue = lambda at, cue, now: drawn.append(cue.name)
    screen._draw_count_in = lambda now: drawn.append("count-in")
    for now in (-1.0, 5.0, 25.0):
        screen.draw(now, 1.0)
    assert drawn == ["Paradiddles", "Pad check"]
    screen.start()
    screen.toggle_pause()
    screen.draw(25.0, 1.0)  # the pause card has the lanes to itself
    assert len(drawn) == 2


@pytest.mark.parametrize("size", [(640, 360), (1280, 720), (1920, 1080)])
@pytest.mark.parametrize("layout", ["full", "compact"])
def test_the_strip_fits_between_the_pads_and_the_gauge(size, layout):
    screen = play(build_set(["Five stroke roll", "Timing test"], 80), size, layout=LAYOUTS[layout])
    hw, strip = screen.highway, screen.strip.rect
    # the lowest painted row of any pad, not its picture's transparent edge
    feet = [
        hw.pad_center(lane)[1] - pad.get_height() // 2 + pad.get_bounding_rect(40).bottom
        for lane, pad in ((n, hw._make_pad(n, False)) for n in screen.layout.lanes)
    ]
    assert max(feet) <= strip.top and strip.bottom < screen.gauge_rect.top
    assert strip.left >= screen.panel.right and strip.right <= screen.map_rect.left
    for now in (-3.0, -0.5, 0.0, 10.0, 25.0, 28.0, 31.0):
        screen.draw(now, 1.0)


def test_only_charts_that_name_hands_get_the_strip():
    song = play(rock_beat())
    assert song.strip is None and song.cues == []
    drill = play(build_set(["Paradiddles"], 80))
    assert drill.highway.hit_y < song.highway.hit_y  # the pads moved up for it
    assert play(build("Timing test")).strip is None


def test_the_strip_runs_to_the_mark_in_time():
    strip = play(build_set(["Paradiddles"], 80)).strip
    assert strip.x_at(3.0, 3.0) == strip.now_x
    assert strip.x_at(3.75, 3.0) - strip.now_x == 136  # a beat, whatever the tempo
    assert "".join(h for s in strip.strokes[:8] for h, _ in s.hands) == "RLRRLRLL"


def test_strokes_gather_what_is_played_together():
    notes = [
        TimedNote(0.0, "hihat", hand="R"), TimedNote(0.0, "kick"), TimedNote(0.0, "snare", True, hand="L"),
        TimedNote(0.5, "kick"), TimedNote(1.0, "snare"),
    ]  # fmt: skip
    both, foot, either = strokes_of(notes)
    assert both.hands == (("R", False), ("L", True)) and both.feet == ("kick",)
    assert foot.hands == () and either.hands == (("", False),)
    assert strokes_of([]) == []


# -- the picture of how it goes ------------------------------------------------------


def test_a_stick_is_down_on_its_hits_and_higher_before_an_accent():
    hits = [Hit(0, "snare", False), Hit(480, "tom_hi", True)]
    tick_s = 60 / (80 * 480)
    come, to, way, height = swing(hits, 0, 960, tick_s)
    assert come.lane == "snare" and to.lane == "tom_hi" and way == 0 and height == 0
    assert swing(hits, 479.9, 960, tick_s)[3] < 0.01  # landing on the next
    before_ghost, before_accent = swing(hits, 240, 960, tick_s)[3], swing(hits, 720, 960, tick_s)[3]
    assert 0 < before_ghost < before_accent


def test_the_picture_keeps_its_place_when_the_tempo_changes():
    lesson = Lesson(Text(1.0))
    ex = next(e for e in EXERCISES if e.name == "Paradiddles")
    lesson.show(ex, 60, 10.0)
    assert lesson.tick(11.0) == pytest.approx(480)
    lesson.show(ex, 120, 11.0)
    assert lesson.tick(11.0) == pytest.approx(480) and lesson.tick(11.5) == pytest.approx(960)
    lesson.show(EXERCISES[0], 120, 12.0)
    assert lesson.tick(12.0) == 0 and lesson.rows == 0


@pytest.mark.parametrize("still", [False, True])
def test_every_exercise_has_a_picture_and_reduced_motion_holds_it_still(still):
    config = replace(load_config(), reduce_motion=still)
    screen = WarmupScreen(open_display(640, 360, False), config)
    for group in range(len(GROUPS)):
        screen.show_group(group)
        for row in range(len(screen.listed)):
            screen.row = row
            screen.draw(10.0)
            before = pygame.image.tobytes(screen.screen, "RGB")
            screen.draw(10.3)
            assert (pygame.image.tobytes(screen.screen, "RGB") == before) is still


def test_checks_keep_their_order_across_groups():
    screen = WarmupScreen(open_display(640, 360, False), load_config())

    def press(key):
        assert screen._key(pygame.event.Event(pygame.KEYDOWN, key=key, mod=0)) == ""

    press(pygame.K_SPACE)  # Pad check
    press(pygame.K_TAB)
    press(pygame.K_DOWN)
    press(pygame.K_SPACE)  # Single stroke seven
    press(pygame.K_TAB)
    press(pygame.K_SPACE)  # the first groove
    assert screen.choice()[0] == ("Pad check", "Single stroke seven", "Quarter-note rock")
    screen.checked += [e.name for e in EXERCISES if e.name not in screen.checked]
    screen.draw(1.0)  # a long order still draws
    screen.show_group(0)
    press(pygame.K_SPACE)
    assert screen.choice()[0][0] == "Single stroke seven"
    press(pygame.K_c)
    assert screen.choice()[0] == ("Pad check",)


def test_playing_a_set_leaves_no_score_history_or_weak_spots(monkeypatch, tmp_path):
    from drumgame import main

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setattr(main, "open_audio", lambda config: None)
    args = main.build_parser().parse_args(["--no-midi"])
    session = main.Session(load_config(), args, "test")
    real = PlayScreen.run

    def run(self, max_seconds=None):
        self._weak = [(0, 1)]  # as after a run with misses
        return real(self, 0.1)

    monkeypatch.setattr(PlayScreen, "run", run)
    picks = iter([(("Paradiddles", "Shuffle"), 100), None])
    monkeypatch.setattr(WarmupScreen, "run", lambda self: next(picks))
    state: dict = {}
    assert main.run_warmups(session, state) == ""
    assert session.last_run is None  # Training > Weak spots still means your last song
    assert not (tmp_path / "data").exists()

    session.config = replace(session.config, reduce_motion=True)  # changed in the settings
    picks = iter([None])
    main.run_warmups(session, state)
    assert state["warmups"].lesson.reduce_motion


def test_the_next_round_is_offered_faster_and_can_be_changed():
    after = RoundScreen(open_display(640, 360, False), load_config())
    after.offer(1, 80, 0.934)
    assert after.bpm == 85
    after.draw(0.0)

    def press(*keys):
        for code in keys:
            pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=code, mod=0, scancode=0))

    pygame.event.clear()
    press(pygame.K_RIGHT, pygame.K_RIGHT, pygame.K_LEFT, pygame.K_RETURN)
    assert after.run(max_seconds=2) == 86
    press(pygame.K_ESCAPE)
    assert after.run(max_seconds=2) is None
    for tag in ("faster", "go"):
        after.draw(0.0)
        at = next(r for r, t in after.zones._zones if t == tag).center
        pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=at, button=1))
    assert after.run(max_seconds=2) == 87
    after.offer(2, 220, 1.0)
    assert after.bpm == 220  # no faster than the fastest
    pygame.event.post(pygame.event.Event(pygame.QUIT))
    assert after.run(max_seconds=2) is None and after.quit_requested


def test_rounds_go_on_until_stopped(monkeypatch):
    from types import SimpleNamespace

    from drumgame import main

    asked = iter([(("Triplets",), 80), None])
    monkeypatch.setattr(WarmupScreen, "run", lambda self: next(asked))
    faster = iter([85, 90, None])
    monkeypatch.setattr(RoundScreen, "run", lambda self: next(faster))
    played = []

    def play_chart(chart, path):
        played.append(chart.title)
        return SimpleNamespace(closed=False, finished=True), SimpleNamespace(accuracy=0.9)

    session = SimpleNamespace(
        surface=open_display(640, 360, False), config=load_config(), sounds=SimpleNamespace(),
        play_chart=play_chart, caption=lambda title: None, quit_requested=False,
    )  # fmt: skip
    state: dict = {}
    main.run_warmups(session, state)
    assert [title.split(" at ")[1] for title in played] == ["80 BPM", "85 BPM", "90 BPM"]
    assert state["warmups"].bpm == 90


@pytest.mark.parametrize("size", [(640, 360), (800, 450), (1280, 720)])
def test_a_long_group_scrolls_to_keep_the_highlighted_drill_in_view(size):
    screen = WarmupScreen(open_display(*size, False), load_config())
    for group in range(len(GROUPS)):
        screen.show_group(group)
        for row in (*range(len(screen.listed)), *reversed(range(len(screen.listed)))):
            screen.row = row
            screen.draw(0.0)
            rows = [t[1] for _, t in screen.zones._zones if isinstance(t, tuple) and t[0] == "row"]
            assert row in rows and rows == list(range(rows[0], rows[0] + len(rows)))
            tabs = [r for r, t in screen.zones._zones if isinstance(t, tuple) and t[0] == "group"]
            assert max(r.right for r in tabs) <= screen.zones.find(("row", row)).right + screen.px(
                20
            )
