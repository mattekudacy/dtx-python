"""The restyled screens draw in every state at several sizes, and the shared
furniture they are built from behaves."""

import queue

import pygame
import pytest

SIZES = [(800, 450), (1024, 640), (1280, 720), (1920, 1080)]


@pytest.fixture
def display(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    pygame.display.init()
    pygame.font.init()
    yield
    pygame.quit()


def config():
    from drumgame.config import load_config

    return load_config()


def test_hint_lines_wrap_without_dropping_a_key(display):
    from drumgame.game import chrome, ui

    text = ui.Text(1.0)
    hints = "Enter resume    Backspace restart    Esc quit    [ ] speed    T speed trainer"
    lines = chrome.hint_lines(text, hints, 300)
    assert len(lines) > 1
    assert all(chrome.hints_width(text, line) <= 300 for line in lines[1:] if " " in line)
    # every segment shows up once, in order
    flat = [seg for line in lines for seg in chrome.hint_segments(line)]
    assert flat == chrome.hint_segments(hints)
    assert chrome.hint_lines(text, hints, 5000) == [chrome.hint_lines(text, hints, 5000)[0]]


def test_screen_frame_leaves_room_between_the_title_and_the_status_bar(display):
    from drumgame.game import chrome, ui

    for size in SIZES:
        screen = pygame.Surface(size)
        text = ui.Text(ui.fit_scale(*size))
        plate, content = chrome.screen_frame(screen, text, "SETTINGS", "Esc back", ("MIDI", True))
        assert content.top > plate.bottom
        assert content.bottom < size[1] - text.px(56)
        assert content.left >= 0 and content.right <= size[0]
        # the status text sits on the dark bar, the light on its left
        notice = chrome.screen_frame(screen, text, "X", "Esc back", notice=("Saved", ui.WARN))
        assert notice[1] == content


def test_a_chosen_list_row_glows_and_is_marked(display):
    from drumgame.game import art, chrome, ui

    text = ui.Text(1.0)
    screen = pygame.Surface((600, 120))
    row = pygame.Rect(40, 30, 500, 50)
    screen.fill((0, 0, 0))
    x_plain = chrome.list_row(screen, text, row, False)
    plain = screen.get_at((row.left + 20, row.centery))[:3]
    screen.fill((0, 0, 0))
    x_chosen = chrome.list_row(screen, text, row, True, art.GREEN)
    marker = screen.get_at((row.left + 20, row.centery))[:3]
    assert x_plain == x_chosen > row.left
    assert marker[0] > 200 and marker[2] < 90 and marker != plain  # the orange marker
    halo = screen.get_at((row.left + 100, row.top - 4))[:3]
    assert halo[0] > 200 and halo[2] < 90  # the frame stands outside the row


def test_help_panel_is_only_as_tall_as_its_words(display):
    from drumgame.game import chrome, ui

    text = ui.Text(1.0)
    screen = pygame.Surface((800, 700))
    room = pygame.Rect(20, 20, 500, 600)
    short = chrome.help_panel(screen, text, room, "LAYOUT", "Full shows all ten lanes.")
    long = chrome.help_panel(screen, text, room, "LAYOUT", "word " * 200)
    assert short.height < long.height <= room.height


@pytest.mark.parametrize("size", SIZES)
def test_settings_draw_every_state(display, size):
    from drumgame.game.display import open_display
    from drumgame.game.screens.settings import ROWS, SettingsScreen

    screen = SettingsScreen(open_display(*size, False), config())
    for row in range(len(ROWS)):
        screen.row = row
        screen.draw(1.0 + row)
    screen.show_message("Saved to saved.json")
    screen.draw(2.0)
    screen.keys_open = True
    for lane in (0, 5, 9):
        screen.lane = lane
        screen.draw(3.0)
    screen.capturing = True
    screen.draw(4.0)
    screen.config.reduce_motion = True
    screen.draw(5.0)
    assert screen.screen.get_size() == size


@pytest.mark.parametrize("size", SIZES)
def test_warmups_draw_every_row(display, size):
    from drumgame.chart.warmups import EXERCISES, GROUPS
    from drumgame.game.display import open_display
    from drumgame.game.screens.warmup import WarmupScreen

    screen = WarmupScreen(open_display(*size, False), config())
    for exercise in EXERCISES:
        screen.group = GROUPS.index(exercise.group)
        screen.row = screen.listed.index(exercise)
        screen.draw(1.0)
    assert screen.screen.get_size() == size


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("connected", [True, False])
def test_calibrate_draws_every_state(display, size, connected):
    from drumgame.game.calibration import analyze
    from drumgame.game.display import open_display
    from drumgame.game.screens.calibrate import CalibrateScreen
    from drumgame.input.keyboard_in import KeyboardInput

    hits: queue.Queue = queue.Queue()
    screen = CalibrateScreen(open_display(*size, False), config(), hits,
                             KeyboardInput(hits, {}), "MIDI: test", connected)  # fmt: skip
    screen.start()
    screen.clock._time_fn = lambda: 100.0
    for t in (-2.0, -1.4, 0.5, 5.0):
        screen.clock.start(t)
        screen.hit_times[:] = [c + 0.01 for c in screen.click_times if 0 < c < t]
        screen.draw(screen.clock.now())
    on_time = [c + 0.012 for c in screen.click_times]
    screen.result = analyze(screen.click_times, on_time, screen.first_counted)
    assert screen.result.reliable
    screen.draw(screen.clock.now())
    screen.result = analyze(screen.click_times, [], screen.first_counted)
    assert not screen.result.reliable
    screen.draw(screen.clock.now())


@pytest.mark.parametrize("size", SIZES)
def test_learn_draws_every_state(display, size):
    from drumgame.game.display import open_display
    from drumgame.game.screens.learn import LearnScreen

    screen = LearnScreen(open_display(*size, False), config(), queue.Queue(), "MIDI: test")
    screen.draw()  # waiting for a hit
    screen.feed(36, 100)
    screen.feed(35, 90)
    screen.draw()
    while screen.session.current is not None:
        screen.session.next()
        screen.draw()
    assert screen.session.result()


@pytest.mark.parametrize("size", SIZES)
def test_results_draw_with_and_without_notes(display, size):
    from drumgame.chart.model import TimedNote
    from drumgame.game import theme, ui
    from drumgame.game.judge import HitWindows, Judge, grade
    from drumgame.game.report import build_report
    from drumgame.game.results_view import draw_results

    screen = pygame.Surface(size)
    text = ui.Text(ui.fit_scale(*size))
    notes = [TimedNote(0.5 * i, lane) for i, lane in enumerate(["snare", "kick", "hihat"] * 12)]
    for chart in (notes, []):
        judge = Judge(chart)
        for n in chart[::2]:
            judge.hit(n.lane, n.time + 0.012)
        judge.update(99.0)
        report = build_report(judge, [2.0 * b for b in range(10)])
        letter = grade(judge.stats.accuracy)
        draw_results(screen, text, report, judge.stats, letter, ui.OK, HitWindows(),
                     "W practise bars 2-3    Backspace retry    Esc quit", "A Song",
                     theme.Backdrop(size))  # fmt: skip


def test_the_warmups_description_sits_beside_the_list(display, monkeypatch):
    from drumgame.game import chrome
    from drumgame.game.display import open_display
    from drumgame.game.screens.warmup import WarmupScreen

    rooms = []
    real = chrome.help_panel
    monkeypatch.setattr(
        chrome, "help_panel", lambda s, t, rect, *a: (rooms.append(rect), real(s, t, rect, *a))
    )
    screen = WarmupScreen(open_display(1280, 720, False), config())
    screen.draw(1.0)
    assert rooms[0].width >= 300 and screen.screen.get_rect().contains(rooms[0])
