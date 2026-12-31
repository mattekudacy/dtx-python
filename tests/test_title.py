"""The title screen: its timing, skipping it, leaving it, and what it draws."""

import math
import queue
import time

import numpy as np
import pytest

from drumgame.game import menu_music, pads
from drumgame.game.audio import AudioEngine
from drumgame.game.screens import title
from drumgame.game.screens.title import (
    CLICKS,
    DRUM_AT,
    EXIT_S,
    LAND_AT,
    PROMPT_AT,
    TitleScreen,
    since,
    struck,
)  # fmt: skip
from drumgame.input.events import HitEvent


@pytest.fixture
def pg(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setattr(menu_music, "MUSIC", menu_music.MenuMusic())
    monkeypatch.setattr(pads.PADS, "queue", None)
    import pygame

    pygame.display.init()
    pygame.font.init()
    yield pygame
    pygame.quit()


class Recorder:
    audio = None

    def __init__(self):
        self.played = []

    def play(self, name):
        self.played.append(name)

    def lock(self):
        self.played.append("lock")


def make(size=(800, 450), still=False, with_hub=True, **kw):
    from drumgame.config import load_config
    from drumgame.game.display import open_display
    from drumgame.game.pages import PAGES
    from drumgame.game.screens.hub import HubScreen, Status

    config = load_config()
    config.reduce_motion = still
    surface = open_display(*size, False)
    status = Status("MIDI: TD-17", True, 0.0, True)
    hub = HubScreen(surface, config, PAGES["main"], lambda: status) if with_hub else None
    screen = TitleScreen(surface, config, hub, **kw)
    screen.sounds = Recorder()
    return screen


def shot(pg, screen, now):
    screen.draw(now)
    return pg.surfarray.array3d(screen.screen).astype(np.int16)


def key(pg, *codes):
    for code in codes:
        pg.event.post(pg.event.Event(pg.KEYDOWN, key=code, mod=0, unicode="", scancode=0))


# -- the arrangement ---------------------------------------------------------------


def test_the_toms_fill_into_the_landing_and_a_crash_lands_on_it():
    assert "crash_l" in struck(0) and "kick" in struck(0)
    assert struck(-2) == ("tom_mid",) and struck(-40) == ()
    assert "snare" in struck(2) and "kick" in struck(4)
    assert struck(title.PHRASE) == struck(0)  # round again


def test_since_counts_from_the_last_hit():
    assert since("crash_l", 1.0) == pytest.approx(menu_music.BEAT_S)
    assert since("crash_l", 12.0) > 5  # long ago


def test_the_words_of_the_recording_are_three_beats_apart():
    pytest.importorskip("miniaudio")
    from drumgame.game import voices

    pcm = voices.load_voice(voices.voice_path(voices.NAME), 44100)
    level = np.abs(pcm[:, 0].astype(float))

    def loud(t):
        return level[int(t * 44100) : int((t + 0.05) * 44100)].max() / 32767

    second = title.DRUM_IN_CLIP_S + (LAND_AT - DRUM_AT)
    assert loud(title.DRUM_IN_CLIP_S) > 0.5 and loud(second) > 0.5
    assert loud(second - 0.2) < 0.1  # silence before "Freaks"


def test_the_drums_are_heard_on_their_beats(pg):
    screen = make()
    screen.begin(100.0)
    t = 0.0
    while t < LAND_AT + 0.1:
        screen.sound(100.0 + t)
        t += 1 / 60
    played = screen.sounds.played
    assert played[: len(CLICKS)] == ["hh_pedal"] * 4
    assert played[4:] == ["kick", "snare", "tom_hi", "tom_mid", "tom_floor",
                          "kick", "crash_l", "crash_r"]  # fmt: skip


# -- pressing things ---------------------------------------------------------------


def test_the_first_press_lands_the_logo_and_the_second_leaves(pg):
    screen = make()
    screen.begin(100.0)
    screen.sound(100.5)
    screen.sounds.played.clear()
    screen.press(100.6)
    assert screen.at(100.6) == pytest.approx(LAND_AT) and screen._exit is None
    screen.sound(100.6)
    assert screen.sounds.played == ["kick", "crash_l", "crash_r"]  # the fill is not caught up on
    screen.press(100.9)
    assert screen._exit == 100.9
    screen.press(101.0)  # on the way out nothing more happens
    assert screen._exit == 100.9 and screen.sounds.played[-1] == "lock"


def test_a_press_just_too_late_to_skip_does_not_leave(pg):
    screen = make()
    screen.begin(100.0)
    screen.press(100.0 + LAND_AT + 0.1)
    assert screen._exit is None
    screen.press(100.0 + LAND_AT + title.GRACE_S + 0.1)
    assert screen._exit is not None


@pytest.mark.parametrize("how", ["key", "escape", "mouse"])
def test_any_key_or_click_goes_through_to_the_menu(pg, how):
    screen = make()
    pg.event.clear()
    for _ in range(2):
        if how == "mouse":
            pg.event.post(pg.event.Event(pg.MOUSEBUTTONDOWN, button=1, pos=(5, 5)))
        else:
            key(pg, pg.K_ESCAPE if how == "escape" else pg.K_j)
    started = time.perf_counter()
    assert screen.run(max_seconds=20) is True
    assert screen._exit is not None and time.perf_counter() - started < 10


def test_modifiers_do_not_count_and_f11_is_still_fullscreen(pg, monkeypatch):
    screen = make()
    toggled = []
    monkeypatch.setattr(screen, "toggle_fullscreen", lambda: toggled.append(1))
    pg.event.clear()
    key(pg, pg.K_LALT, pg.K_LSHIFT, pg.K_F11)
    assert screen.run(max_seconds=0.1) is True
    assert screen._exit is None and toggled == [1]


def test_closing_the_window_is_reported(pg):
    screen = make()
    pg.event.clear()
    pg.event.post(pg.event.Event(pg.QUIT))
    assert screen.run(max_seconds=5) is False and screen.quit_requested


def test_a_pad_leaves_the_title_and_its_echo_chooses_nothing_on_the_menu(pg, monkeypatch):
    screen = make()
    hits = queue.Queue()
    monkeypatch.setattr(pads.PADS, "queue", hits)
    pg.event.clear()
    screen.begin(time.perf_counter())
    screen._start -= PROMPT_AT  # the entrance is over
    monkeypatch.setattr(screen, "begin", lambda now: None)
    monkeypatch.setattr(pads, "GUARD_S", 0.05)
    real = screen.present

    def drumming(idle_hide=False):  # the player goes on hitting the snare the whole time
        hits.put(HitEvent(time.perf_counter(), "snare", 100, "midi"))
        real(idle_hide)

    monkeypatch.setattr(screen, "present", drumming)
    assert screen.run(max_seconds=10) is True
    assert screen._exit is not None  # the pad did it
    monkeypatch.setattr(pads, "GUARD_S", 0.6)
    hits.put(HitEvent(time.perf_counter(), "snare", 100, "midi"))
    assert screen.hub.run(max_seconds=0.3) is None  # still on the main menu
    assert hits.empty()


# -- pictures ----------------------------------------------------------------------


@pytest.mark.parametrize("size", [(640, 360), (800, 450), (1280, 720), (1000, 900)])
def test_every_moment_draws_at_every_size(pg, size):
    screen = make(size, version="v1.2.3")
    screen.begin(100.0)
    for t in (0.0, 0.2, 0.4, 1.0, 1.75, 1.95, 2.6, 2.9, 3.0, 3.1, 3.3, 3.9, 6.0, 20.0):
        screen.draw(100.0 + t)
    screen.leave(121.0)
    for k in (0.0, 0.3, 0.7, 1.0):
        screen.draw(121.0 + EXIT_S * k)


def test_leaving_ends_on_the_main_menus_own_picture(pg):
    screen = make((1280, 720))
    screen.begin(100.0)
    screen.leave(110.0)
    now = 110.0 + EXIT_S
    last = shot(pg, screen, now)
    screen.hub.draw(now)
    menu = pg.surfarray.array3d(screen.screen).astype(np.int16)
    left = (slice(0, 600), slice(None))  # the buttons have yet to slide in on the right
    assert np.abs(last[left] - menu[left]).mean() < 1.0


def test_it_is_never_flashed_from_dark_to_light_and_back(pg):
    """Photosensitivity: over the whole entrance the screen brightens, it does not blink."""
    screen = make((640, 360))
    screen.begin(100.0)
    light = [shot(pg, screen, 100 + i / 30).mean() / 255 for i in range(30 * 8)]
    turns, last = 0, light[0]
    direction = 0
    for v in light:  # count swings of a tenth of full brightness or more
        if abs(v - last) >= 0.1:
            now = int(math.copysign(1, v - last))
            turns += now != direction
            direction, last = now, v
        elif (v - last) * direction > 0:
            last = v
    assert turns <= 2


def test_reduced_motion_is_the_finished_picture_and_stays_still(pg):
    screen = make(still=True)
    screen.begin(100.0)
    screen.sound(100.0)
    assert screen.sounds.played == []
    first = shot(pg, screen, 100.0)
    assert np.array_equal(first, shot(pg, screen, 103.3))
    screen.press(104.0)  # one press, and no wipe
    assert 104.0 - screen._exit >= EXIT_S


def test_the_prompt_mentions_pads_only_with_a_kit(pg, monkeypatch):
    said = []
    real = title.ui.fancy
    monkeypatch.setattr(title.ui, "fancy", lambda *a, **k: said.append(a[2]) or real(*a, **k))
    for connected in (True, False):
        screen = make(still=True, kit_connected=lambda c=connected: c)
        screen.begin(100.0)
        said.clear()
        screen.draw(100.0)
        assert said == ["PRESS ENTER OR HIT A PAD" if connected else "PRESS ENTER"]


@pytest.mark.parametrize("size", [(640, 360), (1280, 720), (1920, 1080), (900, 800)])
def test_the_whole_kit_is_inside_the_window(pg, size):
    screen = make(size)
    window = pg.Rect((0, 0), size)
    for piece in screen.kit.pieces:
        for part in (piece.stand, piece.moving[len(piece.moving) // 2]):
            if part is not None:
                seen = part.face.get_bounding_rect(min_alpha=40)
                seen.move_ip(piece.at[0] - part.anchor[0], piece.at[1] - part.anchor[1])
                assert window.contains(seen), piece.spot


def test_the_kit_has_a_piece_for_everything_the_band_plays(pg):
    lanes = {piece.spot.lane for piece in make().kit.pieces}
    played = {lane for step in range(-8, title.PHRASE) for lane in struck(step)}
    assert played <= lanes


def test_a_struck_piece_moves_and_the_others_do_not(pg):
    from drumgame.game import kit_art

    screen = make((1280, 720), with_hub=False)

    def drawn(hit):
        screen.screen.fill((0, 0, 0))
        screen.kit.draw(screen.screen, lambda p: (0.03 if p.spot.lane == hit else 99.0, 0, 0))
        return pg.surfarray.array3d(screen.screen).astype(np.int16)

    rest = drawn(None)
    for lane in ("crash_l", "hihat", "snare"):  # all on the left
        moved = np.abs(drawn(lane) - rest).max(axis=2) > 30
        assert moved[:640].any() and not moved[640:].any()
    assert kit_art.swing(5.0) == 0.0 and kit_art.dip(5.0) == 0.0


def test_no_mascot_and_no_menu_behind_still_work(pg, monkeypatch):
    monkeypatch.setattr(title.art, "mascot_surface", lambda w, h: None)
    screen = make()
    screen.begin(100.0)
    screen.draw(105.0)
    screen.leave(106.0)
    screen.draw(106.3)
    alone = make(with_hub=False)
    alone.begin(100.0)
    alone.leave(105.0)
    assert 105.0 - alone._exit >= EXIT_S


def test_a_resize_during_the_entrance_or_the_exit(pg):
    from drumgame.game.display import open_display

    screen = make()
    screen.begin(time.perf_counter())
    screen.set_screen(open_display(1000, 600, False))
    screen.draw(time.perf_counter() + 0.5)
    assert screen._dark is not None and screen._dark[0].get_size() == (1000, 600)
    screen.leave(time.perf_counter())
    screen.set_screen(open_display(800, 450, False))
    assert time.perf_counter() - screen._exit > EXIT_S  # just goes


# -- with sound ----------------------------------------------------------------------


def test_the_name_and_the_music_come_in_on_their_cues(pg):
    miniaudio = pytest.importorskip("miniaudio")
    engine = AudioEngine(44100, 1024)
    assert engine.open(backends=[miniaudio.Backend.NULL]), engine.error
    try:
        from drumgame.game import voices

        music = menu_music.MUSIC
        music.attach(engine, lambda: 100, voice=voices.voice_path(voices.NAME))
        screen = make()
        screen.begin(time.perf_counter())
        deadline = time.time() + 10
        while (music._pcm is None or not music.voice.ready) and time.time() < deadline:
            time.sleep(0.02)
        base = time.perf_counter()
        screen._start = base
        screen.sound(base + title.VOICE_AT - 0.1)
        assert not any(v[4] == "name" for v in engine._voices)
        screen.sound(base + title.VOICE_AT + 0.01)
        assert any(v[4] == "name" for v in engine._voices) and not engine.playing
        screen.skip(time.perf_counter())
        screen.sound(time.perf_counter())
        assert music.owns_audio() and screen.background_music
        time.sleep(0.4)
        now = time.perf_counter()
        # the music's own beat agrees with the entrance's clock
        assert music.beats(now) == pytest.approx((screen.at(now) - LAND_AT) / menu_music.BEAT_S,
                                                 abs=0.35)  # fmt: skip
        assert screen.beat(now) == music.beats(now)
        screen.leave(now)
        assert not any(v[4] == "name" for v in engine._voices)  # not over the main menu
        assert engine.playing  # the music goes on
    finally:
        engine.close()


# -- in the game ---------------------------------------------------------------------


def test_the_menu_shows_it_once_and_closing_it_closes_the_game(pg, monkeypatch, tmp_path):
    import drumgame.main as main
    from drumgame.game.screens.hub import HubScreen

    monkeypatch.setattr(main, "open_audio", lambda config: None)
    order = []
    answers = iter([True, False])
    monkeypatch.setattr(
        TitleScreen, "run", lambda self, max_seconds=None: order.append("title") or next(answers)
    )
    picks = iter(["Training", None, None])

    def fake_run(self, max_seconds=None):
        order.append(self.page.id)
        label = next(picks)
        return next((i for i in self.page.items if i.label == label), None)

    monkeypatch.setattr(HubScreen, "run", fake_run)
    args = main.build_parser().parse_args(["--songs", str(tmp_path), "--no-midi"])
    assert main.menu(main.load_config(None, {}), args) == 0
    assert order == ["title", "main", "training", "main"]  # not again on the way back
    order.clear()
    assert main.menu(main.load_config(None, {}), args) == 0
    assert order == ["title"]
