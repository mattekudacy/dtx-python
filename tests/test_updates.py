"""Telling the player about a new version."""

import io
import json

import pygame
import pytest

from drumgame import updates
from drumgame.config import load_config
from drumgame.game import pages
from drumgame.game.display import open_display
from drumgame.game.screens.hub import HubScreen, Status
from drumgame.settings import Settings


@pytest.fixture(autouse=True)
def headless(monkeypatch, tmp_path):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    pygame.init()
    yield
    pygame.quit()


def github(tag, asked):
    def opener(request, timeout):
        asked.append(request)
        return io.BytesIO(json.dumps({"tag_name": tag}).encode())

    return opener


@pytest.mark.parametrize("tag, mine, expected", [
    ("v0.1.3", "0.1.2", "0.1.3"), ("v0.1.10", "0.1.9", "0.1.10"), ("v0.1.2", "0.1.2", ""),
    ("v0.1.1", "0.1.2", ""), ("v0.2.0-beta", "0.1.2", ""), ("v0.1.3", "dev", ""),
])  # fmt: skip
def test_only_a_later_release_is_news(tmp_path, tag, mine, expected):
    got = updates.newer_than(mine, tmp_path / "u.json", github(tag, []), now=1000.0)
    assert got == expected


def test_github_is_asked_once_a_day_and_told_nothing(tmp_path):
    asked: list = []
    path = tmp_path / "u.json"
    for now in (1000.0, 2000.0, 1000.0 + updates.EVERY_S + 1):
        assert updates.newer_than("0.1.2", path, github("v0.1.3", asked), now) == "0.1.3"
    assert len(asked) == 2
    assert asked[0].full_url == updates.LATEST and asked[0].data is None
    assert asked[0].header_items() == [("User-agent", "DrumFreaks")]


def test_a_failure_says_nothing_and_is_tried_again(tmp_path):
    path = tmp_path / "u.json"
    path.write_text("not json")

    def offline(request, timeout):
        raise OSError

    assert updates.newer_than("0.1.2", path, offline, 1.0) == ""
    assert updates.newer_than("0.1.2", path, github("v0.2.0", []), 2.0) == "0.2.0"


def test_the_check_runs_off_the_thread_and_once():
    check = updates.Check("0.1.2")
    check.wait()
    check.start()
    first = check._thread
    check.start()
    check.wait()
    assert check._thread is first and check.newer == ""  # the tests are offline


def test_the_main_menu_offers_it_and_other_pages_do_not(monkeypatch):
    opened: list = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    screen = open_display(1280, 720, False)
    status = Status("MIDI: test", True, 0.0, False)
    for page, offered in (("main", True), ("training", False)):
        hub = HubScreen(screen, load_config(), pages.PAGES[page], lambda: status)
        hub.new_version = lambda: "0.1.3"
        hub.draw(1.0)
        boxes = [r for r, tag in hub.zones._zones if tag == "update"]
        assert bool(boxes) == offered
        pygame.event.clear()
        pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_u, mod=0, scancode=0))
        if offered:
            pygame.event.post(
                pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=boxes[0].center, button=1)
            )
        hub.run(max_seconds=0.1)
    assert opened == [updates.DOWNLOAD_PAGE] * 2


def test_it_can_be_turned_off_in_settings():
    config = load_config()
    assert config.check_updates
    before = Settings.from_config(config)
    after = before.copy()
    after.toggle_updates()
    assert after.changes(before) == {"updates": {"check": False}}
    from drumgame import saved

    saved.save_section("updates", {"check": False})
    assert not load_config().check_updates
