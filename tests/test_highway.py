"""The perspective highway: projection maths and drawing."""

import itertools
import queue

import pygame
import pytest

from drumgame.chart.model import TimedNote
from drumgame.game import ui
from drumgame.game.highway import Highway, Projection
from drumgame.game.judge import Judgement
from drumgame.lanes import LAYOUTS


@pytest.fixture
def text():
    pygame.display.init()
    pygame.font.init()
    pygame.display.set_mode((1280, 720))
    yield ui.Text(1.0)
    pygame.quit()


def make(text, size=(600, 720), layout="full", reduce_motion=False, notes=None):
    rect = pygame.Rect(100, 0, *size)
    notes = notes if notes is not None else [TimedNote(1.0, "snare"), TimedNote(1.5, "kick")]
    keys = {"snare": "D", "kick": "SPACE"}
    return Highway(rect, LAYOUTS[layout], notes, 1.6, text, keys, reduce_motion)


def test_projection_depth_runs_from_hit_line_to_far_end():
    p = Projection(hit_y=600, far_y=150, cx=400, hit_half=300)
    assert p.scale(0) == pytest.approx(1)
    assert p.y(0) == pytest.approx(600)
    assert p.y(1) == pytest.approx(150)
    assert p.scale(1) == pytest.approx(p.far_ratio)
    ys = [p.y(u / 20) for u in range(21)]
    scales = [p.scale(u / 20) for u in range(21)]
    # further away is higher up and smaller, every step of the way
    assert all(a > b for a, b in itertools.pairwise(ys))
    assert all(a > b for a, b in itertools.pairwise(scales))
    # and the steps shrink with distance, as in a real perspective
    steps = [a - b for a, b in itertools.pairwise(ys)]
    assert all(a > b for a, b in itertools.pairwise(steps))


def test_projection_lanes_converge_toward_the_centre():
    p = Projection(hit_y=600, far_y=150, cx=400, hit_half=300)
    for offset in (-250, -40, 60, 280):
        assert p.x(offset, 0) == pytest.approx(400 + offset)
        far = p.x(offset, 1)
        assert abs(far - 400) == pytest.approx(abs(offset) * p.far_ratio)
        assert abs(far - 400) < abs(offset)
    assert p.x(0, 0.7) == pytest.approx(400)
    # every lane line points at the same vanishing point
    for offset in (-250, 120):
        (x0, y0), (x1, y1) = (p.x(offset, 0), p.y(0)), (p.x(offset, 1), p.y(1))
        x_at_vanish = x0 + (x1 - x0) * (p.vanish_y - y0) / (y1 - y0)
        assert x_at_vanish == pytest.approx(400)
    # the scale at a screen row agrees with the scale at the matching depth
    assert p.scale_at_y(p.y(0.3)) == pytest.approx(p.scale(0.3))


def test_a_note_lands_exactly_on_the_hit_line_at_its_time(text):
    hw = make(text)
    for lane in ("snare", "kick"):
        x, y, s = hw.note_pos(lane, 1.0, 1.0)
        assert y == pytest.approx(hw.hit_y)
        assert s == pytest.approx(1.0)
        assert x == pytest.approx(hw.lane_x(lane, hw.hit_y))
    # the timing maths is unchanged: flat position, pixels per second
    assert hw.y_at(1.0, 1.0) == hw.hit_y
    assert hw.y_at(2.0, 1.0) == pytest.approx(hw.hit_y - hw.pps)
    assert hw.y_at(1.0 + hw.scroll_seconds, 1.0) == pytest.approx(hw.rect.top)
    # a note one scroll length away sits at the far end of the road
    assert hw.depth(1.0 + hw.scroll_seconds, 1.0) == pytest.approx(1.0)
    assert hw.note_pos("snare", 1.0 + hw.scroll_seconds, 1.0)[1] == pytest.approx(hw.proj.far_y)
    # earlier is nearer: a note approaching moves down and grows
    ys = [hw.note_pos("snare", 1.0, now)[1] for now in (0.0, 0.3, 0.6, 0.9)]
    assert ys == sorted(ys)


def test_lanes_keep_their_order_and_stay_on_the_road(text):
    hw = make(text)
    for y in (hw.proj.far_y, (hw.proj.far_y + hw.hit_y) / 2, hw.hit_y, hw.rect.bottom):
        left, right = hw.edge_x(y)
        xs = [hw.lane_x(lane, y) for lane in hw.layout.lanes]
        assert left < xs[0] and xs == sorted(xs) and xs[-1] < right
    # the road is narrower at the far end than at the hit line, and fits its rect with the rails
    far = hw.edge_x(hw.proj.far_y)
    near = hw.edge_x(hw.rect.bottom)
    assert far[1] - far[0] < near[1] - near[0]
    assert near[0] - hw.rail_w >= hw.rect.left - 1 and near[1] + hw.rail_w <= hw.rect.right + 1


@pytest.mark.parametrize("layout", ["full", "compact"])
@pytest.mark.parametrize("size", [(600, 720), (380, 450), (900, 1080)])
@pytest.mark.parametrize("reduce_motion", [False, True])
def test_the_highway_draws_in_every_state(text, layout, size, reduce_motion):
    lanes = LAYOUTS[layout].lanes
    notes = [TimedNote(0.25 * i, lanes[i % len(lanes)], ghost=i % 5 == 0) for i in range(40)]
    hw = make(text, size, layout, reduce_motion, notes)
    surface = pygame.Surface((1100, 1100))
    grid = [(i * 0.5, i % 4 == 0) for i in range(20)]
    results: list[Judgement | None] = [None] * len(notes)
    results[0] = Judgement.MISS
    for i, judgement in enumerate(Judgement):
        hw.register(hw.layout.lanes[i % len(hw.layout.lanes)], judgement, 10.0, -0.01)
    for wall in (10.0, 10.05, 10.2, 11.0):
        hw.draw(surface, 1.0, wall, results, grid, combo=12)
    # the hit line is lit across the road
    assert surface.get_at((hw.rect.centerx, hw.hit_y))[:3] == ui.HIT_LINE


def test_reduce_motion_draws_no_beam_or_sparks(text):
    surface = pygame.display.get_surface()
    pictures = []
    for reduce_motion, hit in ((False, False), (False, True), (True, True)):
        hw = make(text, reduce_motion=reduce_motion, notes=[])
        if hit:
            hw.register("snare", Judgement.PERFECT, 5.0, 0.0)
        surface.fill((0, 0, 0))
        hw.draw(surface, 0.0, 5.0, [], [])
        # up the lane, above the pad and the judgement word, only the beam reaches
        column = [round(hw.proj.y(u / 100)) for u in range(15, 40)]
        pictures.append([surface.get_at((round(hw.lane_x("snare", y)), y))[:3] for y in column])
    idle, moving, still = pictures
    assert still == idle
    assert sum(map(sum, moving)) > sum(map(sum, idle)) * 1.1


@pytest.mark.parametrize("size", [(800, 450), (1024, 640), (1280, 720), (1920, 1080)])
@pytest.mark.parametrize("layout", ["full", "compact"])
def test_the_play_screen_draws_in_every_state(monkeypatch, tmp_path, size, layout):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    from drumgame.chart.demo import rock_beat
    from drumgame.config import load_config
    from drumgame.game.display import open_display
    from drumgame.game.screens.play import PlayScreen
    from drumgame.input.events import HitEvent
    from drumgame.input.keyboard_in import KeyboardInput

    pygame.display.init()
    pygame.font.init()
    try:
        config = load_config()
        config.layout = LAYOUTS[layout]
        config.metronome = True  # with no audio device, the warning line shows too
        hits: queue.Queue = queue.Queue()
        play = PlayScreen(
            open_display(*size, False), rock_beat(bars=4, bpm=200), config, hits,
            KeyboardInput(hits, {}), "MIDI: test", True,
        )  # fmt: skip
        play.start()
        clock = {"t": 50.0}
        play.clock._time_fn = lambda: clock["t"]
        surface = play.screen
        w, h = size
        # count-in, then playing with hits, practice lines, pause, preparing, F3, results
        play.clock.start(-1.0)
        play.draw(play.clock.now(), clock["t"])
        play.clock.start(0.0)
        for note in play.judge.notes[:12]:
            clock["t"] = 50.0 + note.time
            hits.put(HitEvent(clock["t"], note.lane, 100, "midi"))
            play._drain_hits(clock["t"])
            for res in play.judge.update(play.clock.now()):
                play.highway.register(res.lane, res.judgement, clock["t"])
            play.draw(play.clock.now(), clock["t"])
        assert play.judge.stats.combo >= 4
        assert play.gauge_rect.left >= 0 and play.panel.right <= w
        assert play.gauge_rect.bottom <= h and play.panel.bottom <= h
        assert play._panel_plan(), "the right-hand column always shows something"
        play.practice.speed = 0.8
        play.notice = "Clean!"
        play.draw(play.clock.now(), clock["t"])
        play.diagnostics.visible = True
        play.toggle_pause()
        play.draw(play.clock.now(), clock["t"])
        play._prep = (0.7, None)
        play.draw(play.clock.now(), clock["t"])
        assert surface.get_size() == size
    finally:
        pygame.quit()
