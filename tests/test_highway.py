"""The flat highway: where lanes and notes are, and drawing."""

import itertools
import math
import queue

import pygame
import pytest

from drumgame.chart.model import TimedNote
from drumgame.game import svg, ui
from drumgame.game.highway import (
    CYMBALS,
    HOP_H,
    HOP_STAGGER_S,
    POPUP_S,
    SPARK_S,
    WORD_EXIT,
    WORD_OUT,
    WORD_POP,
    Highway,
    beat_phase,
    wedge_points,
    word_scale,
)
from drumgame.game.judge import Judgement
from drumgame.lanes import LAYOUTS, PEDAL_LANES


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


def test_a_notes_middle_is_on_the_hit_line_exactly_at_its_time(text):
    hw = make(text)
    assert hw.y_at(1.0, 1.0) == hw.hit_y
    assert hw.y_at(2.0, 1.0) == pytest.approx(hw.hit_y - hw.pps)
    assert hw.y_at(1.0 + hw.scroll_seconds, 1.0) == pytest.approx(hw.rect.top)
    # and the picture agrees: the snare's bar is centred on the line when due
    surface = pygame.display.get_surface()

    def bar_middle(now: float) -> float:
        surface.fill((0, 0, 0))
        hw.draw(surface, now, 99.0, [None, None], [])
        x = hw.lane_x("snare") + hw.lane_rect("snare").width // 4
        rows = [y for y in range(0, hw.hit_y - 20) if sum(surface.get_at((x, y))[:3]) > 330]
        return (rows[0] + rows[-1]) / 2

    for early in (0.3, 0.6, 0.9):
        assert bar_middle(1.0 - early) == pytest.approx(hw.y_at(1.0, 1.0 - early), abs=1.5)


def test_notes_fall_straight_down_at_a_steady_speed(text):
    hw = make(text)
    ys = [hw.y_at(1.0, i / 10) for i in range(10)]
    steps = [b - a for a, b in itertools.pairwise(ys)]
    assert all(step == pytest.approx(steps[0]) for step in steps) and steps[0] > 0


@pytest.mark.parametrize("layout", ["full", "compact"])
@pytest.mark.parametrize("width", [600, 381, 233])
def test_lanes_fill_the_road_edge_to_edge_in_order(text, layout, width):
    hw = make(text, (width, 720), layout)
    rects = [hw.lane_rect(lane) for lane in hw.layout.lanes]
    assert rects[0].left == hw.road.left and rects[-1].right == hw.road.right
    for a, b in itertools.pairwise(rects):
        assert a.right == b.left  # no gap, no overlap
    assert all(r.bottom == hw.hit_y for r in rects)
    assert hw.rect.contains(hw.road)
    assert hw.lane_rect("kick").width > hw.lane_rect("tom_hi").width  # kick gets more room


def test_pads_stay_inside_the_frame_and_under_the_line(text):
    hw = make(text)
    for lane in hw.layout.lanes:
        x, y = hw.pad_center(lane)
        assert hw.road.left < x < hw.road.right and hw.hit_y < y < hw.rect.bottom


def test_cymbals_and_pedals_carry_a_shape_so_lanes_read_without_colour(text):
    hw = make(text)
    plain = hw._note_sprites["snare", False][0].get_height()
    for lane in CYMBALS | PEDAL_LANES:
        assert hw._note_sprites[lane, False][0].get_height() > 1.8 * plain, lane
    points = wedge_points(50, 40, 30, 20, 0.3)
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    assert (min(xs) + max(xs)) / 2 == pytest.approx(50)
    assert (min(ys) + max(ys)) / 2 == pytest.approx(40)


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
    # the hit line runs across the road, wherever no burst covers it
    hw.hits.clear()
    hw.draw(surface, -9.0, 11.0, results, [], combo=0)
    for x in (hw.road.left + 2, hw.rect.centerx, hw.road.right - 3):
        assert surface.get_at((x, hw.hit_y))[:3] == ui.HIT_LINE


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
        column = range(hw.hit_y // 2, hw.hit_y * 3 // 4)
        pictures.append([surface.get_at((hw.lane_x("snare"), y))[:3] for y in column])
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
        _w, _h = size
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
        for rect in (play.gauge_rect, play.panel, play.map_rect, play.side):
            assert surface.get_rect().contains(rect)
        assert play._panel_plan(), "the score column always shows something"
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


def test_the_combo_jumps_digit_by_digit_then_the_word(text):
    hw = make(text, notes=[])
    surface = pygame.display.get_surface()
    hw.draw(surface, 1.0, 0.0, [], [], combo=110)
    hw.draw(surface, 1.0, 5.0, [], [], combo=111)
    peaks = []
    for slot in range(4):  # three digits and the word
        times = [5.0 + i / 600 for i in range(200)]
        peaks.append(max(times, key=lambda t: hw._hop_height(t, slot)))
        assert hw._hop_height(peaks[-1], slot) == pytest.approx(HOP_H)
        assert hw._hop_height(5.0, slot) == 0 and hw._hop_height(5.4, slot) == 0
    assert [b - a for a, b in itertools.pairwise(peaks)] == pytest.approx([HOP_STAGGER_S] * 3)


def test_only_the_digit_whose_turn_it_is_has_left_its_place(text):
    hw = make(text, notes=[])
    surface = pygame.display.get_surface()
    mid = hw.road.centerx

    def tops(wall: float) -> tuple[int, int]:
        """The highest white row of the first digit and of the last one."""
        surface.fill((0, 0, 0))
        hw.draw(surface, 1.0, wall, [], [], combo=111)
        found = []
        for xs in (range(hw.road.left, mid - 45, 2), range(mid + 45, hw.road.right, 2)):
            found.append(
                next(
                    y
                    for y in range(hw.hit_y // 2)
                    if any(min(surface.get_at((x, y))[:3]) > 200 for x in xs)
                )
            )
        return found[0], found[1]

    hw.draw(surface, 1.0, 0.0, [], [], combo=110)
    rest = tops(5.0)  # the hit itself starts from rest
    left, right = tops(5.05)
    assert left < rest[0] - 8 and right == rest[1]
    assert tops(6.0) == rest


def test_a_quick_next_hit_starts_the_wave_again_from_the_left(text):
    hw = make(text, notes=[])
    surface = pygame.display.get_surface()
    hw.draw(surface, 1.0, 0.0, [], [], combo=5)
    hw.draw(surface, 1.0, 0.05, [], [], combo=6)
    assert hw._hop_height(0.1, 0) == pytest.approx(HOP_H)
    assert hw._hop_height(0.05, 1) == 0


def test_reduced_motion_keeps_the_combo_still(text):
    hw = make(text, reduce_motion=True, notes=[])
    surface = pygame.display.get_surface()
    hw.draw(surface, 1.0, 0.0, [], [], combo=5)
    assert hw._hop_height(0.05, 0) == 0


GRID = [(i * 0.5, i % 4 == 0) for i in range(9)]  # 120 bpm


def test_the_beat_phase_follows_the_tempo_and_carries_on_past_the_ends():
    grid = [(1.0, True), (1.5, False), (2.5, False)]  # the tempo halves at 1.5 s
    for now, phase in ((1.0, 0.0), (1.25, 0.5), (1.5, 0.0), (1.75, 0.25), (2.5, 0.0), (3.0, 0.5)):
        assert beat_phase(grid, now) == pytest.approx(phase), now
    assert beat_phase(grid, 0.875) == pytest.approx(0.75)  # the count-in, at the first tempo
    assert beat_phase([], 3.0) == beat_phase(grid[:1], 3.0) == 0
    assert beat_phase([(1.0, True), (1.0, True)], 3.0) == 0


def picture(hw, now, wall=99.0, grid=GRID):
    """The first note's surroundings, as drawn at song time `now`."""
    surface = pygame.display.get_surface()
    surface.fill((0, 0, 0))
    hw._background.fill((0, 0, 0))  # no lane pattern: only the note moves
    hw.draw(surface, now, wall, [None] * len(hw.notes), grid)
    note = hw.notes[0]
    box = pygame.Rect(0, 0, hw.lane_rect(note.lane).width, 60)
    box.center = (hw.lane_x(note.lane), round(hw.y_at(note.time, now)))
    return pygame.image.tobytes(surface.subsurface(box), "RGB")


@pytest.mark.parametrize("lane", ["hihat", "kick", "hh_pedal", "ride"])
def test_shapes_rock_once_a_beat_with_song_time(text, lane):
    hw = make(text, notes=[TimedNote(2.1, lane)])
    beat, between = picture(hw, 1.0), picture(hw, 1.25)
    assert beat != between
    assert picture(hw, 1.5) == beat  # the same again one beat later
    assert picture(hw, 1.25, wall=123.0) == between  # a paused song stands still


@pytest.mark.parametrize("lane", ["hihat", "kick", "snare"])
def test_reduced_motion_keeps_the_notes_still(text, lane):
    hw = make(text, reduce_motion=True, notes=[TimedNote(2.1, lane)])
    assert picture(hw, 1.0) == picture(hw, 1.25)


@pytest.mark.parametrize("scale", [0.5, 0.75, 1.0, 1.25, 1.5])
@pytest.mark.parametrize("ghost", [False, True])
def test_the_bar_never_moves_whatever_rides_on_it(text, scale, ghost):
    hw = make(ui.Text(scale), (round(600 * scale), round(720 * scale)))
    for lane in hw.layout.lanes:
        plain = hw._note_sprites["snare", ghost][0].get_rect(center=(0, 100))
        for sprite in hw._note_sprites[lane, ghost]:
            # the middle of the bar, brightest at its centre, is where a plain bar has it
            box = sprite.get_rect(center=(0, 100))
            assert box.height % 2 == plain.height % 2
            x = box.width // 2
            white = [min(sprite.get_at((x, y))[:3]) for y in range(box.height)]
            rows = [y for y, value in enumerate(white) if value >= max(white) - 3]
            middle = box.top + (rows[0] + rows[-1]) / 2
            assert middle == pytest.approx(plain.top + (plain.height - 1) / 2, abs=1.0), lane


def test_a_burst_adds_light_in_the_lanes_colour_then_goes(text):
    hw = make(text, notes=[])
    surface = pygame.display.get_surface()

    def around(wall):
        surface.fill((0, 0, 0))
        hw.draw(surface, 0.0, wall, [], [])
        x, y = hw.lane_x("tom_hi"), hw.hit_y
        return [surface.get_at((x + dx, y + dy))[:3] for dx in (-20, 0, 20) for dy in (-9, 9)]

    idle = around(5.0)
    hw.register("tom_hi", Judgement.STRAY, 4.8, None)  # its pad is lit no more
    assert around(5.0) == idle  # a stray hit does not burst
    hw.register("tom_hi", Judgement.PERFECT, 5.0, 0.0)
    hit = around(5.02)
    assert all(
        b >= a for old, new in zip(idle, hit, strict=True) for a, b in zip(old, new, strict=True)
    )
    assert sum(map(sum, hit)) > sum(map(sum, idle)) * 1.3
    assert around(5.01 + SPARK_S) == idle
    spark = hw._spark("tom_hi", 2)
    r, g, b = spark.get_at((spark.get_width() // 2 + 25, spark.get_height() // 2 + 5))[:3]
    assert g > r and g > b  # a green lane


def test_nothing_is_rasterised_while_playing(text):
    lanes = LAYOUTS["full"].lanes
    hw = make(text, notes=[TimedNote(0.1 * i, lanes[i % len(lanes)]) for i in range(60)])
    surface = pygame.display.get_surface()
    svg.stats["rasterised"] = 0
    for i in range(120):
        for lane in lanes:
            hw.register(lane, Judgement.STRAY if i % 2 else Judgement.MISS, i / 60)
        hw.hits["snare"] = (Judgement.GOOD, i // 20 / 3, 0.01)
        hw.draw(surface, i / 60, i / 60, [None] * 60, GRID)
    assert svg.stats["rasterised"] == 0


def test_a_word_lands_large_holds_still_then_collapses():
    last = WORD_OUT + len(WORD_EXIT) - 1
    for judgement in (Judgement.PERFECT, Judgement.GOOD, Judgement.MISS):
        life = [word_scale(judgement, i) for i in range(last + 1)]
        assert set(life[len(WORD_POP) : WORD_OUT]) == {(1.0, 1.0)}
        for before, after in itertools.pairwise(life[WORD_OUT - 1 :]):
            assert after[0] <= before[0] and after[1] <= before[1] and after != before
        flat = next(size for size in life[WORD_OUT:] if size[1] < 0.5)
        assert flat[0] == 1.0  # pressed flat before it closes up
        assert life[-1][0] < 0.1
    sizes = [word_scale(j, 0)[0] for j in (Judgement.PERFECT, Judgement.GOOD, Judgement.MISS)]
    assert sizes[0] > sizes[1] > sizes[2] == 1.0  # the better the hit, the bigger the landing


def word_box(hw, wall):
    """Where the words are at `wall`, told apart from the road by their pixels."""
    surface = pygame.Surface((1100, 1100), pygame.SRCALPHA)
    hw._draw_popups(surface, wall)
    return surface.get_bounding_rect()


@pytest.mark.parametrize("layout", ["full", "compact"])
@pytest.mark.parametrize("scale", [0.5, 1.0, 1.5])
def test_words_stay_on_the_road_and_off_the_line(text, layout, scale):
    hw = make(ui.Text(scale), (round(600 * scale), round(720 * scale)), layout, notes=[])
    above = pygame.Rect(hw.road.left, hw.rect.top, hw.road.width, hw.hit_y - hw.rect.top)
    for judgement in (Judgement.PERFECT, Judgement.GOOD, Judgement.MISS):
        for lane in hw.layout.lanes:
            hw.register(lane, judgement, 0.0, 0.01)
        for i in (0, WORD_OUT - 1, WORD_OUT + 4, WORD_OUT + len(WORD_EXIT) - 1):
            box = word_box(hw, (i + 0.5) / 60)
            assert box.width and above.contains(box), (judgement, i)


def test_a_new_hit_in_the_lane_pops_its_word_again(text):
    hw = make(text, notes=[])
    hw.register("snare", Judgement.PERFECT, 0.0)
    landed, held = word_box(hw, 0.001), word_box(hw, 0.15)
    assert landed.width > 1.4 * held.width
    assert word_box(hw, 0.2) == held  # it does not drift
    hw.register("snare", Judgement.PERFECT, 0.2)
    assert word_box(hw, 0.201) == landed
    assert word_box(hw, 0.2 + POPUP_S).size == (0, 0)
    # the very last instant still has a frame to show, whatever rounding does
    hw.register("snare", Judgement.PERFECT, 0.0)
    assert word_box(hw, math.nextafter(POPUP_S, 0)).width


def test_the_newest_word_is_drawn_over_its_neighbours(text):
    hw = make(text, notes=[])
    for lane in ("snare", "tom_hi", "snare"):
        hw.register(lane, Judgement.PERFECT, 0.0)
    assert list(hw.hits) == ["tom_hi", "snare"]


def test_reduced_motion_keeps_the_word_still_and_fades_it(text):
    hw = make(text, reduce_motion=True, notes=[])
    hw.register("snare", Judgement.PERFECT, 0.0)
    boxes = {tuple(word_box(hw, i / 60)) for i in range(20)}
    assert len(boxes) == 1
    assert len(hw._popups) == 1  # only ever its own size
    faint = hw._popup(Judgement.PERFECT).get_alpha()
    assert faint is not None and faint < 255


def test_a_words_frames_are_made_once(text, monkeypatch):
    hw = make(text, notes=[])
    made = []
    scale = pygame.transform.smoothscale
    monkeypatch.setattr(pygame.transform, "smoothscale", lambda *a: made.append(a) or scale(*a))
    surface = pygame.display.get_surface()

    def cycle():
        for lane in hw.layout.lanes:
            hw.register(lane, Judgement.PERFECT, 0.0)
        for i in range(30):
            hw._draw_popups(surface, i / 60)

    cycle()
    assert 0 < len(made) <= len(WORD_POP) + len(WORD_EXIT)
    made.clear()
    cycle()
    assert not made


def test_a_marked_note_carries_its_hand_on_that_hands_side(text):
    notes = [TimedNote(1.0, "snare", hand="R"), TimedNote(1.0, "tom_hi", hand="L")]
    hw = make(text, notes=notes)
    surface = pygame.display.get_surface()
    hw.draw(surface, 0.5, 99.0, [None, None], [])
    y = round(hw.y_at(1.0, 0.5))
    right, left = hw.hand_x("snare", "R"), hw.hand_x("tom_hi", "L")
    assert right > hw.lane_x("snare") and left < hw.lane_x("tom_hi")
    edge = hw._hands["R"].get_width() // 3  # inside the disc, beside the letter, off the bar
    assert min(surface.get_at((right, y - edge))[:3]) > 200  # R is dark on white
    assert max(surface.get_at((left, y - edge))[:3]) < 110  # L is white on black
    for lane, hand in (("snare", "R"), ("tom_hi", "L")):  # the disc stays in its lane
        disc = hw._hands[hand].get_rect(center=(hw.hand_x(lane, hand), y))
        assert hw.lane_rect(lane).contains(disc)


def test_a_chart_with_no_hands_draws_no_marks(text):
    assert make(text)._hands == {}
