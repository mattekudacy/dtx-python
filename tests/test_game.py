from array import array

import pytest

from drumgame.chart.demo import rock_beat
from drumgame.chart.model import Chart, Note, TempoEvent, TimeSigEvent
from drumgame.chart.timing import chart_tempo_map
from drumgame.config import load_config
from drumgame.game.clock import SongClock
from drumgame.game.metronome import click_schedule, render_click_track
from drumgame.lanes import LANES


class FakeTime:
    def __init__(self):
        self.t = 50.0

    def __call__(self):
        return self.t


def test_clock_lead_in_and_hit_conversion():
    ft = FakeTime()
    clock = SongClock(time_fn=ft)
    clock.start(-2.0)
    assert clock.now() == pytest.approx(-2.0)
    ft.t += 3.0
    assert clock.now() == pytest.approx(1.0)
    assert clock.to_song_time(ft.t - 0.25) == pytest.approx(0.75)


def test_clock_offset():
    ft = FakeTime()
    clock = SongClock(offset_s=0.040, time_fn=ft)
    clock.start()
    ft.t += 1.0
    assert clock.now() == pytest.approx(1.040)


def test_clock_pause_resume():
    ft = FakeTime()
    clock = SongClock(time_fn=ft)
    clock.start()
    ft.t += 1.0
    clock.pause()
    ft.t += 5.0
    assert clock.paused and clock.now() == pytest.approx(1.0)
    clock.resume()
    ft.t += 0.5
    assert clock.running and clock.now() == pytest.approx(1.5)


def test_clock_must_be_started():
    with pytest.raises(RuntimeError):
        SongClock().now()


def test_click_schedule_count_in_and_accents():
    chart = Chart(
        tempos=[TempoEvent(0, 120)],
        time_signatures=[TimeSigEvent(0, 3, 4)],
        notes=[Note(1440, "kick")],
    )
    lead_in, clicks = click_schedule(chart, chart_tempo_map(chart))
    assert lead_in == pytest.approx(2.0)
    assert [t for t, _ in clicks] == pytest.approx([-2.0, -1.5, -1.0, -0.5, 0.0, 0.5, 1.0, 1.5])
    assert [a for _, a in clicks] == [True, False, False, False, True, False, False, True]


def test_render_click_track_places_clicks_sample_accurately():
    rate = 8000
    pcm = array("h", render_click_track([(-1.0, True), (0.0, False), (0.5, False)], 1.0, rate, 2))
    left, right = pcm[0::2], pcm[1::2]
    assert left == right
    assert len(left) == int((0.5 + 1.0 + 0.5) * rate)

    def loud(start_s):
        s = int(start_s * rate)
        return max(abs(v) for v in left[s : s + 40]) > 3000

    def silent(start_s, end_s):
        return not any(left[int(start_s * rate) : int(end_s * rate)])

    assert loud(0.0) and loud(1.0) and loud(1.5)
    assert silent(0.05, 1.0) and silent(1.05, 1.5)
    assert left[rate - 1] == 0 and any(left[rate : rate + 3])  # onset on the exact sample


def test_render_click_track_mono_and_empty():
    assert render_click_track([], 0.0) == b""
    mono = render_click_track([(0.0, True)], 0.0, 8000, 1)
    assert len(mono) == 2 * int(0.5 * 8000)


def test_default_config_loads(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    cfg = load_config()
    assert cfg.midi_channel is None and cfg.debounce_s == pytest.approx(0.030)
    assert cfg.windows.perfect_s == pytest.approx(0.050)
    assert cfg.midi_map[36] == "kick" and cfg.midi_map[53] == "ride"
    assert set(cfg.midi_map.values()) == set(LANES)
    assert set(cfg.keyboard.values()) == set(LANES)
    assert cfg.layout.name == "full"


def test_user_config_overrides_only_what_it_sets(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    (tmp_path / "drumgame").mkdir()
    (tmp_path / "drumgame" / "config.toml").write_text(
        '[input]\nmidi_channel = 10\n[midi_map]\n36 = ""\n60 = "kick"\n'
        '[video]\nlayout = "compact"\n'
    )
    cfg = load_config()
    assert cfg.midi_channel == 9
    assert 36 not in cfg.midi_map and cfg.midi_map[60] == "kick" and cfg.midi_map[38] == "snare"
    assert cfg.layout.name == "compact" and cfg.debounce_s == pytest.approx(0.030)


def test_bad_config_rejected(tmp_path):
    bad = tmp_path / "bad.toml"
    bad.write_text('[input.keyboard]\nx = "cowbell"\n')
    with pytest.raises(ValueError):
        load_config(bad)


def test_play_screen_headless_smoke(monkeypatch, tmp_path):
    """Runs the real play loop for a moment with dummy video/audio drivers."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    import queue
    import time

    import pygame

    from drumgame.game.screens.play import PlayScreen
    from drumgame.input.events import HitEvent
    from drumgame.input.keyboard_in import KeyboardInput, keymap_from_names

    cfg = load_config()
    pygame.mixer.pre_init(cfg.sample_rate, -16, 2, cfg.audio_buffer)
    pygame.init()
    try:
        screen = pygame.display.set_mode((cfg.width, cfg.height))
        hits = queue.Queue()
        keymap = keymap_from_names(cfg.keyboard)
        assert keymap[pygame.K_SPACE] == "kick" and keymap[pygame.K_SEMICOLON] == "ride"
        keyboard = KeyboardInput(hits, keymap)
        play = PlayScreen(screen, rock_beat(bars=2, bpm=240), cfg, hits, keyboard, "test")
        play.start()
        # A kick exactly on the first note, as if stamped by the MIDI thread.
        hits.put(HitEvent(time.perf_counter() + play.lead_in, "kick", 100, "midi"))
        pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_d))
        orig_start = play.start
        play.start = lambda: None  # run() would otherwise restart and drop the queued hits
        stats = play.run(max_seconds=0.3)
        play.start = orig_start
        assert stats.total == len(play.notes) > 0
        assert stats.perfect == 1 and stats.stray == 1
    finally:
        pygame.quit()


def test_window_size_and_scroll_are_validated():
    from drumgame.config import Config, default_dict

    for patch in ({"width": 500}, {"height": 300}, {"scroll_seconds": 0}, {"ui_scale": 3.0}):
        data = default_dict()
        data["video"].update(patch)
        with pytest.raises(ValueError):
            Config.from_dict(data)


def test_fit_scale():
    from drumgame.game.ui import fit_scale

    assert fit_scale(1280, 720) == pytest.approx(1.0)
    assert fit_scale(1920, 1080) == pytest.approx(1.5)
    assert fit_scale(2560, 1080) == pytest.approx(1.5)  # limited by height
    assert fit_scale(640, 360) == pytest.approx(0.5)
    # A ui_scale above 1 enlarges only until the layout runs out of room.
    assert fit_scale(1280, 720, 1.1) == pytest.approx(1.1)
    assert fit_scale(1280, 720, 2.0) == pytest.approx(720 / 640)
    assert fit_scale(1280, 720, 0.5) == pytest.approx(0.5)


def _headless_play(monkeypatch, tmp_path, overrides=None, size=None):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    import queue

    import pygame

    from drumgame.game.screens.play import PlayScreen
    from drumgame.input.keyboard_in import KeyboardInput, keymap_from_names

    cfg = load_config(overrides=overrides)
    pygame.init()
    screen = pygame.display.set_mode(size or (cfg.width, cfg.height))
    hits = queue.Queue()
    keyboard = KeyboardInput(hits, keymap_from_names(cfg.keyboard))
    return PlayScreen(screen, rock_beat(bars=8, bpm=600), cfg, hits, keyboard, "test"), pygame


def test_song_fails_when_gauge_empties(monkeypatch, tmp_path):
    play, pygame = _headless_play(monkeypatch, tmp_path)
    try:
        play.run(max_seconds=1.2)  # nobody plays: every note is missed
        assert play.failed and play.finished and play.clock.paused
        assert play.judge.gauge.empty
        assert play.judge.stats.miss < play.judge.stats.total  # it stopped early
    finally:
        pygame.quit()


def test_no_fail_plays_to_the_end(monkeypatch, tmp_path):
    play, pygame = _headless_play(monkeypatch, tmp_path, {"judge": {"can_fail": False}})
    try:
        play.run(max_seconds=1.2)
        assert not play.failed and play.judge.gauge.empty
    finally:
        pygame.quit()


@pytest.mark.parametrize("size", [(640, 360), (1024, 640), (1920, 1080), (2560, 1080), (900, 1200)])
def test_layout_scales_and_stays_on_screen(monkeypatch, tmp_path, size):
    play, pygame = _headless_play(monkeypatch, tmp_path, size=size)
    try:
        w, h = size
        screen_rect = pygame.Rect(0, 0, w, h)
        assert play.text.scale == pytest.approx(min(w / 1280, h / 720))
        for rect in (play.gauge_rect, play.highway.rect, play.panel):
            assert screen_rect.contains(rect), rect
        assert play.gauge_rect.right <= play.highway.rect.left <= play.highway.rect.right
        assert play.highway.rect.right <= play.panel.left
        play.start()
        play.draw(1.0, 0.0)  # every drawing path runs without error at this size
        play.finished = True
        play.draw(1.0, 0.0)
        play.set_screen(pygame.display.set_mode((1280, 720)))  # as on a resize
        assert play.text.scale == pytest.approx(1.0)
    finally:
        pygame.quit()


def _simulate_audio(clock, ft, seconds, drift=1e-4, jitter=0.008, seed=3, period=0.0116):
    """A sound card whose clock runs `drift` fast, whose callbacks fire late by
    up to `jitter` seconds, reporting to the clock like the real engine will."""
    import random

    rng = random.Random(seed)
    start = ft.t
    while ft.t - start < seconds:
        ft.t += period
        true_song = (ft.t - start) * (1 + drift)  # what the card is really playing
        late = rng.uniform(0, jitter)
        clock.observe(true_song, ft.t + late)  # reported when the callback ran
    return start


def test_clock_observe_follows_a_drifting_audio_clock_through_jitter():
    ft = FakeTime()
    clock = SongClock(time_fn=ft)
    clock.start()
    start = _simulate_audio(clock, ft, seconds=120)
    true_song = (ft.t - start) * (1 + 1e-4)
    assert clock.now() == pytest.approx(true_song, abs=0.002)  # free-running would be 12 ms off


def test_clock_observe_is_ignored_while_paused_and_after_resume_relearns():
    ft = FakeTime()
    clock = SongClock(time_fn=ft)
    clock.start()
    ft.t += 1.0
    clock.pause()
    before = clock.now()
    clock.observe(99.0, ft.t)  # a stale callback arriving after the pause
    assert clock.now() == before
    ft.t += 5.0
    clock.resume()
    assert clock.now() == pytest.approx(before)
    clock.observe(before + 0.5, ft.t)  # first reading after resume snaps
    assert clock.now() == pytest.approx(before + 0.5)


def test_clock_observe_before_start_does_nothing():
    clock = SongClock(time_fn=FakeTime())
    clock.observe(1.0, 51.0)
    assert not clock.running


def test_clock_observe_corrects_a_single_late_first_reading():
    ft = FakeTime()
    clock = SongClock(time_fn=ft)
    clock.start()
    clock.observe(0.0, ft.t + 0.020)  # first callback 20 ms late: clock now 20 ms behind
    for _ in range(40):
        ft.t += 0.0116
        clock.observe(ft.t - 50.0, ft.t)  # then on time
    assert clock.now() == pytest.approx(ft.t - 50.0, abs=0.0005)


def test_needs_cjk_only_for_text_barlow_cannot_draw():
    from drumgame.game.ui import needs_cjk

    assert not needs_cjk("Rock Beat (built-in) - 100 BPM")
    assert not needs_cjk("Café – Ünïcode")  # Latin accents are in Barlow
    assert (
        needs_cjk("紅蓮華")
        and needs_cjk("ひらがな")
        and needs_cjk("한국어")
        and needs_cjk("Ｆｕｌｌ")
    )
    assert needs_cjk("Mixed 曲 title")


def test_cjk_text_renders_without_a_cjk_font_too(monkeypatch):
    """With no system CJK font the text still draws (as Barlow's missing-glyph box)."""
    import pygame

    from drumgame.game import ui

    monkeypatch.setattr(pygame.font, "match_font", lambda name: None)
    pygame.font.init()
    text = ui.Text(1.0)
    assert text.render("紅蓮華", ui.TITLE).get_width() > 0
    assert text.fit("紅蓮華" * 40, ui.TITLE, 200).endswith("...")


def test_play_screen_draws_a_banner_and_ignores_a_broken_one(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    import queue

    import pygame

    from drumgame.game.display import open_display
    from drumgame.game.screens.play import PlayScreen
    from drumgame.input.keyboard_in import KeyboardInput

    pygame.display.init()
    pygame.font.init()
    try:
        image = pygame.Surface((414, 410))
        image.fill((200, 30, 60))
        pygame.image.save(image, str(tmp_path / "banner.png"))
        (tmp_path / "broken.png").write_bytes(b"not an image")
        cfg = load_config()
        hits: queue.Queue = queue.Queue()
        for name, expect_banner in (("banner.png", True), ("broken.png", False), (None, False)):
            screen = PlayScreen(
                open_display(1280, 720, False), rock_beat(bars=2), cfg, hits,
                KeyboardInput(hits, {}), "t", False, None, None, tmp_path / name if name else None,
            )  # fmt: skip
            assert (screen._banner is not None) == expect_banner
            screen.start()
            screen.draw(0.0, 0.0)
            if expect_banner:
                side = screen._banner.get_height()
                assert screen._banner.get_width() <= side + 2  # square-ish source stays in its box
                x, y = screen.panel.left + 4, screen.panel.top + screen.px(60 + 74) + 4
                assert screen.screen.get_at((x, y))[:3] != (10, 11, 16)  # painted, not background
    finally:
        pygame.quit()
